"""Einrichtung per UI."""
from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector as sel

from .const import *  # noqa: F403


def _ent(domain, multiple=False, device_class=None):
    flt = {"domain": domain}
    if device_class:
        flt["device_class"] = device_class
    return sel.EntitySelector(sel.EntitySelectorConfig(filter=[flt], multiple=multiple))


def _num(lo, hi, step, unit=None):
    cfg = {"min": lo, "max": hi, "step": step, "mode": sel.NumberSelectorMode.BOX}
    if unit:
        cfg["unit_of_measurement"] = unit
    return sel.NumberSelector(sel.NumberSelectorConfig(**cfg))


def _opt_key(key, cur, required=False):
    """Schlüssel mit aktuellem Wert als Vorschlag."""
    val = cur.get(key, DEFAULTS.get(key))
    kw = {"description": {"suggested_value": val}} if val not in (None, [], "") else {}
    return (vol.Required if required else vol.Optional)(key, **kw)


def home_schema(cur: dict) -> vol.Schema:
    return vol.Schema({
        _opt_key(CONF_PERSONS, cur): _ent("person", multiple=True),
        _opt_key(CONF_AWAY_DELAY, cur, True): _num(1, 120, 1, "min"),
        _opt_key(CONF_AWAY_LONG_HOURS, cur, True): _num(2, 168, 1, "h"),
        _opt_key(CONF_WEATHER, cur): _ent("weather"),
        _opt_key(CONF_OUTDOOR_TEMP, cur): _ent("sensor", device_class="temperature"),
        _opt_key(CONF_OUTDOOR_HUMIDITY, cur): _ent("sensor", device_class="humidity"),
        _opt_key(CONF_GRID_POWER, cur): _ent("sensor", device_class="power"),
        _opt_key(CONF_BATTERY_SOC, cur): _ent("sensor", device_class="battery"),
        _opt_key(CONF_BATTERY_START, cur, True): _num(50, 100, 1, "%"),
        _opt_key(CONF_BATTERY_STOP, cur, True): _num(20, 100, 1, "%"),
        _opt_key(CONF_PV_START_W, cur, True): _num(200, 10000, 50, "W"),
        _opt_key(CONF_PV_STOP_W, cur, True): _num(0, 5000, 50, "W"),
        _opt_key(CONF_PV_MIN_OUTDOOR, cur, True): _num(-20, 15, 0.5, "°C"),
        _opt_key(CONF_WOLF_CORRECTION, cur): _ent("number"),
        _opt_key(CONF_WOLF_BASE, cur, True): _num(-5, 5, 1),
        _opt_key(CONF_WOLF_MAX_DELTA, cur, True): _num(0, 3, 1),
    })


def room_schema(cur: dict, with_name: bool) -> vol.Schema:
    fields: dict = {}
    if with_name:
        fields[_opt_key(CONF_NAME, cur, True)] = sel.TextSelector()
    fields.update({
        _opt_key(CONF_TEMP_SENSOR, cur, True): _ent("sensor", device_class="temperature"),
        _opt_key(CONF_SENSOR_STALE, cur, True): _num(0, 720, 10, "min"),
        _opt_key(CONF_HUMIDITY_SENSOR, cur): _ent("sensor", device_class="humidity"),
        _opt_key(CONF_TRVS, cur, True): _ent("climate", multiple=True),
        _opt_key(CONF_WINDOWS, cur): _ent("binary_sensor", multiple=True),
        _opt_key(CONF_WINDOW_DELAY, cur, True): _num(0, 600, 10, "s"),
        _opt_key(CONF_EXTERNAL_HEAT, cur): _ent("binary_sensor"),
        _opt_key(CONF_PV_HEATER, cur): _ent("climate"),
        _opt_key(CONF_PRESENCE, cur): _ent("binary_sensor", multiple=True),
        _opt_key(CONF_ROOM_EMPTY_MIN, cur, True): _num(0, 240, 5, "min"),
        _opt_key(CONF_COMFORT, cur, True): _num(10, 26, 0.5, "°C"),
        _opt_key(CONF_NIGHT, cur, True): _num(10, 24, 0.5, "°C"),
        _opt_key(CONF_ECO, cur, True): _num(10, 24, 0.5, "°C"),
        _opt_key(CONF_AWAY_LONG, cur, True): _num(5, 22, 0.5, "°C"),
        _opt_key(CONF_SCHEDULE, cur): _ent("schedule"),
        _opt_key(CONF_DAY_START, cur, True): sel.TimeSelector(),
        _opt_key(CONF_DAY_END, cur, True): sel.TimeSelector(),
        _opt_key(CONF_PREHEAT, cur, True): sel.BooleanSelector(),
        _opt_key(CONF_HUMIDITY_LIMIT, cur, True): _num(40, 90, 1, "%"),
        _opt_key(CONF_GUEST_TEMP, cur): _num(0, 26, 0.5, "°C"),
        _opt_key(CONF_BOOST_MINUTES, cur, True): _num(5, 180, 5, "min"),
        _opt_key(CONF_BOOST_DELTA, cur, True): _num(0.5, 5, 0.5, "K"),
    })
    return vol.Schema(fields)


class HeizklimaConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        has_home = any(
            e.data.get(CONF_ENTRY_TYPE) == TYPE_HOME for e in self._async_current_entries()
        )
        if not has_home:
            return await self.async_step_home()
        return await self.async_step_room()

    async def async_step_home(self, user_input: dict[str, Any] | None = None):
        if user_input is not None:
            return self.async_create_entry(
                title="Zuhause", data={CONF_ENTRY_TYPE: TYPE_HOME, **user_input}
            )
        return self.async_show_form(step_id="home", data_schema=home_schema({}))

    async def async_step_room(self, user_input: dict[str, Any] | None = None):
        errors = {}
        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            if any(e.title == name for e in self._async_current_entries()):
                errors[CONF_NAME] = "already_configured"
            else:
                return self.async_create_entry(
                    title=name, data={CONF_ENTRY_TYPE: TYPE_ROOM, **user_input, CONF_NAME: name}
                )
        return self.async_show_form(
            step_id="room", data_schema=room_schema(user_input or {}, True), errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(entry):
        return OptionsFlow()


class OptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        entry = self.config_entry
        cur = {**entry.data, **entry.options}
        schema = (
            home_schema(cur) if entry.data.get(CONF_ENTRY_TYPE) == TYPE_HOME
            else room_schema(cur, False)
        )
        if user_input is not None:
            # Geleerte optionale Felder explizit leeren, sonst gilt der alte Wert
            data = {str(k): user_input.get(str(k)) for k in schema.schema}
            return self.async_create_entry(data=data)
        return self.async_show_form(step_id="init", data_schema=schema)
