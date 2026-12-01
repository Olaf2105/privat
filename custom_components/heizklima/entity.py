"""Basis-Entität."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import CONF_ENTRY_TYPE, DOMAIN, SIGNAL_HOME_UPDATE, SIGNAL_ROOM_UPDATE, TYPE_HOME


class HeizklimaEntity(Entity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: ConfigEntry, key: str) -> None:
        self.entry = entry
        self.ctrl = entry.runtime_data
        self.is_home = entry.data.get(CONF_ENTRY_TYPE) == TYPE_HOME
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Heizklima Zuhause" if self.is_home else f"Heizklima {entry.title}",
            manufacturer="Heizklima",
            model="Zuhause" if self.is_home else "Raum",
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        signal = SIGNAL_HOME_UPDATE if self.is_home else SIGNAL_ROOM_UPDATE.format(self.entry.entry_id)
        self.async_on_remove(async_dispatcher_connect(self.hass, signal, self.async_write_ha_state))
