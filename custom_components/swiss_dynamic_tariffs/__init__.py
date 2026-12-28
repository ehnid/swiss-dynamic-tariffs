"""Swiss Dynamic Tariffs integration."""

from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.components import frontend as ha_frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CONF_PROVIDER,
    CONF_API_KEY,
    CONF_CREATE_DASHBOARD,
    CONF_DASHBOARD_READY,
    CONF_METERING_CODE,
    CONF_TARIFF,
    DOMAIN,
    FRONTEND_URL,
    PLATFORMS,
    PROVIDER_BKW,
    VERSION,
)
from .dashboard import async_ensure_user_dashboard
from .coordinator import SwissDynamicTariffsCoordinator
from .providers.registry import create_provider
from .window import register_window_service

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.empty_config_schema(DOMAIN)

type SwissDynamicTariffsConfigEntry = ConfigEntry[SwissDynamicTariffsCoordinator]

FRONTEND_PATH = Path(__file__).parent / "frontend" / "swiss-dynamic-tariffs.js"


async def async_setup(
    hass: HomeAssistant,
    config: dict,
) -> bool:
    """Set up the integration."""

    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                FRONTEND_URL,
                str(FRONTEND_PATH),
                cache_headers=True,
            )
        ]
    )
    ha_frontend.add_extra_js_url(hass, f"{FRONTEND_URL}?v={VERSION}")
    register_window_service(hass)

    return True


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SwissDynamicTariffsConfigEntry,
) -> bool:
    """Set up Swiss Dynamic Tariffs from a config entry."""

    hass.data.setdefault(DOMAIN, {})

    # A setup request overrides a stale deletion marker once, including for
    # opted-in 0.6.3 entries. Later restarts respect user changes again.
    if entry.data.get(CONF_CREATE_DASHBOARD, True):
        requested = entry.data.get(CONF_CREATE_DASHBOARD, False) and not entry.data.get(
            CONF_DASHBOARD_READY, False
        )
        try:
            await async_ensure_user_dashboard(hass, force=requested)
        except Exception:
            _LOGGER.exception("Unable to create the user-managed tariff dashboard")
        else:
            if requested:
                hass.config_entries.async_update_entry(
                    entry, data={**entry.data, CONF_DASHBOARD_READY: True}
                )

    provider_name = entry.data.get(CONF_PROVIDER, PROVIDER_BKW)
    tariff_name = entry.data.get(CONF_TARIFF)

    session = async_get_clientsession(hass)

    provider = create_provider(
        provider_name,
        session,
        tariff_name,
        metering_code=entry.data.get(CONF_METERING_CODE),
        token=entry.data.get(CONF_API_KEY),
    )

    coordinator = SwissDynamicTariffsCoordinator(
        hass,
        provider,
        entry,
    )

    await coordinator.async_config_entry_first_refresh()

    hass.data[DOMAIN][entry.entry_id] = coordinator

    await hass.config_entries.async_forward_entry_setups(
        entry,
        PLATFORMS,
    )

    return True


async def async_unload_entry(
    hass: HomeAssistant,
    entry: SwissDynamicTariffsConfigEntry,
) -> bool:
    """Unload a config entry."""

    unload_ok = await hass.config_entries.async_unload_platforms(
        entry,
        PLATFORMS,
    )

    if unload_ok:
        hass.data[DOMAIN].pop(
            entry.entry_id,
            None,
        )

    return unload_ok
