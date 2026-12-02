"""Sensoren."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, UnitOfPower, UnitOfTemperature, UnitOfTime

from . import logic
from .const import (
    CONF_ENTRY_TYPE, SYNC_DRIFT, SYNC_FAILED, SYNC_OK, SYNC_PENDING, SYNC_SHADOW,
    SYNC_UNAVAILABLE, TYPE_HOME,
)
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import DOMAIN, SIGNAL_HOME_UPDATE
from .entity import HeizklimaEntity

ROOM_STATUS = [logic.S_HEAT, logic.S_IDLE, logic.S_WINDOW, logic.S_STOVE, logic.S_AWAY,
               logic.S_NIGHT, logic.S_PREHEAT, logic.S_MANUAL, logic.S_OFF, logic.S_EMPTY,
               logic.S_NO_SENSOR, logic.S_BOOST, logic.S_GUESTS, logic.S_SUMMER, logic.S_PARTY]


@dataclass(frozen=True, kw_only=True)
class Desc(SensorEntityDescription):
    value: Callable[[Any], Any]
    attrs: Callable[[Any], dict] | None = None


ROOM = [
    Desc(key="status", device_class=SensorDeviceClass.ENUM, options=ROOM_STATUS,
         value=lambda c: c.status,
         attrs=lambda c: {"ziel": c.target, "schattenmodus": c.shadow, "trv_soll": c.planned,
                          "notbetrieb_trv_fuehler": c.sensor_fallback}),
    Desc(key="synchronisierung", device_class=SensorDeviceClass.ENUM,
         options=[SYNC_OK, SYNC_PENDING, SYNC_FAILED, SYNC_DRIFT, SYNC_UNAVAILABLE, SYNC_SHADOW],
         value=lambda c: c.sync_state, attrs=lambda c: {"thermostate": c.sync}),
    Desc(key="batterie_min", device_class=SensorDeviceClass.BATTERY,
         native_unit_of_measurement=PERCENTAGE, state_class=SensorStateClass.MEASUREMENT,
         value=lambda c: c.battery_min, attrs=lambda c: {"geraete": c.batteries}),
    Desc(key="ventil", native_unit_of_measurement=PERCENTAGE, icon="mdi:valve",
         state_class=SensorStateClass.MEASUREMENT, value=lambda c: c.valve_max,
         attrs=lambda c: {"ventile": c.valves}),
    Desc(key="waermebedarf", native_unit_of_measurement=UnitOfTemperature.KELVIN,
         state_class=SensorStateClass.MEASUREMENT, suggested_display_precision=1,
         value=lambda c: c.demand),
    Desc(key="taupunkt", device_class=SensorDeviceClass.TEMPERATURE,
         native_unit_of_measurement=UnitOfTemperature.CELSIUS,
         state_class=SensorStateClass.MEASUREMENT, value=lambda c: c.dew_point),
    Desc(key="absolute_feuchte", device_class=SensorDeviceClass.ABSOLUTE_HUMIDITY,
         native_unit_of_measurement="g/m³", state_class=SensorStateClass.MEASUREMENT,
         value=lambda c: c.abs_humidity),
    Desc(key="wandfeuchte", native_unit_of_measurement=PERCENTAGE,
         state_class=SensorStateClass.MEASUREMENT, value=lambda c: c.mold_rh_wall),
    Desc(key="lueftung", device_class=SensorDeviceClass.ENUM,
         options=[logic.VENT_OK, logic.VENT_AIR, logic.VENT_NO_USE],
         value=lambda c: c.vent, attrs=lambda c: {"minuten": c.vent_minutes}),
]

HOME = [
    Desc(key="anwesenheit", device_class=SensorDeviceClass.ENUM,
         options=[logic.HOME, logic.AWAY, logic.AWAY_LONG],
         value=lambda h: h.presence.state, attrs=lambda h: {"zuhause": h.persons_home}),
    Desc(key="pv_ueberschuss", device_class=SensorDeviceClass.POWER,
         native_unit_of_measurement=UnitOfPower.WATT, state_class=SensorStateClass.MEASUREMENT,
         value=lambda h: h.surplus_w,
         attrs=lambda h: {"speicher_soc": h.battery_soc, "speicher_voll": h.battery_ok,
                          "pv_heizen": h.pv_active}),
    Desc(key="wolf_korrektur_soll", state_class=SensorStateClass.MEASUREMENT,
         value=lambda h: h.wolf_target,
         attrs=lambda h: {"aktuell": h.wolf_current, "grund": h.wolf_reason,
                          "schreiben": h.write_enabled}),
    Desc(key="waermebedarf_max", native_unit_of_measurement=UnitOfTemperature.KELVIN,
         state_class=SensorStateClass.MEASUREMENT, value=lambda h: h.demand,
         attrs=lambda h: {r.name: r.demand for r in h.rooms.values()}),
    Desc(key="batterie_min_haus", device_class=SensorDeviceClass.BATTERY,
         native_unit_of_measurement=PERCENTAGE, state_class=SensorStateClass.MEASUREMENT,
         value=lambda h: min((r.battery_min for r in h.rooms.values() if r.battery_min is not None), default=None),
         attrs=lambda h: {"schwach": {f"{r.name}: {n}": v for r in h.rooms.values()
                                      for n, v in r.batteries.items() if v is not None and v <= 20},
                          "alle": {f"{r.name}: {n}": v for r in h.rooms.values()
                                   for n, v in sorted(r.batteries.items(), key=lambda x: x[1] or 999)}}),
    Desc(key="aussentemperatur", device_class=SensorDeviceClass.TEMPERATURE,
         native_unit_of_measurement=UnitOfTemperature.CELSIUS,
         state_class=SensorStateClass.MEASUREMENT, value=lambda h: h.outdoor_temp),
    Desc(key="aussen_mittel_24h", device_class=SensorDeviceClass.TEMPERATURE,
         native_unit_of_measurement=UnitOfTemperature.CELSIUS,
         state_class=SensorStateClass.MEASUREMENT, value=lambda h: h.out_mean,
         attrs=lambda h: {"sommerbetrieb": h.summer, "modus": h.summer_mode,
                          "heizgrenze_aus": h.summer_switch.off_above,
                          "heizgrenze_an": h.summer_switch.on_below}),
]


async def async_setup_entry(hass, entry, async_add_entities):
    if entry.data.get(CONF_ENTRY_TYPE) == TYPE_HOME:
        async_add_entities([*(HkSensor(entry, d) for d in HOME), LogSensor(entry)])
    else:
        async_add_entities(HkSensor(entry, d) for d in ROOM)


class LogSensor(HeizklimaEntity, SensorEntity):
    """Letzte Protokolleinträge (neueste zuerst) für Dashboard-Karten."""

    _attr_icon = "mdi:text-box-search-outline"
    _unrecorded_attributes = frozenset({"eintraege"})

    def __init__(self, entry):
        super().__init__(entry, "protokoll")

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(
            self.hass, SIGNAL_HOME_UPDATE + "_log", self.async_write_ha_state))

    def _log(self):
        return list(self.hass.data.get(DOMAIN, {}).get("log", []))

    @property
    def native_value(self):
        log = self._log()
        return f"{log[0]['raum']}: {log[0]['titel']}"[:250] if log else None

    @property
    def extra_state_attributes(self):
        return {"eintraege": self._log()[:50]}


class HkSensor(HeizklimaEntity, SensorEntity):
    entity_description: Desc

    def __init__(self, entry, desc: Desc):
        super().__init__(entry, desc.key)
        self.entity_description = desc

    @property
    def native_value(self):
        return self.entity_description.value(self.ctrl)

    @property
    def extra_state_attributes(self):
        if self.entity_description.attrs:
            return self.entity_description.attrs(self.ctrl)
        return None
