"""Auswahl: Boost-Dauer je Raum."""
from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.helpers.restore_state import RestoreEntity

from .const import BOOST_OPTIONS, CONF_BOOST_MINUTES, CONF_ENTRY_TYPE, DEFAULTS, TYPE_HOME
from .entity import HeizklimaEntity


async def async_setup_entry(hass, entry, async_add_entities):
    if entry.data.get(CONF_ENTRY_TYPE) == TYPE_HOME:
        async_add_entities([SummerMode(entry)])
        return
    async_add_entities([BoostDuration(entry)])


class BoostDuration(HeizklimaEntity, SelectEntity, RestoreEntity):
    _attr_icon = "mdi:timer-outline"
    _attr_options = BOOST_OPTIONS
    _attr_unit_of_measurement = "min"

    def __init__(self, entry):
        super().__init__(entry, "boost_dauer")

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last and last.state in BOOST_OPTIONS:
            self.ctrl.boost_minutes = int(last.state)
        else:
            default = int(entry_opt(self.entry))
            self.ctrl.boost_minutes = default if str(default) in BOOST_OPTIONS else 30

    @property
    def current_option(self):
        return str(self.ctrl.boost_minutes or 30)

    async def async_select_option(self, option: str) -> None:
        await self.ctrl.async_set_boost_minutes(int(option))


def entry_opt(entry):
    return entry.options.get(CONF_BOOST_MINUTES, entry.data.get(CONF_BOOST_MINUTES, DEFAULTS[CONF_BOOST_MINUTES]))


SUMMER_OPTIONS = ["auto", "sommer", "heizen"]


class SummerMode(HeizklimaEntity, SelectEntity, RestoreEntity):
    """Sommerbetrieb: automatisch nach Heizgrenze, oder von Hand erzwingen."""

    _attr_icon = "mdi:weather-sunny"
    _attr_options = SUMMER_OPTIONS

    def __init__(self, entry):
        super().__init__(entry, "sommerbetrieb")

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last and last.state in SUMMER_OPTIONS:
            self.ctrl.summer_mode = last.state

    @property
    def current_option(self):
        return self.ctrl.summer_mode

    async def async_select_option(self, option: str) -> None:
        await self.ctrl.async_set_summer_mode(option)
