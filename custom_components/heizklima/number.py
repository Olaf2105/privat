"""Eingabefeld: Komforttemperatur je Raum."""
from __future__ import annotations

from homeassistant.components.number import NumberMode, RestoreNumber
from homeassistant.const import EntityCategory, UnitOfTemperature

from .const import CONF_ENTRY_TYPE, TYPE_HOME
from .entity import HeizklimaEntity


async def async_setup_entry(hass, entry, async_add_entities):
    if entry.data.get(CONF_ENTRY_TYPE) == TYPE_HOME:
        async_add_entities([LimitNumber(entry, "heizgrenze_aus", 16.0), LimitNumber(entry, "heizgrenze_an", 14.0),
                            ColdAlarmHours(entry)])
        return
    async_add_entities([ComfortNumber(entry), PartyNumber(entry)])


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


class LimitNumber(HeizklimaEntity, RestoreNumber):
    """Heizgrenze: 24-h-Mittel draußen, ab dem die Heizung aus bzw. wieder an geht."""

    _attr_icon = "mdi:thermometer-auto"
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = 5
    _attr_native_max_value = 25
    _attr_native_step = 0.5
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS

    def __init__(self, entry, key, default):
        super().__init__(entry, key)
        self._key, self._default = key, default

    def _apply(self, v: float):
        sw = self.ctrl.summer_switch
        if self._key == "heizgrenze_aus":
            sw.off_above = v
        else:
            sw.on_below = v

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        self._apply(float(last.native_value) if last and last.native_value is not None else self._default)

    @property
    def native_value(self):
        sw = self.ctrl.summer_switch
        return sw.off_above if self._key == "heizgrenze_aus" else sw.on_below

    async def async_set_native_value(self, value: float) -> None:
        if self._key == "heizgrenze_aus":
            await self.ctrl.async_set_summer_limits(off_above=float(value))
        else:
            await self.ctrl.async_set_summer_limits(on_below=float(value))


class PartyNumber(HeizklimaEntity, RestoreNumber):
    """Partytemperatur des Raums; 0 = macht beim Partymodus nicht mit."""

    _attr_icon = "mdi:party-popper"
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_min_value = 0
    _attr_native_max_value = 26
    _attr_native_step = 0.5
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS

    def __init__(self, entry):
        super().__init__(entry, "partytemperatur")

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        if last and last.native_value is not None:
            self.ctrl.party_temp = float(last.native_value)

    @property
    def native_value(self):
        return self.ctrl.party_temp

    async def async_set_native_value(self, value: float) -> None:
        self.ctrl.party_temp = float(value)
        await self.ctrl.async_evaluate(force=True)
        self.async_write_ha_state()


class ColdAlarmHours(HeizklimaEntity, RestoreNumber):
    """Stunden, die ein Raum unter dem Ziel liegen darf, bevor der Kaltalarm kommt."""

    _attr_icon = "mdi:timer-alert-outline"
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = 0.5
    _attr_native_max_value = 12
    _attr_native_step = 0.5
    _attr_native_unit_of_measurement = "h"

    def __init__(self, entry):
        super().__init__(entry, "kaltalarm_stunden")

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        if last and last.native_value is not None:
            self.ctrl.cold_alarm_h = float(last.native_value)

    @property
    def native_value(self):
        return self.ctrl.cold_alarm_h

    async def async_set_native_value(self, value: float) -> None:
        self.ctrl.cold_alarm_h = float(value)
        self.async_write_ha_state()
