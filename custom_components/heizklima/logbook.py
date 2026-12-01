"""Einträge im HA-Logbuch."""
from __future__ import annotations

from homeassistant.components.logbook import (
    LOGBOOK_ENTRY_ENTITY_ID,
    LOGBOOK_ENTRY_MESSAGE,
    LOGBOOK_ENTRY_NAME,
)
from homeassistant.core import Event, HomeAssistant, callback

from .const import DOMAIN, EVENT_LOG


@callback
def async_describe_events(hass: HomeAssistant, async_describe_event) -> None:
    @callback
    def describe(event: Event) -> dict:
        d = event.data
        msg = d.get("titel", "")
        if d.get("grund"):
            msg += f" – Warum: {d['grund']}"
        out = {LOGBOOK_ENTRY_NAME: f"Heizklima {d.get('raum', '')}", LOGBOOK_ENTRY_MESSAGE: msg}
        if d.get("entity_id"):
            out[LOGBOOK_ENTRY_ENTITY_ID] = d["entity_id"]
        return out

    async_describe_event(DOMAIN, EVENT_LOG, describe)
