"""Mixed-duration publications, time changes and cheapest-window actions."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from random import Random
from unittest.mock import AsyncMock, Mock, patch, MagicMock
from types import SimpleNamespace

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.service import async_get_all_descriptions
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.swiss_dynamic_tariffs.const import DOMAIN
from custom_components.swiss_dynamic_tariffs.coordinator import (
    SwissDynamicTariffsCoordinator,
)
from custom_components.swiss_dynamic_tariffs.exceptions import ProviderDataError
from custom_components.swiss_dynamic_tariffs.models import TariffPeriod
from custom_components.swiss_dynamic_tariffs.providers.ail import AILProvider, parse_day
from custom_components.swiss_dynamic_tariffs.providers.base import TariffProvider
from custom_components.swiss_dynamic_tariffs.providers.standard import SWISS_TIME_ZONE
from custom_components.swiss_dynamic_tariffs.window import (
    cheapest_window,
    register_window_service,
)

START = datetime(2027, 1, 1, tzinfo=UTC)


def period(start: int, end: int, price: float | None) -> TariffPeriod:
    return TariffPeriod(
        START + timedelta(minutes=start),
        START + timedelta(minutes=end),
        integrated=price,
    )


@pytest.mark.parametrize(
    "slots",
    [
        [period(0, 0, 1)],
        [period(10, 0, 1)],
        [period(0, 15, None)],
        [period(0, 15, 1), period(0, 15, 2)],
        [period(0, 15, 1), period(10, 25, 1)],
        [period(0, 15, float("inf"))],
        [TariffPeriod(datetime(2027, 1, 1), START, integrated=0)],
    ],
)
def test_reject_invalid_periods(slots: list[TariffPeriod]) -> None:
    with pytest.raises(ProviderDataError):
        TariffProvider.validate_periods(slots)


def test_weighting_and_gaps() -> None:
    coordinator = SwissDynamicTariffsCoordinator.__new__(SwissDynamicTariffsCoordinator)
    coordinator.data = TariffProvider.validate_periods(
        [period(60, 75, -0.1), period(0, 45, 0.3)]
    )
    with patch(
        "custom_components.swiss_dynamic_tariffs.coordinator.dt_util.now",
        return_value=START,
    ):
        assert coordinator.average_price("integrated") == pytest.approx(0.20)
    assert cheapest_window(coordinator.data, "integrated", 60, START, None) is None
    assert cheapest_window(coordinator.data, "electricity", 15, START, None) is None
    slots = [period(0, 60, 0.3), period(60, 75, -0.1), period(75, 150, 0.5)]
    result = cheapest_window(slots, "integrated", 30, START, None)
    assert result["start"] == "2027-01-01T00:45:00+00:00"
    assert result["average_price"] == pytest.approx(0.1)
    result = cheapest_window(
        slots, "integrated", 30, START, START + timedelta(minutes=40)
    )
    assert result["start"] == "2027-01-01T00:40:00+00:00"
    assert result["average_price"] == pytest.approx(1 / 6)
    assert (
        cheapest_window(slots, "integrated", 15, START + timedelta(minutes=80), None)[
            "start"
        ]
        == "2027-01-01T01:20:00+00:00"
    )


def test_window_against_exhaustive_minute_search() -> None:
    """Compare the boundary algorithm with a minute-by-minute reference."""
    rng = Random(275)
    for _ in range(250):
        prices: list[int | None] = []
        slots = []
        for _ in range(12):
            length = rng.randint(1, 10)
            price = rng.choice([None, -2, 0, 2, 3, 5])
            if price is not None:
                slots.append(period(len(prices), len(prices) + length, price / 100))
            prices.extend([price] * length)
        lower, upper = sorted(rng.sample(range(len(prices)), 2))
        duration = rng.randint(1, 20)
        reference = []
        for minute in range(lower, upper + 1):
            values = prices[minute : minute + duration]
            if len(values) == duration and None not in values:
                reference.append((sum(values), minute))
        result = cheapest_window(
            slots,
            "integrated",
            duration,
            START + timedelta(minutes=lower),
            START + timedelta(minutes=upper),
        )
        if not reference:
            assert result is None
            continue
        total, minute = min(reference)
        assert result["start"] == (START + timedelta(minutes=minute)).isoformat()
        assert result["average_price"] == pytest.approx(total / 100 / duration)


async def test_window_action(hass: HomeAssistant) -> None:
    register_window_service(hass)
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    entity = er.async_get(hass).async_get_or_create(
        "sensor", DOMAIN, f"{DOMAIN}_{entry.entry_id}_forecast", config_entry=entry
    )
    hass.data[DOMAIN] = {
        entry.entry_id: SimpleNamespace(
            last_update_success=True,
            provider=SimpleNamespace(supported_tariff_types=("integrated",)),
            data=[period(0, 30, 0.1)],
        )
    }
    data = {
        "entity_id": entity.entity_id,
        "duration_minutes": 30,
        "component": "integrated",
        "earliest_start": START.isoformat(),
    }
    with patch(
        "custom_components.swiss_dynamic_tariffs.window.dt_util.utcnow",
        return_value=START,
    ):
        response = await hass.services.async_call(
            DOMAIN, "cheapest_window", data, blocking=True, return_response=True
        )
        assert response["window"]["average_price"] == 0.1
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call(
                DOMAIN,
                "cheapest_window",
                {**data, "component": "grid"},
                blocking=True,
                return_response=True,
            )


async def test_ail_entry_to_window_action(hass: HomeAssistant) -> None:
    """Exercise both platforms and the actual forecast registry linkage."""
    tomorrow = datetime.now(SWISS_TIME_ZONE).date() + timedelta(days=1)
    start = datetime.combine(tomorrow, datetime.min.time(), SWISS_TIME_ZONE)
    periods = [TariffPeriod(start, start + timedelta(days=1), integrated=0.23)]
    with patch.object(AILProvider, "async_get_tariffs", return_value=periods):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": "user"}, data={"provider": "ail"}
        )
        await hass.async_block_till_done()
        entry = result["result"]
        registry = er.async_get(hass)
        forecast = registry.async_get_entity_id(
            "sensor", DOMAIN, f"{DOMAIN}_{entry.entry_id}_forecast"
        )
        binary = registry.async_get_entity_id(
            "binary_sensor", DOMAIN, f"{DOMAIN}_{entry.entry_id}_tomorrow_available"
        )
        assert hass.states.get(binary).state == "on"
        attrs = hass.states.get(forecast).attributes
        assert attrs["components"] == ["integrated"]
        assert attrs["vat_included"] is False
        assert attrs["published_at"] is None
        assert attrs["fetched_at"] is not None
        descriptions = await async_get_all_descriptions(hass)
        assert "duration_minutes" in descriptions[DOMAIN]["cheapest_window"]["fields"]
        response = await hass.services.async_call(
            DOMAIN,
            "cheapest_window",
            {"entity_id": forecast, "component": "integrated", "duration_minutes": 75},
            blocking=True,
            return_response=True,
        )
        assert response["window"]["start"] == start.astimezone(UTC).isoformat()
        assert response["window"]["average_price"] == 0.23


def page(day: date) -> str:
    month = {3: "marzo", 10: "ottobre", 12: "dicembre"}[day.month]
    headers = "".join(
        f"<th>{label} CHF/100kWh</th>"
        for label in (
            "Utilizzo rete",
            "Fornitura energia",
            "Tìacqua",
            "Tasse",
            "Totale",
        )
    )
    rows = "".join(
        f"<tr><td>{label}</td><td>7.10</td><td>6.91</td><td>0.60</td><td>5.25</td><td>19.86</td></tr>"
        for label in (
            "Mattutina 06:00 - 10:00",
            "Solare 10:00 - 17:00",
            "Serale 17:00 - 22:00",
            "Notturna 22:00 - 06:00",
        )
    )
    return f"""<section class="dynamic-rates"><h3>{day.day} {month} {day.year}</h3>
    <table class="table-dynamic-rates"><tr><th>Fascia</th>{headers}</tr>{rows}</table></section>
    IVA esclusa<form id="tariffeDinamicheFormData"><input name="csrf" value="token"></form>
    <script>const defaultDate = "{day}"; maxDate: '2026-12-29'</script>"""


@pytest.mark.parametrize(
    ("day", "hours"), [(date(2026, 3, 28), 7), (date(2026, 10, 24), 9)]
)
def test_ail_clock_changes(day: date, hours: int) -> None:
    slots, _ = parse_day(page(day), day)
    assert slots[-1].seconds == hours * 3600
    assert slots[0].integrated == 0.1986
    assert slots[0].grid_usage == 0.071
    assert slots[0].grid is None
    assert slots[0].electricity == 0.0691
    result = cheapest_window(slots, "integrated", hours * 60, slots[-1].start, None)
    assert result["end"] == slots[-1].end.astimezone(UTC).isoformat()
    with pytest.raises(ProviderDataError):
        parse_day(page(day).replace("CHF/100kWh", "CHF/kWh"), day)
    with pytest.raises(ProviderDataError):
        parse_day(page(day), day + timedelta(days=1))


async def test_ail_day_selection_and_completeness() -> None:
    def request(day: int) -> MagicMock:
        response = Mock(
            text=AsyncMock(return_value=page(date(2026, 12, day))), cookies={}
        )
        return MagicMock(__aenter__=AsyncMock(return_value=response))

    session = Mock()
    session.get.return_value = request(28)
    session.post.side_effect = [request(27), request(29)]
    now = datetime(2026, 12, 28, 19, tzinfo=SWISS_TIME_ZONE)
    with patch(
        "custom_components.swiss_dynamic_tariffs.providers.ail.datetime", wraps=datetime
    ) as clock:
        clock.now.return_value = now
        slots = await AILProvider(session).async_get_tariffs()
    assert len(slots) == 9
    assert slots[0].start.day == 27 and slots[0].end.hour == 6
    assert session.post.call_args.kwargs["data"] == {
        "csrf": "token",
        "targetDate": "2026-12-29",
    }
    coordinator = SwissDynamicTariffsCoordinator.__new__(SwissDynamicTariffsCoordinator)
    coordinator.data = slots
    with patch(
        "custom_components.swiss_dynamic_tariffs.coordinator.dt_util.now",
        return_value=now,
    ):
        assert coordinator.tomorrow_available
        coordinator.data = slots[:5]
        assert not coordinator.tomorrow_available
