"""Heizklima – schlanke Heizungssteuerung für Olafs Home Assistant."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from collections import deque

from homeassistant.helpers.storage import Store

from .const import CONF_ENTRY_TYPE, DOMAIN, LOG_SIZE, PLATFORMS, TYPE_HOME
from .controller import HomeController, RoomController


CARD_URL = "/heizklima_static"


async def _register_card(hass: HomeAssistant) -> None:
    """Wochenplan-Karte ausliefern und im Frontend laden (ohne Ressourcen-Eintrag)."""
    from pathlib import Path

    from homeassistant.components.frontend import add_extra_js_url
    from homeassistant.components.http import StaticPathConfig
    from homeassistant.loader import async_get_integration

    base = Path(__file__).parent
    version = (await async_get_integration(hass, DOMAIN)).version
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARD_URL, str(base / "www"), False)]
    )
    add_extra_js_url(hass, f"{CARD_URL}/heizklima-plan-card.js?v={version}")


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    data = hass.data.setdefault(DOMAIN, {"rooms": {}})
    if not data.get("card"):
        data["card"] = True
        await _register_card(hass)
    if "log_store" not in data:
        # Protokoll überlebt Neustarts
        store = Store(hass, 1, f"{DOMAIN}.protokoll")
        data["log_store"] = store
        saved = await store.async_load() or []
        buf = data.setdefault("log", deque(maxlen=LOG_SIZE))
        if not buf:
            buf.extend(saved[:LOG_SIZE])
    if entry.data.get(CONF_ENTRY_TYPE) == TYPE_HOME:
        ctrl = HomeController(hass, entry)
        ctrl.rooms = data["rooms"]
        data["home"] = ctrl
    else:
        ctrl = RoomController(hass, entry)
        data["rooms"][entry.entry_id] = ctrl
    entry.runtime_data = ctrl
    # Plattformen zuerst: die Schalter stellen Schattenmodus/Schreiben wieder her
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await ctrl.async_start()
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    ctrl = entry.runtime_data
    await ctrl.async_stop()
    data = hass.data.get(DOMAIN, {})
    if entry.data.get(CONF_ENTRY_TYPE) == TYPE_HOME:
        data.pop("home", None)
    else:
        data.get("rooms", {}).pop(entry.entry_id, None)
    return ok
