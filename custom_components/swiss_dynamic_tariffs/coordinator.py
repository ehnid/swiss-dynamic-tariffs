"""Data update coordinator for Swiss Dynamic Tariffs."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)


from .const import DEFAULT_SCAN_INTERVAL, NAME
from .models import TariffPeriod
from .providers.base import TariffProvider
from .providers.standard import SWISS_TIME_ZONE
from .exceptions import ProviderAuthenticationError, SwissDynamicTariffsError

_LOGGER = logging.getLogger(__name__)


class SwissDynamicTariffsCoordinator(
    DataUpdateCoordinator[list[TariffPeriod]],
):
    """Coordinator to manage tariff updates."""

    def __init__(
        self,
        hass: HomeAssistant,
        provider: TariffProvider,
        entry: ConfigEntry,
    ) -> None:
        """Initialize the coordinator."""
        self.provider = provider
        self.fetched_at: datetime | None = None
        self.retained_until: datetime | None = None

        super().__init__(
            hass,
            _LOGGER,
            name=NAME,
            update_interval=timedelta(
                seconds=DEFAULT_SCAN_INTERVAL,
            ),
            config_entry=entry,
            # The provider payload often stays identical for an entire day,
            # while current-period sensors must still advance every 15 minutes.
            # Always notifying listeners lets Recorder persist each exact
            # quarter-hour boundary, including consecutive equal prices.
            always_update=True,
        )

    async def _async_update_data(
        self,
    ) -> list[TariffPeriod]:
        """Fetch data from the configured provider."""
        _LOGGER.debug("Fetching tariff data")

        try:
            fresh_data = await self.provider.async_get_tariffs()
        except ProviderAuthenticationError as err:
            if not self.provider.supports_reauth:
                raise UpdateFailed(str(err)) from err
            raise ConfigEntryAuthFailed(str(err)) from err
        except (SwissDynamicTariffsError, ValueError) as err:
            raise UpdateFailed(f"Unable to fetch tariffs: {err}") from err

        data = self._merge_tariff_periods(fresh_data)
        self.fetched_at = dt_util.utcnow()

        _LOGGER.debug("Received %d tariff periods", len(data))

        return data

    def _merge_tariff_periods(
        self,
        fresh_data: list[TariffPeriod],
    ) -> list[TariffPeriod]:
        """Merge new periods with still-relevant data from the previous update.

        BKW switches its response to the next day's values after publication.
        Keeping periods that have not ended prevents the current price from
        disappearing for a continuously running Home Assistant instance.
        """

        self.retained_until = None
        if not self.provider.retain_on_day_switch or not fresh_data or not self.data:
            return fresh_data
        now = dt_util.now().astimezone(SWISS_TIME_ZONE)
        tomorrow = datetime.combine(
            now.date() + timedelta(days=1), datetime.min.time(), SWISS_TIME_ZONE
        )
        # Only a complete switch to tomorrow permits reuse. Never restore gaps
        # inside a corrected publication, even for BKW.
        if fresh_data[0].start != tomorrow:
            return fresh_data
        retained = [p for p in self.data if now < p.end <= tomorrow]
        if retained:
            self.retained_until = retained[-1].end
        return retained + fresh_data

    @property
    def tomorrow_available(self) -> bool:
        """Require continuous coverage of the next Swiss calendar day."""
        today = dt_util.now().astimezone(SWISS_TIME_ZONE).date()
        start = datetime.combine(
            today + timedelta(days=1), datetime.min.time(), SWISS_TIME_ZONE
        )
        cursor = start.astimezone(UTC)
        end = (start + timedelta(days=1)).astimezone(UTC)
        for period in self.data or []:
            if period.start.astimezone(UTC) > cursor:
                return False
            cursor = max(cursor, period.end.astimezone(UTC))
            if cursor >= end:
                return True
        return False

    @property
    def current_period(self) -> TariffPeriod | None:
        """Return the currently active tariff period."""

        if not self.data:
            return None

        now = dt_util.now()

        for period in self.data:
            if period.start <= now < period.end:
                return period

        return None

    @property
    def next_period(self) -> TariffPeriod | None:
        """Return the tariff period directly following the current one."""

        if not self.data:
            return None

        now = dt_util.now()
        current = self.current_period

        if current is not None:
            upcoming = [period for period in self.data if period.start >= current.end]
        else:
            upcoming = [period for period in self.data if period.start > now]

        if not upcoming:
            return None

        return min(upcoming, key=lambda period: period.start)

    def cheapest_period(self, tariff_type: str) -> TariffPeriod | None:
        """Return the unexpired period with the lowest price for a tariff type."""

        candidates = self._periods_with_value(tariff_type)

        if not candidates:
            return None

        return min(candidates, key=lambda period: getattr(period, tariff_type))

    def most_expensive_period(self, tariff_type: str) -> TariffPeriod | None:
        """Return the unexpired period with the highest price for a tariff type."""

        candidates = self._periods_with_value(tariff_type)

        if not candidates:
            return None

        return max(candidates, key=lambda period: getattr(period, tariff_type))

    def average_price(self, tariff_type: str) -> float | None:
        """Return the average upcoming price for a tariff type."""

        periods = self._periods_with_value(tariff_type)
        if not periods:
            return None
        return sum(getattr(p, tariff_type) * p.seconds for p in periods) / sum(
            p.seconds for p in periods
        )

    def future_periods(self, tariff_type: str | None = None) -> list[TariffPeriod]:
        """Return the active and future periods for a tariff component."""

        if not self.data:
            return []

        now = dt_util.now()

        return [
            period
            for period in self.data
            if period.end > now
            and (tariff_type is None or getattr(period, tariff_type, None) is not None)
        ]

    def published_periods(
        self,
        tariff_type: str | None = None,
    ) -> list[TariffPeriod]:
        """Return the complete period window currently published by the provider.

        Some providers, notably Primeo Energie, continue to publish all periods
        from the beginning of the current day. Retaining those original values
        lets the dashboard close Recorder gaps without synthesizing history.
        """

        if not self.data:
            return []

        return [
            period
            for period in self.data
            if tariff_type is None or getattr(period, tariff_type, None) is not None
        ]

    def _upcoming_periods(self) -> list[TariffPeriod]:
        """Return periods that are still active or lie in the future.

        This covers the remainder of today plus tomorrow once the provider
        has published the next day's prices, which is what "cheapest" and
        "most expensive" should be computed over - a period that has
        already ended is no longer actionable.
        """

        if not self.data:
            return []

        now = dt_util.now()

        return [period for period in self.data if period.end > now]

    def _periods_with_value(self, tariff_type: str) -> list[TariffPeriod]:
        """Return upcoming periods that have a value for the given tariff type."""

        return [
            period
            for period in self._upcoming_periods()
            if getattr(period, tariff_type, None) is not None
        ]
