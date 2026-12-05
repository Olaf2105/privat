"""Raum-Thermostat."""
from __future__ import annotations

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.helpers.restore_state import RestoreEntity

from . import logic
from .const import CONF_ENTRY_TYPE, TYPE_HOME
from .entity import HeizklimaEntity

HEATING = (logic.S_HEAT, logic.S_PREHEAT, logic.S_BOOST)


async def async_setup_entry(hass, entry, async_add_entities):
    if entry.data.get(CONF_ENTRY_TYPE) == TYPE_HOME:
        return
    async_add_entities([RoomClimate(entry)])


class RoomClimate(HeizklimaEntity, ClimateEntity, RestoreEntity):
    _attr_name = None  # Gerätename = Raumname
    _attr_hvac_modes = [HVACMode.HEAT, HVACMode.OFF]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_target_temperature_step = 0.5
    _attr_min_temp = 5
    _attr_max_temp = 28

    def __init__(self, entry):
        super().__init__(entry, "thermostat")

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.ctrl._climate_id = self.entity_id
        if (last := await self.async_get_last_state()) is not None and last.state == HVACMode.OFF:
            self.ctrl.hvac_off = True

    @property
    def native_current_temperature(self):
        return self.ctrl.current

    @property
    def current_humidity(self):
        return self.ctrl.humidity

    @property
    def native_target_temperature(self):
        return self.ctrl.target

    @property
    def hvac_mode(self):
        return HVACMode.OFF if self.ctrl.hvac_off else HVACMode.HEAT

    @property
    def hvac_action(self):
        if self.ctrl.hvac_off or self.ctrl.status == logic.S_WINDOW:
            return HVACAction.OFF
        current = self.ctrl.current
        if current is not None and current < self.ctrl.target - 0.2:
            return HVACAction.HEATING
        return HVACAction.IDLE

    @property
    def extra_state_attributes(self):
        c = self.ctrl
        return {
            "status": c.status,
            "schattenmodus": c.shadow,
            "notbetrieb_trv_fuehler": c.sensor_fallback,
            "trv_soll": c.planned,
            "ventile": c.valves,
            "trv_versatz": {k: round(v.value, 2) for k, v in c.offsets.items()},
            "nachschub_k": round(c.push, 2),
            "manuell_bis": c.manual_until.isoformat() if c.manual_until else None,
            "aufheizrate_k_h": c.rate.rate,
            "lern_episoden": c.rate.episodes,
            "pv_heizen": c.pv_heating,
            "zeitplan_aktiv": c.schedule_active,
            "boost_bis": c.boost_until.isoformat() if c.boost_until else None,
            "wochenplan": c.week_plan(),
            "nacht_temp": c.night_temp_value,
            "raumfuehler": c.entry.options.get("temp_sensor", c.entry.data.get("temp_sensor")),
        }

    async def async_set_temperature(self, **kwargs):
        if (t := kwargs.get(ATTR_TEMPERATURE)) is not None:
            await self.ctrl.async_set_manual(float(t))

    async def async_set_hvac_mode(self, hvac_mode):
        await self.ctrl.async_set_off(hvac_mode == HVACMode.OFF)

    async def async_turn_on(self):
        await self.ctrl.async_set_off(False)

    async def async_turn_off(self):
        await self.ctrl.async_set_off(True)
