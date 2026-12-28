"""Find the cheapest continuous run in a provider publication."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import get_args

import voluptuous as vol
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.util import dt as dt_util

from .const import DOMAIN, SERVICE_CHEAPEST_WINDOW, CURRENCY_PER_KWH
from .models import TariffPeriod, TariffType


def cheapest_window(
    periods: list[TariffPeriod],
    component: TariffType,
    minutes: int,
    earliest: datetime,
    latest: datetime | None,
) -> dict[str, str | float] | None:
    """Minimize the time-weighted price, including partial first and last periods."""
    duration = timedelta(minutes=minutes)
    lower = earliest.astimezone(UTC)
    upper = latest.astimezone(UTC) if latest else None
    slots = [
        (p.start.astimezone(UTC), p.end.astimezone(UTC), Decimal(str(value)))
        for p in periods
        if (value := getattr(p, component)) is not None
        and p.end.astimezone(UTC) > lower
    ]
    # Between changes at either edge of the window, cost is linear. Checking
    # the edges and permitted bounds therefore also covers long AIL bands.
    candidates = {lower}
    for start, end, _ in slots:
        candidates.update((start, end - duration))
    if upper:
        candidates.add(upper)
    best: tuple[Decimal, datetime] | None = None
    for start in sorted(candidates):
        if start < lower or (upper and start > upper):
            continue
        stop = start + duration
        cursor = start
        cost = Decimal(0)
        for left, right, price in slots:
            if left > cursor:
                break
            if right <= cursor:
                continue
            edge = min(right, stop)
            cost += price * Decimal(str((edge - cursor).total_seconds()))
            cursor = edge
            if cursor == stop:
                if best is None or cost < best[0]:
                    best = (cost, start)
                break
    if not best:
        return None
    cost, start = best
    return {
        "start": start.isoformat(),
        "end": (start + duration).isoformat(),
        "average_price": float(cost / (minutes * 60)),
        "component": component,
        "unit": CURRENCY_PER_KWH,
    }


def _whole_minutes(value: object) -> int:
    """Reject booleans and fractional requests instead of truncating."""
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 10080:
        raise vol.Invalid("Expected 1 to 10080 whole minutes")
    return value


def register_window_service(hass: HomeAssistant) -> None:
    """Expose the planner as a response-only Home Assistant action."""

    async def handle(call: ServiceCall) -> ServiceResponse:
        data = call.data
        entity = er.async_get(hass).async_get(data["entity_id"])
        if (
            not entity
            or entity.platform != DOMAIN
            or entity.unique_id != f"{DOMAIN}_{entity.config_entry_id}_forecast"
        ):
            raise ServiceValidationError(
                "Select a Swiss Dynamic Tariffs forecast sensor"
            )
        coordinator = hass.data.get(DOMAIN, {}).get(entity.config_entry_id)
        if not coordinator or not coordinator.last_update_success:
            raise ServiceValidationError("Tariff forecast unavailable")
        component = data["component"]
        if component not in coordinator.provider.supported_tariff_types:
            raise ServiceValidationError("Unsupported price component")
        now = dt_util.utcnow()
        earliest = data.get("earliest_start", now)
        latest = data.get("latest_start")
        if earliest.utcoffset() is None or (latest and latest.utcoffset() is None):
            raise ServiceValidationError("Include a UTC offset in each start time")
        if latest and latest.astimezone(UTC) < earliest.astimezone(UTC):
            raise ServiceValidationError("Latest start precedes earliest start")
        window = cheapest_window(
            coordinator.data,
            component,
            data["duration_minutes"],
            max(earliest, now),
            latest,
        )
        return {"window": window}

    hass.services.async_register(
        DOMAIN,
        SERVICE_CHEAPEST_WINDOW,
        handle,
        schema=vol.Schema(
            {
                vol.Required("entity_id"): cv.entity_id,
                vol.Required("component"): vol.In(get_args(TariffType.__value__)),
                vol.Required("duration_minutes"): _whole_minutes,
                vol.Optional("earliest_start"): cv.datetime,
                vol.Optional("latest_start"): cv.datetime,
            }
        ),
        supports_response=SupportsResponse.ONLY,
    )
