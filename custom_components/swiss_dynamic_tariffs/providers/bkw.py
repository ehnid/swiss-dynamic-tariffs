"""BKW dynamic tariffs provider."""

from __future__ import annotations

from aiohttp import ClientError, ClientResponseError, ClientSession, ClientTimeout

from ..const import BKW_API_URL, REQUEST_TIMEOUT
from ..exceptions import (
    ProviderAuthenticationError,
    ProviderConnectionError,
)
from ..models import TariffPeriod
from .base import TariffProvider
from .parser import parse_tariff_response, publication_timestamp


class BKWProvider(TariffProvider):
    """BKW tariff provider."""

    name = "BKW"
    api_url = BKW_API_URL
    retain_on_day_switch = True
    attribution = "Data provided by BKW"
    supported_tariff_types = ("feed_in",)

    def __init__(
        self,
        session: ClientSession,
        tariff_name: str | None = None,
    ) -> None:
        """Initialize BKW provider."""

        if tariff_name not in (None, "feed_in"):
            raise ValueError(f"Unsupported BKW tariff: {tariff_name}")

        self.session = session
        self.tariff_name = "feed_in"

    async def async_get_tariffs(
        self,
    ) -> list[TariffPeriod]:
        """Fetch tariffs from BKW."""

        try:
            async with self.session.get(
                BKW_API_URL,
                timeout=ClientTimeout(total=REQUEST_TIMEOUT),
            ) as response:
                response.raise_for_status()

                data = await response.json()
        except ClientResponseError as err:
            if err.status in (401, 403):
                raise ProviderAuthenticationError(
                    "BKW rejected the API request"
                ) from err
            raise ProviderConnectionError(
                f"BKW API returned HTTP status {err.status}"
            ) from err
        except (ClientError, TimeoutError) as err:
            raise ProviderConnectionError("Unable to reach the BKW API") from err

        periods = self.validate_periods(parse_tariffs(data))
        self.published_at = publication_timestamp(data)
        return periods


def parse_tariffs(
    data: object,
) -> list[TariffPeriod]:
    """Parse BKW response."""

    return parse_tariff_response(
        data,
        BKWProvider.supported_tariff_types,
    )
