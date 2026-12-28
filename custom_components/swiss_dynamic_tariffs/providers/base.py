"""Base classes for tariff providers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import UTC, datetime
import math
from typing import ClassVar

from ..models import TariffPeriod, TariffType
from ..exceptions import ProviderDataError


class TariffProvider(ABC):
    """Abstract base class for tariff providers."""

    name: ClassVar[str] = "Dynamic tariffs"
    attribution: ClassVar[str] = ""
    tariff_name: str | None = None
    api_url: ClassVar[str]
    retain_on_day_switch: ClassVar[bool] = False
    supports_reauth: ClassVar[bool] = False
    published_at: datetime | None = None
    vat_included: bool | None = None
    supported_tariff_types: ClassVar[tuple[TariffType, ...]] = (
        "electricity",
        "feed_in",
        "grid_usage",
        "grid",
        "integrated",
    )

    @abstractmethod
    async def async_get_tariffs(
        self,
    ) -> list[TariffPeriod]:
        """Return tariff periods."""

    @classmethod
    def validate_periods(
        cls,
        periods: list[TariffPeriod],
    ) -> list[TariffPeriod]:
        """Validate returned tariff periods."""

        for period in periods:
            if period.start.utcoffset() is None or period.end.utcoffset() is None:
                raise ProviderDataError("Tariff timestamp must include a timezone")
            if period.seconds <= 0:
                raise ProviderDataError("Invalid tariff period duration")
            values = [getattr(period, key) for key in cls.supported_tariff_types]
            if not any(value is not None for value in values):
                raise ProviderDataError("Period has no supported price")
            if any(value is not None and not math.isfinite(value) for value in values):
                raise ProviderDataError("Invalid tariff price")
        ordered = sorted(periods, key=lambda p: p.start.astimezone(UTC))
        for previous, current in zip(ordered, ordered[1:]):
            if previous.end.astimezone(UTC) > current.start.astimezone(UTC):
                raise ProviderDataError("Duplicate or overlapping tariff periods")
        return ordered
