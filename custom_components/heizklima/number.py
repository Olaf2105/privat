"""Eingabefeld: Komforttemperatur je Raum."""
from __future__ import annotations

from homeassistant.components.number import NumberMode, RestoreNumber
from homeassistant.const import UnitOfTemperature

from .const import CONF_ENTRY_TYPE, TYPE_HOME
from .entity import HeizklimaEntity


async def async_setup_entry(hass, entry, async_add_entities):
    if entry.data.get(CONF_ENTRY_TYPE) == TYPE_HOME:
        return
    async_add_entities([ComfortNumber(entry)])


class ComfortNumber(HeizklimaEntity, RestoreNumber):
    """Komforttemperatur – gilt in Zeitplan-Blöcken ohne eigene Temperatur."""

    _attr_icon = "mdi:thermometer-chevron-up"
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = 10
    _attr_native_max_value = 26
    _attr_native_step = 0.5
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS

    def __init__(self, entry):
        super().__init__(entry, "komfort")

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        if last and last.native_value is not None:
            self.ctrl.comfort_override = float(last.native_value)

    @property
    def native_value(self):
        return self.ctrl.comfort_value

    async def async_set_native_value(self, value: float) -> None:
        await self.ctrl.async_set_comfort(float(value))
