"""Schalter: Schattenmodus je Raum, Schreiben für Wolf & PV."""
from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.helpers.restore_state import RestoreEntity

from .const import CONF_ENTRY_TYPE, CONF_PV_HEATER, TYPE_HOME
from .entity import HeizklimaEntity


async def async_setup_entry(hass, entry, async_add_entities):
    if entry.data.get(CONF_ENTRY_TYPE) == TYPE_HOME:
        async_add_entities([WriteSwitch(entry), GuestSwitch(entry), PartySwitch(entry)])
    else:
        entities = [ShadowSwitch(entry), BoostSwitch(entry)]
        if entry.options.get(CONF_PV_HEATER, entry.data.get(CONF_PV_HEATER)):
            entities.append(PvAllowedSwitch(entry))
        async_add_entities(entities)


class ShadowSwitch(HeizklimaEntity, SwitchEntity, RestoreEntity):
    """An = nur rechnen und anzeigen, nichts an Thermostate senden."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:ghost-outline"

    def __init__(self, entry):
        super().__init__(entry, "schattenmodus")

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        # Standard: Schattenmodus AN (sicher neben Raumklima)
        self.ctrl.shadow = last is None or last.state != "off"

    @property
    def is_on(self):
        return self.ctrl.shadow

    async def async_turn_on(self, **kwargs):
        await self.ctrl.async_set_shadow(True)

    async def async_turn_off(self, **kwargs):
        await self.ctrl.async_set_shadow(False)


class WriteSwitch(HeizklimaEntity, SwitchEntity, RestoreEntity):
    """An = Wolf-Korrektur und PV-Klimaanlage wirklich schalten."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:pencil-lock"

    def __init__(self, entry):
        super().__init__(entry, "schreiben")

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        self.ctrl.write_enabled = last is not None and last.state == "on"

    @property
    def is_on(self):
        return self.ctrl.write_enabled

    async def async_turn_on(self, **kwargs):
        self.ctrl.write_enabled = True
        await self.ctrl._evaluate()

    async def async_turn_off(self, **kwargs):
        self.ctrl.write_enabled = False
        await self.ctrl.async_restore_wolf_base()
        for room in self.ctrl.rooms.values():
            if room.pv_heating and not room.shadow:
                await room._pv_heater(False)
        await self.ctrl._evaluate()


class PvAllowedSwitch(HeizklimaEntity, SwitchEntity, RestoreEntity):
    """Aus = Klimaanlage wird nie per PV-Überschuss zugeschaltet."""

    _attr_icon = "mdi:air-conditioner"

    def __init__(self, entry):
        super().__init__(entry, "pv_klima_erlaubt")

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        self.ctrl.pv_allowed = last is None or last.state != "off"

    @property
    def is_on(self):
        return self.ctrl.pv_allowed

    async def async_turn_on(self, **kwargs):
        await self.ctrl.async_set_pv_allowed(True)

    async def async_turn_off(self, **kwargs):
        await self.ctrl.async_set_pv_allowed(False)


class BoostSwitch(HeizklimaEntity, SwitchEntity):
    """Schnell aufheizen: Ventile voll auf für X Minuten (Komfort + Delta)."""

    _attr_icon = "mdi:fire"

    def __init__(self, entry):
        super().__init__(entry, "boost")

    @property
    def is_on(self):
        return self.ctrl.boost_until is not None

    @property
    def extra_state_attributes(self):
        b = self.ctrl.boost_until
        return {"bis": b.isoformat() if b else None}

    async def async_turn_on(self, **kwargs):
        await self.ctrl.async_set_boost(True)

    async def async_turn_off(self, **kwargs):
        await self.ctrl.async_set_boost(False)


class GuestSwitch(HeizklimaEntity, SwitchEntity, RestoreEntity):
    """Gäste da: Gästeräume auf Gästetemperatur, Haus gilt als bewohnt."""

    _attr_icon = "mdi:account-multiple"

    def __init__(self, entry):
        super().__init__(entry, "gaeste")

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        self.ctrl.guests = last is not None and last.state == "on"

    @property
    def is_on(self):
        return self.ctrl.guests

    async def async_turn_on(self, **kwargs):
        self.ctrl.guests = True
        await self.ctrl._evaluate()

    async def async_turn_off(self, **kwargs):
        self.ctrl.guests = False
        await self.ctrl._evaluate()


class PartySwitch(HeizklimaEntity, SwitchEntity, RestoreEntity):
    """Partymodus: beteiligte Räume halten ihre Partytemperatur bis 2 Uhr,
    Wolf ohne Nachtabsenkung (Programmwahl „Permanent“)."""

    _attr_icon = "mdi:party-popper"

    def __init__(self, entry):
        super().__init__(entry, "party")

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state == "on":
            from homeassistant.util import dt as dt_util

            until = dt_util.parse_datetime(last.attributes.get("bis") or "")
            if until:
                # läuft weiter; ist 2 Uhr schon vorbei, beendet der nächste Takt ihn sauber
                self.ctrl.party_on, self.ctrl.party_until = True, until
                self.ctrl.party_prev_prog = last.attributes.get("wolf_vorher")

    @property
    def is_on(self):
        return self.ctrl.party_on

    @property
    def extra_state_attributes(self):
        c = self.ctrl
        return {"bis": c.party_until.isoformat() if c.party_until else None,
                "wolf_vorher": c.party_prev_prog}

    async def async_turn_on(self, **kwargs):
        await self.ctrl.async_set_party(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs):
        await self.ctrl.async_set_party(False)
        self.async_write_ha_state()
