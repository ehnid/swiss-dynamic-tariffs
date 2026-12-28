"""AIL Casa & PMI dinamica with Tìacqua, as published in the daily table."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from html.parser import HTMLParser
import re

from aiohttp import ClientError, ClientSession, ClientTimeout

from ..const import AIL_API_URL, REQUEST_TIMEOUT
from ..exceptions import ProviderConnectionError, ProviderDataError
from ..models import TariffPeriod
from .base import TariffProvider
from .standard import SWISS_TIME_ZONE

_BANDS = (
    ("Mattutina", 6, 10),
    ("Solare", 10, 17),
    ("Serale", 17, 22),
    ("Notturna", 22, 6),
)
_HEADERS = (
    "Fascia",
    "Utilizzo rete",
    "Fornitura energia",
    "Tìacqua",
    "Tasse",
    "Totale",
)
_MONTHS = "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre novembre dicembre".split()


class _Table(HTMLParser):
    """Read only the marked tariff table and AIL's date selection form."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self.csrf = ""
        self.heading = ""
        self._section = self._table = self._heading = self._form = False
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        classes = (attributes.get("class") or "").split()
        if tag == "form":
            self._form = attributes.get("id") == "tariffeDinamicheFormData"
        if self._form and tag == "input" and attributes.get("name") == "csrf":
            self.csrf = attributes.get("value") or ""
        if tag == "section" and "dynamic-rates" in classes:
            self._section = True
        if self._section and tag == "h3":
            self._heading = True
        if self._section and tag == "table" and "table-dynamic-rates" in classes:
            self._table = True
        if self._table and tag == "tr":
            self.rows.append([])
        if self._table and tag in ("th", "td"):
            self._cell = []

    def handle_data(self, data: str) -> None:
        if self._heading:
            self.heading += data
        if self._cell is not None:
            self._cell.append(data.strip())

    def handle_endtag(self, tag: str) -> None:
        if tag in ("th", "td") and self._cell is not None:
            if not self.rows:
                raise ProviderDataError("Malformed AIL table")
            self.rows[-1].append(" ".join(" ".join(self._cell).split()))
            self._cell = None
        if tag == "table":
            self._table = False
        if tag == "section":
            self._section = False
        if tag == "h3":
            self._heading = False
        if tag == "form":
            self._form = False


def _calendar_value(html: str, field: str) -> date:
    match = re.search(
        rf"""\b{field}\s*[:=]\s*['"](\d{{4}}-\d{{2}}-\d{{2}})['"]""", html
    )
    if match:
        try:
            return date.fromisoformat(match[1])
        except ValueError:
            pass
    raise ProviderDataError(f"Missing or invalid AIL {field}")


def parse_day(html: str, day: date) -> tuple[list[TariffPeriod], str]:
    """Verify the returned day, column meanings, units and band boundaries."""
    table = _Table()
    table.feed(html)
    table.close()
    heading = f"{day.day} {_MONTHS[day.month - 1]} {day.year}"
    if (
        _calendar_value(html, "defaultDate") != day
        or table.heading.strip().lstrip("0") != heading
    ):
        raise ProviderDataError("AIL returned a different date")
    if len(table.rows) != 5 or any(len(row) != 6 for row in table.rows):
        raise ProviderDataError("Invalid AIL tariff table")
    if (
        any(
            not cell.startswith(label) or (i and not cell.endswith("CHF/100kWh"))
            for i, (cell, label) in enumerate(zip(table.rows[0], _HEADERS))
        )
        or "IVA esclusa" not in html
    ):
        raise ProviderDataError("Unexpected AIL columns, units or VAT")
    periods = []
    for row, (label, first, last) in zip(table.rows[1:], _BANDS):
        if row[0] != f"{label} {first:02}:00 - {last:02}:00" or any(
            not re.fullmatch(r"-?\d+(?:[.,]\d+)?", price) for price in row[1:]
        ):
            raise ProviderDataError(f"Invalid AIL {label} band or price")
        grid, energy, _, _, total = [
            float(Decimal(s.replace(",", ".")) / 100) for s in row[1:]
        ]
        # The last row spans midnight. Preserve the published total (including
        # Tìacqua and taxes) without deriving unreported component subtotals.
        periods.append(
            TariffPeriod(
                start=datetime.combine(day, time(first), SWISS_TIME_ZONE),
                end=datetime.combine(
                    day + timedelta(days=int(last < first)), time(last), SWISS_TIME_ZONE
                ),
                grid_usage=grid,
                electricity=energy,
                integrated=total,
            )
        )
    return periods, table.csrf


class AILProvider(TariffProvider):
    name = "AIL"
    attribution = "Aziende Industriali di Lugano (AIL) SA"
    api_url = AIL_API_URL
    vat_included = False
    supported_tariff_types = ("electricity", "grid_usage", "integrated")

    def __init__(self, session: ClientSession, tariff_name: str | None = None) -> None:
        if tariff_name not in (None, "tiacqua"):
            raise ValueError("Unsupported AIL tariff")
        self.tariff_name = "tiacqua"
        self.session = session

    async def async_get_tariffs(self) -> list[TariffPeriod]:
        today = datetime.now(SWISS_TIME_ZONE).date()
        timeout = ClientTimeout(total=REQUEST_TIMEOUT)
        try:
            async with self.session.get(self.api_url, timeout=timeout) as response:
                response.raise_for_status()
                html = await response.text()
                cookies = {key: value.value for key, value in response.cookies.items()}
            periods, csrf = parse_day(html, today)
            latest = _calendar_value(html, "maxDate")
            if latest < today or not csrf:
                raise ProviderDataError("Invalid AIL date selector")
            # The previous publication covers 00:00–06:00 today. Only fetch
            # tomorrow when AIL actually enables it in the date selector.
            days = [today - timedelta(days=1)]
            if latest > today:
                days.append(today + timedelta(days=1))
            for day in days:
                async with self.session.post(
                    self.api_url,
                    timeout=timeout,
                    cookies=cookies,
                    headers={"Referer": self.api_url},
                    allow_redirects=False,
                    data={"csrf": csrf, "targetDate": day.isoformat()},
                ) as response:
                    response.raise_for_status()
                    rows, csrf = parse_day(await response.text(), day)
                    cookies.update(
                        {key: value.value for key, value in response.cookies.items()}
                    )
                periods.extend(rows[-1:] if day < today else rows)
        except (ClientError, TimeoutError, UnicodeError) as err:
            raise ProviderConnectionError("Unable to load AIL tariffs") from err
        return self.validate_periods(periods)
