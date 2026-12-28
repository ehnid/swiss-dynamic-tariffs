"""Forecast completeness for automations."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .entity import SwissDynamicTariffsEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([TomorrowAvailable(hass.data[DOMAIN][entry.entry_id], entry)])


class TomorrowAvailable(SwissDynamicTariffsEntity, BinarySensorEntity):
    """Indicate a gap-free publication for tomorrow."""

    _attr_has_entity_name = True
    _attr_translation_key = "tomorrow_available"

    @property
    def unique_id(self) -> str:
        return f"{DOMAIN}_{self._entry.entry_id}_tomorrow_available"

    @property
    def is_on(self) -> bool:
        return self.coordinator.tomorrow_available
