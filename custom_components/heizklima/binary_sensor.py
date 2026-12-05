"""Binärsensoren."""
from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity

from .const import CONF_ENTRY_TYPE, TYPE_HOME
from .entity import HeizklimaEntity


async def async_setup_entry(hass, entry, async_add_entities):
    if entry.data.get(CONF_ENTRY_TYPE) == TYPE_HOME:
        async_add_entities([HkBinary(entry, "pv_heizen", None, lambda c: c.pv_active)])
    else:
        async_add_entities([
            HkBinary(entry, "fenster", BinarySensorDeviceClass.WINDOW, lambda c: c.window_open),
            HkBinary(entry, "schimmelrisiko", BinarySensorDeviceClass.MOISTURE, lambda c: c.mold),
            ColdAlarm(entry),
        ])


class HkBinary(HeizklimaEntity, BinarySensorEntity):
    def __init__(self, entry, key, device_class, fn):
        super().__init__(entry, key)
        self._attr_device_class = device_class
        self._fn = fn

    @property
    def is_on(self):
        return bool(self._fn(self.ctrl))


class ColdAlarm(HkBinary):
    """An, wenn der Raum länger als die Kaltalarm-Zeit deutlich unter dem Ziel liegt."""

    _attr_icon = "mdi:snowflake-alert"

    def __init__(self, entry):
        super().__init__(entry, "kaltalarm", BinarySensorDeviceClass.PROBLEM, lambda c: c.cold_alarm)

    @property
    def extra_state_attributes(self):
        c = self.ctrl
        return {
            "unter_ziel_seit": c.cold_since.isoformat() if c.cold_since else None,
            "ist": c.current,
            "ziel": c.target,
        }
