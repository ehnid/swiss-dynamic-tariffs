from custom_components import swiss_dynamic_tariffs
from custom_components.swiss_dynamic_tariffs.const import (
    DOMAIN,
    FRONTEND_URL,
    VERSION,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.setup import async_setup_component
from homeassistant.components.lovelace.const import LOVELACE_DATA
from pytest_homeassistant_custom_component.common import MockConfigEntry
from unittest.mock import AsyncMock, Mock, patch

import pytest


@pytest.mark.asyncio
async def test_dashboard_before_provider_refresh(hass):
    """A pending setup overrides a stale marker just once, even offline."""
    from custom_components.swiss_dynamic_tariffs.const import DASHBOARD_URL_PATH
    from custom_components.swiss_dynamic_tariffs.dashboard import (
        _active_dashboards_collection,
    )

    assert await async_setup_component(hass, "lovelace", {"lovelace": {}})
    entry = MockConfigEntry(
        domain=DOMAIN, data={"provider": "bkw", "create_dashboard": True}
    )
    entry.add_to_hass(hass)
    collection = _active_dashboards_collection(hass)
    assert collection is not None
    await swiss_dynamic_tariffs.async_ensure_user_dashboard(hass)
    item = next(
        i for i in collection.async_items() if i["url_path"] == DASHBOARD_URL_PATH
    )
    await collection.async_delete_item(item["id"])
    with patch.object(
        swiss_dynamic_tariffs.SwissDynamicTariffsCoordinator,
        "async_config_entry_first_refresh",
        side_effect=RuntimeError("offline"),
    ):
        with pytest.raises(RuntimeError, match="offline"):
            await swiss_dynamic_tariffs.async_setup_entry(hass, entry)
        assert entry.data["dashboard_ready"]
        item = next(
            i for i in collection.async_items() if i["url_path"] == DASHBOARD_URL_PATH
        )
        assert item["show_in_sidebar"]
        await collection.async_delete_item(item["id"])
        with pytest.raises(RuntimeError, match="offline"):
            await swiss_dynamic_tariffs.async_setup_entry(hass, entry)
        assert DASHBOARD_URL_PATH not in hass.data[LOVELACE_DATA].dashboards


@pytest.mark.asyncio
async def test_setup_registers_frontend_module(hass):
    """Test that setup registers the bundled tariff card."""

    register_static_paths = AsyncMock()
    hass.http = Mock(async_register_static_paths=register_static_paths)

    with (
        patch(
            "custom_components.swiss_dynamic_tariffs.ha_frontend.add_extra_js_url",
        ) as add_extra_js_url,
        patch(
            "custom_components.swiss_dynamic_tariffs.async_ensure_user_dashboard",
            new=AsyncMock(),
        ) as ensure_dashboard,
    ):
        result = await swiss_dynamic_tariffs.async_setup(hass, {})

    assert result is True
    register_static_paths.assert_awaited_once()
    static_path = register_static_paths.await_args.args[0][0]
    assert static_path.url_path == FRONTEND_URL
    assert static_path.path.endswith("frontend/swiss-dynamic-tariffs.js")
    assert static_path.cache_headers is True
    add_extra_js_url.assert_called_once_with(
        hass,
        f"{FRONTEND_URL}?v={VERSION}",
    )
    ensure_dashboard.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("create_dashboard", [True, False, None])
async def test_setup_entry(hass, create_dashboard):
    """Respect opt-out and load sensors even if dashboard creation fails."""

    entry = Mock()
    entry.entry_id = "test"
    entry.domain = "swiss_dynamic_tariffs"
    entry.state = ConfigEntryState.SETUP_IN_PROGRESS
    entry.data = {
        "provider": "bkw",
    }
    if create_dashboard is not None:
        entry.data["create_dashboard"] = create_dashboard

    with (
        patch(
            "custom_components.swiss_dynamic_tariffs.async_ensure_user_dashboard",
            new=AsyncMock(side_effect=RuntimeError("Dashboard API unavailable")),
        ) as ensure_dashboard,
        patch(
            "custom_components.swiss_dynamic_tariffs.providers.bkw.BKWProvider.async_get_tariffs",
            new=AsyncMock(return_value=[]),
        ),
        patch(
            "homeassistant.config_entries.ConfigEntries.async_forward_entry_setups",
            new=AsyncMock(),
        ),
    ):
        from custom_components.swiss_dynamic_tariffs import async_setup_entry

        result = await async_setup_entry(
            hass,
            entry,
        )

    assert result is True
    if create_dashboard is False:
        ensure_dashboard.assert_not_awaited()
    else:
        ensure_dashboard.assert_awaited_once_with(hass, force=create_dashboard is True)


@pytest.mark.asyncio
async def test_setup_entry_passes_selected_tariff_to_provider(hass):
    """Test that setup creates the provider with the selected tariff."""

    entry = Mock()
    entry.entry_id = "test"
    entry.domain = DOMAIN
    entry.state = ConfigEntryState.SETUP_IN_PROGRESS
    entry.data = {
        "provider": "primeo",
        "tariff": "NetzDynamischAVAG",
    }

    with (
        patch(
            "custom_components.swiss_dynamic_tariffs.providers.standard."
            "StandardTariffProvider.async_get_tariffs",
            new=AsyncMock(return_value=[]),
        ),
        patch(
            "homeassistant.config_entries.ConfigEntries.async_forward_entry_setups",
            new=AsyncMock(),
        ),
    ):
        result = await swiss_dynamic_tariffs.async_setup_entry(hass, entry)

    assert result is True
    assert hass.data[DOMAIN][entry.entry_id].provider.tariff_name == "NetzDynamischAVAG"


@pytest.mark.asyncio
async def test_unload_entry(hass):
    """Test config entry unload."""

    entry = Mock()
    entry.entry_id = "test"

    hass.data[DOMAIN] = {
        "test": Mock(),
    }

    with patch(
        "homeassistant.config_entries.ConfigEntries.async_unload_platforms",
        new=AsyncMock(return_value=True),
    ) as unload:
        result = await swiss_dynamic_tariffs.async_unload_entry(
            hass,
            entry,
        )

    assert result is True
    assert "test" not in hass.data[DOMAIN]
    unload.assert_called_once()
