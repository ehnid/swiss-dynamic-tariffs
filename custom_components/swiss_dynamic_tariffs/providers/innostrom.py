"""Swisspower InnoStrom v2 metering-code API."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from aiohttp import ClientError, ClientSession, ClientTimeout

from ..const import INNOSTROM_API_URL, REQUEST_TIMEOUT
from ..exceptions import (
    ProviderAuthenticationError,
    ProviderConnectionError,
    ProviderDataError,
)
from ..models import TariffPeriod
from .base import TariffProvider
from .parser import parse_tariff_response, publication_timestamp
from .standard import SWISS_TIME_ZONE

# The API chooses the contract from the metering code. These local identifiers
# distinguish config entries, not query parameters.
PRODUCTS = {
    "ega": ("Elektra Aettenschwil", "Einheitstarif mit dynamischer Netznutzung"),
    "aew_classic": ("AEW", "Classic Dynamic"),
    "aew_power": ("AEW", "Power Dynamic"),
    "energie_thun": ("Energie Thun", "Netznutzung Haushalt dynamisch"),
    "ew_hoefe": ("EW Höfe", "Höfner Stromnetz 400B Vario"),
    "ibb": ("IBB Brugg", "BasisDynamisch"),
}


class InnoStromProvider(TariffProvider):
    """Fetch the work prices of one authenticated metering point."""

    api_url = INNOSTROM_API_URL
    supports_reauth = True
    supported_tariff_types = (
        "electricity",
        "grid_usage",
        "grid",
        "integrated",
        "feed_in",
    )

    def __init__(
        self, session: ClientSession, tariff_name: str, metering_code: str, token: str
    ) -> None:
        self.session = session
        self.tariff_name = tariff_name
        self.name = PRODUCTS[tariff_name][0]
        self.attribution = f"{self.name} / Swisspower InnoStrom"
        self.vat_included = True if tariff_name == "ega" else None
        self._metering_code = metering_code
        self._token = token

    async def async_get_tariffs(self) -> list[TariffPeriod]:
        """Use UTC on the wire to avoid fixed-offset queries across DST."""
        start = datetime.now(SWISS_TIME_ZONE).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        params = {
            "metering_code": self._metering_code,
            "tariff_type": "all",
            "start_timestamp": start.astimezone(UTC).isoformat(),
            "end_timestamp": (start + timedelta(days=2) - timedelta(seconds=1))
            .astimezone(UTC)
            .isoformat(),
        }
        try:
            async with self.session.get(
                self.api_url,
                params=params,
                headers={"Authorization": f"Bearer {self._token}"},
                allow_redirects=False,
                timeout=ClientTimeout(total=REQUEST_TIMEOUT),
            ) as response:
                if response.status in (401, 403):
                    raise ProviderAuthenticationError(
                        "InnoStrom rejected the credentials"
                    )
                if response.status != 200:
                    raise ProviderConnectionError(f"InnoStrom HTTP {response.status}")
                data = await response.json()
        except (ClientError, TimeoutError, ValueError):
            # Client exceptions can contain the metering code in the URL.
            raise ProviderConnectionError("Unable to read InnoStrom tariffs") from None

        if (
            not isinstance(data, dict)
            or data.get("status") != "ok"
            or not isinstance(data.get("prices"), list)
        ):
            raise ProviderDataError("Invalid InnoStrom response")
        published = publication_timestamp(data)
        if published is None:
            raise ProviderDataError("Missing InnoStrom publication time")
        slots = []
        for item in data["prices"]:
            if not isinstance(item, dict):
                raise ProviderDataError("Invalid InnoStrom slot")
            # InnoStrom 'grid' excludes levies. Power and fixed fees are not
            # per-kWh rates and cannot be included in the five price series.
            slot = {key: item.get(key) for key in ("start_timestamp", "end_timestamp")}
            for key in self.supported_tariff_types:
                source = {"grid_usage": "grid", "grid": "dso"}.get(key, key)
                charges = item.get(source, [])
                if not isinstance(charges, list) or any(
                    not isinstance(c, dict)
                    or c.get("component") not in ("work", "power", "fix_price")
                    for c in charges
                ):
                    raise ProviderDataError(f"Invalid InnoStrom {source} charges")
                work = [c for c in charges if c["component"] == "work"]
                if len(work) > 1:
                    raise ProviderDataError("Ambiguous InnoStrom work price")
                slot[key] = work
            slots.append(slot)
        periods = self.validate_periods(
            parse_tariff_response({"prices": slots}, self.supported_tariff_types)
        )
        self.published_at = published
        return periods
