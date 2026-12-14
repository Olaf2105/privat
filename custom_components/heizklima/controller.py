"""Regler für Zuhause (Hub) und Räume."""
from __future__ import annotations

import asyncio
import logging
from collections import deque
from datetime import datetime, time, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_HOME, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect, async_dispatcher_send
from homeassistant.components import persistent_notification
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import logic
from .const import *  # noqa: F403

_LOGGER = logging.getLogger(__name__)

BAD = (None, STATE_UNAVAILABLE, STATE_UNKNOWN, "")


def _trv_on_mode(st) -> str | None:
    """Betriebsart, in der ein TRV dem Sollwert folgt.

    Tuya-Köpfe (z. B. TRV602Z) mit Preset „on“ legen bei „heat“ das Preset
    „on“ = Ventil dauerhaft 100 % auf. Dort regelt nur „auto“ auf den Sollwert.
    """
    modes = st.attributes.get("hvac_modes") or []
    presets = st.attributes.get("preset_modes") or []
    if "on" in presets and "comfort" in presets and "auto" in modes:
        return "auto"
    if "heat" in modes:
        return "heat"
    return None


def _tuya_forced_open(st) -> bool:
    presets = st.attributes.get("preset_modes") or []
    return "comfort" in presets and st.attributes.get("preset_mode") == "on"


def _opt(entry: ConfigEntry, key: str) -> Any:
    if key in entry.options:
        return entry.options[key]
    if key in entry.data:
        return entry.data[key]
    return DEFAULTS.get(key)


def _time(val: str | None, fallback: str) -> time:
    try:
        return time.fromisoformat(val or fallback)
    except ValueError:
        return time.fromisoformat(fallback)


class Base:
    """Gemeinsame Helfer."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self._unsubs: list = []

    def num(self, entity_id: str | None, attr: str | None = None) -> float | None:
        if not entity_id:
            return None
        st = self.hass.states.get(entity_id)
        if st is None:
            return None
        raw = st.attributes.get(attr) if attr else st.state
        if raw in BAD:
            return None
        try:
            return float(raw)
        except (TypeError, ValueError):
            return None

    def is_on(self, entity_id: str | None) -> bool:
        st = self.hass.states.get(entity_id) if entity_id else None
        return st is not None and st.state == STATE_ON

    def log(self, raum: str, art: str, titel: str, grund: str = "", entity_id: str | None = None) -> None:
        """Protokolleintrag: HA-Logbuch (Event) + Ringpuffer für die Karte."""
        data = {"raum": raum, "art": art, "titel": titel, "grund": grund,
                "zeit": dt_util.now().isoformat(timespec="seconds")}
        if entity_id:
            data["entity_id"] = entity_id
        buf = self.hass.data.setdefault(DOMAIN, {}).setdefault("log", deque(maxlen=LOG_SIZE))
        buf.appendleft(data)
        if store := self.hass.data[DOMAIN].get("log_store"):
            store.async_delay_save(lambda: list(buf), 10)
        self.hass.bus.async_fire(EVENT_LOG, data)
        async_dispatcher_send(self.hass, SIGNAL_HOME_UPDATE + "_log")

    async def async_stop(self) -> None:
        for u in self._unsubs:
            u()
        self._unsubs.clear()


# ====================================================================== Hub


class HomeController(Base):
    """Anwesenheit, Außenwerte, PV-Überschuss, Wolf-Korrektur."""

    def __init__(self, hass, entry) -> None:
        super().__init__(hass, entry)
        self.write_enabled = False  # Schalter „Wolf & PV schreiben“
        self.guests = False         # Schalter „Gäste da“
        self.presence = logic.PresenceDebouncer(
            delay=timedelta(minutes=_opt(entry, CONF_AWAY_DELAY)),
            long_after=timedelta(hours=_opt(entry, CONF_AWAY_LONG_HOURS)),
        )
        self.pv = logic.PvSwitch(
            start_w=_opt(entry, CONF_PV_START_W),
            stop_w=_opt(entry, CONF_PV_STOP_W),
            hold=timedelta(seconds=PV_HOLD),
        )
        self.rooms: dict[str, RoomController] = {}
        self.outdoor_temp: float | None = None
        self.outdoor_humidity: float | None = None
        self.surplus_w: float | None = None
        self.pv_active = False
        self.battery_soc: float | None = None
        self.battery_ok = True
        self.wolf_target: int | None = None
        self.wolf_current: float | None = None
        self.wolf_reason = ""
        self.demand: float | None = None
        self.persons_home: list[str] = []
        self._wolf_last_write: datetime | None = None
        # Heizgrenze (Sommerbetrieb)
        self.out_samples: list[tuple[datetime, float]] = []
        self.out_mean: float | None = None
        self.summer_switch = logic.SummerSwitch()
        self.summer_mode = "auto"   # auto | sommer | heizen
        self.summer = False
        self.cold_alarm_h = 3.0  # Kaltalarm nach so vielen Stunden unter Ziel
        # Partymodus
        self.party_on = False
        self.party_until: datetime | None = None
        self.party_prev_prog: str | None = None

    async def async_start(self) -> None:
        watch = [*(_opt(self.entry, CONF_PERSONS) or [])]
        for k in (CONF_BATTERY_SOC, CONF_GRID_POWER, CONF_OUTDOOR_TEMP, CONF_OUTDOOR_HUMIDITY, CONF_WEATHER):
            if _opt(self.entry, k):
                watch.append(_opt(self.entry, k))
        if watch:
            self._unsubs.append(async_track_state_change_event(self.hass, watch, self._on_change))
        self._unsubs.append(async_track_time_interval(self.hass, self._tick, timedelta(minutes=1)))
        # Letzte Wolf-Änderung aus dem (dauerhaften) Protokoll: Mindestabstand gilt auch über Neustarts
        for item in self.hass.data.get(DOMAIN, {}).get("log", []):
            if item.get("art") == "wolf":
                self._wolf_last_write = dt_util.parse_datetime(item.get("zeit", ""))
                break
        # Anwesenheit über Neustarts retten: sonst gilt nach jedem Neustart erst
        # wieder „zuhause“, bis die Entprellzeit erneut abgelaufen ist
        self._presence_store = Store(self.hass, 1, f"{DOMAIN}.anwesenheit")
        saved = await self._presence_store.async_load() or {}
        self.summer_switch.active = bool(saved.get("sommer_auto", False))
        if self.summer_mode == "auto":
            self.summer = self.summer_switch.active
        if saved.get("state"):
            self.presence.state = saved["state"]
            if saved.get("left_at"):
                self.presence._left_at = dt_util.parse_datetime(saved["left_at"])
        else:
            # Nichts gespeichert: ist beim Start niemand da, gilt das als schon länger so
            persons = _opt(self.entry, CONF_PERSONS) or []
            if persons and not self.guests and not any(
                (s := self.hass.states.get(p)) and s.state == STATE_HOME for p in persons
            ):
                self.presence._left_at = dt_util.now() - self.presence.delay
        await self._seed_outdoor()
        await self._evaluate()

    async def _seed_outdoor(self) -> None:
        """Außentemperatur der letzten 24 h aus dem Recorder holen (für die Heizgrenze)."""
        ent = _opt(self.entry, CONF_OUTDOOR_TEMP)
        if not ent:
            return
        try:
            from homeassistant.components.recorder import get_instance, history

            start = dt_util.utcnow() - timedelta(hours=24)
            res = await get_instance(self.hass).async_add_executor_job(
                lambda: history.state_changes_during_period(
                    self.hass, start, None, ent, include_start_time_state=True
                )
            )
            for st in res.get(ent, []):
                try:
                    self.out_samples.append((max(st.last_changed, start), float(st.state)))
                except (TypeError, ValueError):
                    continue
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Außentemperatur-Verlauf nicht lesbar: %s", err)

    async def async_set_summer_mode(self, mode: str) -> None:
        self.summer_mode = mode
        await self._evaluate()

    async def async_set_summer_limits(self, off_above: float | None = None, on_below: float | None = None) -> None:
        if off_above is not None:
            self.summer_switch.off_above = off_above
        if on_below is not None:
            self.summer_switch.on_below = on_below
        await self._evaluate()

    def _update_summer(self, now: datetime) -> None:
        if self.outdoor_temp is not None:
            if not self.out_samples or self.out_samples[-1][1] != self.outdoor_temp \
                    or (now - self.out_samples[-1][0]).total_seconds() >= 600:
                self.out_samples.append((now, self.outdoor_temp))
        cutoff = now - timedelta(hours=25)
        self.out_samples = [p for p in self.out_samples if p[0] >= cutoff]
        self.out_mean = logic.mean_24h(self.out_samples, now)
        auto = self.summer_switch.update(self.out_mean)
        was = self.summer
        self.summer = True if self.summer_mode == "sommer" else False if self.summer_mode == "heizen" else auto
        if self.summer != was:
            why = {"sommer": "von Hand erzwungen", "heizen": "von Hand: Heizen"}.get(
                self.summer_mode,
                f"24-h-Mittel {self.out_mean:g} °C" if self.out_mean is not None else "automatisch",
            )
            self.log("Zuhause", "sommer", "Sommerbetrieb an – Heizung aus" if self.summer else "Sommerbetrieb aus – Heizung an", why)
            for r in self.rooms.values():
                self.hass.async_create_task(r.async_evaluate(force=True))
        if getattr(self, "_presence_store", None):
            self._save_presence()

    def _save_presence(self) -> None:
        left = self.presence._left_at
        data = {"state": self.presence.state, "left_at": left.isoformat() if left else None,
                "sommer_auto": self.summer_switch.active}
        if data != getattr(self, "_presence_saved", None):
            self._presence_saved = data
            self._presence_store.async_delay_save(lambda: data, 5)

    @callback
    def _on_change(self, _event: Event) -> None:
        self.hass.async_create_task(self._evaluate())

    async def _tick(self, _now) -> None:
        if self.party_on and self.party_until and dt_util.now() >= self.party_until:
            await self.async_set_party(False, why="Ende 2 Uhr erreicht")
        await self._evaluate()

    def _wolf_program_entity(self) -> str | None:
        """Programmwahl-Select der Wolf (gleiches Gerät wie die Sollwertkorrektur)."""
        ent = _opt(self.entry, CONF_WOLF_CORRECTION)
        if not ent:
            return None
        reg = er.async_get(self.hass)
        e = reg.async_get(ent)
        if not e or not e.device_id:
            return None
        for c in er.async_entries_for_device(reg, e.device_id):
            if c.domain == "select" and "programmwahl" in c.entity_id:
                return c.entity_id
        return None

    async def async_set_party(self, on: bool, why: str = "von Hand") -> None:
        now = dt_util.now()
        prog = self._wolf_program_entity()
        if on:
            end = now.replace(hour=2, minute=0, second=0, microsecond=0)
            if end <= now:
                end += timedelta(days=1)
            self.party_on, self.party_until = True, end
            if prog and self.write_enabled:
                st = self.hass.states.get(prog)
                if st and st.state not in ("Permanent",) + tuple(BAD):
                    self.party_prev_prog = st.state
                await self.hass.services.async_call(
                    "select", "select_option", {"entity_id": prog, "option": "Permanent"}, blocking=False)
            self.log("Zuhause", "party", "Partymodus an – bis 2 Uhr",
                     "Stube & Gäste-WC halten Temperatur" + (", Wolf ohne Nachtabsenkung" if prog and self.write_enabled else ""))
        else:
            if not self.party_on:
                return
            self.party_on, self.party_until = False, None
            if prog and self.write_enabled:
                await self.hass.services.async_call(
                    "select", "select_option",
                    {"entity_id": prog, "option": self.party_prev_prog or "Auto"}, blocking=False)
            self.party_prev_prog = None
            self.log("Zuhause", "party", "Partymodus aus", why)
        for r in self.rooms.values():
            self.hass.async_create_task(r.async_evaluate(force=True))
        async_dispatcher_send(self.hass, SIGNAL_HOME_UPDATE)

    async def _evaluate(self) -> None:
        now = dt_util.now()
        e = self.entry

        persons = _opt(e, CONF_PERSONS) or []
        self.persons_home = [
            p for p in persons if (s := self.hass.states.get(p)) and s.state == STATE_HOME
        ]
        # Gäste im Haus zählen als „zuhause“
        before = self.presence.state
        self.presence.update(bool(self.persons_home) or not persons or self.guests, now)
        if self.presence.state != before:
            names = ", ".join(p.split(".", 1)[1].capitalize() for p in self.persons_home) or "niemand"
            self.log("Zuhause", "anwesenheit", f"Anwesenheit: {self.presence.state.replace('_', ' ')}",
                     f"zuhause: {names}" + (" · Gäste da" if self.guests else ""))
        if getattr(self, "_presence_store", None):
            self._save_presence()

        self.outdoor_temp = self.num(_opt(e, CONF_OUTDOOR_TEMP))
        if self.outdoor_temp is None:
            self.outdoor_temp = self.num(_opt(e, CONF_WEATHER), "temperature")
        self.outdoor_humidity = self.num(_opt(e, CONF_OUTDOOR_HUMIDITY))
        if self.outdoor_humidity is None:
            self.outdoor_humidity = self.num(_opt(e, CONF_WEATHER), "humidity")
        self._update_summer(now)

        grid = self.num(_opt(e, CONF_GRID_POWER))
        self.surplus_w = -grid if grid is not None else None
        # Speicher muss voll sein: Start ab battery_start, Stopp unter battery_stop.
        # Wichtig, weil die Klima sonst aus dem Akku statt aus dem Netz zieht
        # und die Netzleistung das nicht zeigt.
        self.battery_soc = self.num(_opt(e, CONF_BATTERY_SOC))
        if _opt(e, CONF_BATTERY_SOC):
            limit = _opt(e, CONF_BATTERY_STOP) if self.pv_active else _opt(e, CONF_BATTERY_START)
            self.battery_ok = self.battery_soc is not None and self.battery_soc >= limit
        else:
            self.battery_ok = True
        pv_allowed = (
            self.battery_ok
            and self.presence.state == logic.HOME
            and (self.outdoor_temp is None or self.outdoor_temp >= _opt(e, CONF_PV_MIN_OUTDOOR))
            and any(r.pv_candidate for r in self.rooms.values())
        )
        was = self.pv_active
        self.pv_active = self.pv.update(self.surplus_w, pv_allowed, now)
        if self.pv_active != was:
            soc = f", Speicher {self.battery_soc:.0f} %" if self.battery_soc is not None else ""
            if self.pv_active:
                self.log("Zuhause", "pv", "PV-Heizen frei", f"Einspeisung {self.surplus_w:.0f} W{soc}")
            else:
                why = "Speicher nicht voll" if not self.battery_ok else "zu wenig Überschuss / Bedingungen weg"
                self.log("Zuhause", "pv", "PV-Heizen beendet", f"{why}{soc}")

        await self._wolf(now)
        async_dispatcher_send(self.hass, SIGNAL_HOME_UPDATE)

    async def _wolf(self, now: datetime) -> None:
        ent = _opt(self.entry, CONF_WOLF_CORRECTION)
        self.wolf_current = self.num(ent)
        demands = [r.demand for r in self.rooms.values() if r.demand is not None]
        self.demand = round(max(demands), 1) if demands else None
        if not ent:
            self.wolf_target, self.wolf_reason = None, "nicht konfiguriert"
            return
        base = int(_opt(self.entry, CONF_WOLF_BASE))
        delta = logic.wolf_delta(demands, int(_opt(self.entry, CONF_WOLF_MAX_DELTA)))
        self.wolf_target = base + delta
        self.wolf_reason = (
            f"max. Bedarf {self.demand} K → {delta:+d}" if demands else "kein Raum braucht Wärme"
        )
        if not self.write_enabled or self.wolf_current is None:
            return
        if self.wolf_current == self.wolf_target:
            return
        if self._wolf_last_write and (now - self._wolf_last_write).total_seconds() < WOLF_MIN_INTERVAL:
            return
        _LOGGER.info("Wolf Sollwertkorrektur %s → %s (%s)", self.wolf_current, self.wolf_target, self.wolf_reason)
        self.log("Zuhause", "wolf", f"Wolf Korrektur {self.wolf_current:g} → {self.wolf_target}", self.wolf_reason)
        await self.hass.services.async_call(
            "number", "set_value", {"entity_id": ent, "value": self.wolf_target}, blocking=False
        )
        self._wolf_last_write = now

    async def async_restore_wolf_base(self) -> None:
        """Beim Abschalten des Schreibens auf den Basiswert zurück."""
        ent = _opt(self.entry, CONF_WOLF_CORRECTION)
        if ent:
            await self.hass.services.async_call(
                "number", "set_value",
                {"entity_id": ent, "value": int(_opt(self.entry, CONF_WOLF_BASE))}, blocking=False,
            )


# ====================================================================== Raum


class RoomController(Base):
    """Regelt einen Raum. Im Schattenmodus wird nur gerechnet."""

    def __init__(self, hass, entry) -> None:
        super().__init__(hass, entry)
        self.name: str = entry.data.get(CONF_NAME, entry.title)
        self.shadow = True
        self.hvac_off = False
        self.manual_target: float | None = None
        self.comfort_override: float | None = None
        self.party_temp: float = 0.0  # 0 = macht beim Partymodus nicht mit
        self.manual_until: datetime | None = None
        self.rate = logic.HeatRate()
        self.offsets: dict[str, logic.TrvOffset] = {}
        self.planned: dict[str, float] = {}
        self.push: float = 0.0
        self.cold_since: datetime | None = None
        self.cold_alarm = False
        self._sent: dict[str, tuple[float, datetime]] = {}
        self._unavail_at: dict[str, datetime] = {}  # letzter Ausfall je TRV
        self.sync: dict[str, dict] = {}
        self._failed_notified: set[str] = set()
        self._timers: dict = {}
        self._window_since: datetime | None = None
        self._empty_since: datetime | None = None
        self._last_status: str | None = None
        self._store = Store(hass, 1, f"{DOMAIN}.room_{entry.entry_id}")
        self._lock = asyncio.Lock()
        # Ergebnisse
        self.current: float | None = None
        self.humidity: float | None = None
        self.target: float = 20.0
        self.status: str = logic.S_IDLE
        self.window_open = False
        self.demand: float | None = None
        self.dew_point: float | None = None
        self.abs_humidity: float | None = None
        self.mold: bool = False
        self.mold_rh_wall: float | None = None
        self.vent: str = logic.VENT_OK
        self.vent_minutes = 0
        self.pv_candidate = False
        self.pv_heating = False
        self.pv_allowed = True
        self.schedule_active: bool | None = None
        self.boost_until: datetime | None = None
        self.boost_minutes: int | None = None  # Auswahl „Boost-Dauer“
        self._started = False
        self._start_time = dt_util.now()
        self._fallback_since: datetime | None = None
        self._fallback_logged = False
        self._window_logged = False
        self.sensor_fallback = False
        self.valve_sensors: dict[str, str | None] = {}
        self.valves: dict[str, dict] = {}
        self.valve_max: float | None = None
        self.battery_sensors: dict[str, str] = {}   # Gerät-Entität → Batteriesensor
        self.batteries: dict[str, float | None] = {}
        self.battery_min: float | None = None
        self._battery_warned: set[str] = set()
        self._climate_id: str | None = None  # wird von der climate-Entität gesetzt  # Schalter „Klima zuschalten erlaubt“

    @property
    def home(self) -> HomeController | None:
        return self.hass.data.get(DOMAIN, {}).get("home")

    async def async_start(self) -> None:
        if data := await self._store.async_load():
            self.rate.rate = data.get("rate", 1.0)
            self.rate.episodes = data.get("episodes", 0)
        e = self.entry
        self._detect_valve_sensors()
        self._detect_batteries()
        watch = [
            *(_opt(e, CONF_TRVS) or []),
            *(_opt(e, CONF_WINDOWS) or []),
            *(_opt(e, CONF_PRESENCE) or []),
        ]
        for k in (CONF_TEMP_SENSOR, CONF_HUMIDITY_SENSOR, CONF_EXTERNAL_HEAT, CONF_SCHEDULE):
            if _opt(e, k):
                watch.append(_opt(e, k))
        watch += [v for v in self.valve_sensors.values() if v]
        watch += list(self.battery_sensors.values())
        self._unsubs.append(async_track_state_change_event(self.hass, watch, self._on_change))
        self._unsubs.append(async_track_time_interval(self.hass, self._tick, timedelta(minutes=1)))
        self._unsubs.append(async_dispatcher_connect(self.hass, SIGNAL_HOME_UPDATE, self._on_home))
        await self.async_evaluate()

    def _settled(self, now: datetime) -> bool:
        """Die ersten 3 Minuten nach dem Start nichts protokollieren (Werte laden noch)."""
        return (now - self._start_time).total_seconds() >= 180

    def _detect_valve_sensors(self) -> None:
        """Ventilstellungs-Sensor (%) am selben Gerät wie das TRV suchen."""
        reg = er.async_get(self.hass)
        for trv in _opt(self.entry, CONF_TRVS) or []:
            found = None
            ent = reg.async_get(trv)
            if ent and ent.device_id:
                for cand in er.async_entries_for_device(reg, ent.device_id):
                    if cand.domain != "sensor" or cand.disabled_by:
                        continue
                    key = f"{cand.entity_id} {cand.original_name or ''}".lower()
                    if any(x in key for x in ("voltage", "limit", "steps", "calibrat", "degree")):
                        continue
                    st = self.hass.states.get(cand.entity_id)
                    unit = st.attributes.get("unit_of_measurement") if st else cand.unit_of_measurement
                    if unit != "%":
                        continue
                    if any(k in key for k in ("position", "valve_opening", "ventil", "pi_heating_demand")):
                        found = cand.entity_id
                        break
            self.valve_sensors[trv] = found

    def _detect_batteries(self) -> None:
        """Batteriesensor (%) je Gerät: Thermostate, Raumfühler, Fenster, Präsenz."""
        reg = er.async_get(self.hass)
        e = self.entry
        sources = [*(_opt(e, CONF_TRVS) or []), _opt(e, CONF_TEMP_SENSOR),
                   *(_opt(e, CONF_WINDOWS) or []), *(_opt(e, CONF_PRESENCE) or [])]
        seen: set[str] = set()
        for src in filter(None, sources):
            ent = reg.async_get(src)
            if not ent or not ent.device_id or ent.device_id in seen:
                continue
            seen.add(ent.device_id)
            cands = [
                c for c in er.async_entries_for_device(reg, ent.device_id)
                if c.domain == "sensor" and not c.disabled_by
                and (c.device_class or c.original_device_class) == "battery"
            ]
            # Original-Sensor vor Battery-Notes-Kopie (_plus) bevorzugen
            cands.sort(key=lambda c: c.entity_id.endswith("_plus"))
            if cands:
                self.battery_sensors[src] = cands[0].entity_id
                continue
            # Manche Köpfe (z. B. Tuya TV02) melden nur „Batterie schwach“ ja/nein
            low = [
                c for c in er.async_entries_for_device(reg, ent.device_id)
                if c.domain == "binary_sensor" and not c.disabled_by
                and (c.device_class or c.original_device_class) == "battery"
            ]
            low.sort(key=lambda c: "_plus" in c.entity_id)
            if low:
                self.battery_sensors[src] = low[0].entity_id

    def _read_batteries(self) -> None:
        self.batteries = {}
        for src, bat in self.battery_sensors.items():
            st = self.hass.states.get(src)
            name = (st.attributes.get("friendly_name") if st else None) or src
            if bat.startswith("binary_sensor."):
                bst = self.hass.states.get(bat)
                # nur Ja/Nein: „schwach“ → 5 %, sonst ohne Prozentwert (null)
                level = 5.0 if bst and bst.state == STATE_ON else None
            else:
                level = self.num(bat)
            self.batteries[name] = level
            if level is None:
                continue
            if level <= BATTERY_LOW and bat not in self._battery_warned:
                self._battery_warned.add(bat)
                self.log(self.name, "batterie", f"Batterie schwach: {name} {level:.0f} %",
                         "bitte bald wechseln", self._climate_id)
                persistent_notification.async_create(
                    self.hass, f"{name}: {level:.0f} % – bitte bald wechseln.",
                    title=f"Heizklima {self.name}: Batterie schwach",
                    notification_id=f"{DOMAIN}_bat_{bat}",
                )
            elif level > BATTERY_LOW + 10 and bat in self._battery_warned:
                self._battery_warned.discard(bat)
                persistent_notification.async_dismiss(self.hass, f"{DOMAIN}_bat_{bat}")
        vals = [v for v in self.batteries.values() if v is not None]
        self.battery_min = min(vals) if vals else None

    def _read_valves(self) -> None:
        self.valves = {}
        positions = []
        for trv in _opt(self.entry, CONF_TRVS) or []:
            st = self.hass.states.get(trv)
            action = st.attributes.get("hvac_action") if st else None
            name = (st.attributes.get("friendly_name") if st else None) or trv
            estimated = False
            if self.valve_sensors.get(trv):
                pos = self.num(self.valve_sensors[trv])
            else:
                # Kein Stellungssensor (Sonoff TRVZB, ältere Tuya): schätzen
                pos = logic.estimate_valve(
                    self.num(trv, "temperature"), self.num(trv, "current_temperature"), action
                )
                estimated = pos is not None
            self.valves[trv] = {"name": name, "position": pos, "aktion": action,
                                "geschaetzt": estimated}
            if pos is not None:
                positions.append(pos)
        self.valve_max = max(positions) if positions else None

    @callback
    def _on_change(self, _event: Event) -> None:
        self.hass.async_create_task(self.async_evaluate())

    @callback
    def _on_home(self) -> None:
        self.hass.async_create_task(self.async_evaluate(from_home=True))

    async def _tick(self, _now) -> None:
        await self.async_evaluate()

    # ------------------------------------------------------------ Bedienung

    async def async_set_manual(self, temp: float) -> None:
        now = dt_util.now()
        e = self.entry
        start = _time(_opt(e, CONF_DAY_START), DEFAULTS[CONF_DAY_START])
        end = _time(_opt(e, CONF_DAY_END), DEFAULTS[CONF_DAY_END])
        nxt = min(logic.minutes_until(now, start), logic.minutes_until(now, end))
        self.manual_target = temp
        self.manual_until = now + timedelta(minutes=nxt)
        if (sid := _opt(e, CONF_SCHEDULE)) and (sst := self.hass.states.get(sid)):
            ev = sst.attributes.get("next_event")
            ev = ev if isinstance(ev, datetime) else dt_util.parse_datetime(str(ev)) if ev else None
            if ev:
                self.manual_until = ev
        await self.async_evaluate(force=True)

    async def async_clear_manual(self) -> None:
        self.manual_target = self.manual_until = None
        await self.async_evaluate(force=True)

    async def async_set_off(self, off: bool) -> None:
        self.hvac_off = off
        await self.async_evaluate(force=True)

    async def async_set_boost(self, on: bool) -> None:
        minutes = self.boost_minutes or _opt(self.entry, CONF_BOOST_MINUTES)
        if on:
            self.log(self.name, "boost", f"Boost gestartet ({minutes} min)", "Ventile voll auf", self._climate_id)
        elif self.boost_until:
            self.log(self.name, "boost", "Boost beendet", "von Hand ausgeschaltet", self._climate_id)
        self.boost_until = dt_util.now() + timedelta(minutes=minutes) if on else None
        await self.async_evaluate(force=True)

    async def async_set_boost_minutes(self, minutes: int) -> None:
        self.boost_minutes = minutes
        if self.boost_until:  # laufenden Boost neu ab jetzt
            self.boost_until = dt_util.now() + timedelta(minutes=minutes)
            await self.async_evaluate(force=True)
        else:
            async_dispatcher_send(self.hass, SIGNAL_ROOM_UPDATE.format(self.entry.entry_id))

    async def async_set_pv_allowed(self, allowed: bool) -> None:
        self.pv_allowed = allowed
        if not allowed and self.pv_heating and not self.shadow:
            await self._pv_heater(False)
        await self.async_evaluate(force=True)

    async def async_set_shadow(self, shadow: bool) -> None:
        self.shadow = shadow
        self._sent.clear()
        self.sync.clear()
        if shadow and self.pv_heating:
            await self._pv_heater(False)
        if not shadow:
            self.pv_heating = False  # Schatten-Anzeige verwerfen
        await self.async_evaluate(force=True)

    # ------------------------------------------------------------ Kern

    async def async_evaluate(self, force: bool = False, from_home: bool = False) -> None:
        async with self._lock:
            await self._evaluate(force)

    @property
    def comfort_value(self) -> float:
        """Komforttemperatur: Eingabefeld (falls gesetzt), sonst Einstellung."""
        return self.comfort_override if self.comfort_override is not None else _opt(self.entry, CONF_COMFORT)

    async def async_set_comfort(self, value: float) -> None:
        old = self.comfort_value
        self.comfort_override = value
        if old != value:
            self.log(self.name, "ziel", f"Komfort {old:g} → {value:g} °C", "im Eingabefeld geändert", self._climate_id)
        await self.async_evaluate(force=True)

    @property
    def night_temp_value(self) -> float:
        return _opt(self.entry, CONF_NIGHT)

    def week_plan(self) -> dict | None:
        """Wochenplan aus dem Zeitplan-Helfer für die Wochenansicht.

        {"mo": [["06:00", "22:00", 21.0], ...], ...}; Temperatur aus den Block-Daten,
        sonst Komfort. None, wenn kein Zeitplan oder nicht lesbar.
        """
        sid = _opt(self.entry, CONF_SCHEDULE)
        if not sid:
            return None
        try:
            from homeassistant.helpers.entity_component import DATA_INSTANCES
            comp = self.hass.data[DATA_INSTANCES]["schedule"]
            ent = comp.get_entity(sid)
            cfg = getattr(ent, "_config", None) or {}
        except Exception:  # noqa: BLE001
            return None
        comfort = self.comfort_value
        days = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
        short = ("mo", "di", "mi", "do", "fr", "sa", "so")
        out = {}
        for d, k in zip(days, short):
            blocks = []
            for b in cfg.get(d) or []:
                f, t = b.get("from"), b.get("to")
                temp = (b.get("data") or {}).get("temperature", comfort)
                fs = f.strftime("%H:%M") if hasattr(f, "strftime") else str(f)[:5]
                ts = t.strftime("%H:%M") if hasattr(t, "strftime") else str(t)[:5]
                if ts == "00:00":
                    ts = "24:00"
                blocks.append([fs, ts, float(temp)])
            out[k] = blocks
        return out

    def _sensor_last_seen(self, entity_id: str) -> datetime:
        """Letztes Lebenszeichen des Fühlers.

        Manche Fühler melden die Temperatur nur bei Änderung (z. B. erst ab 1 K).
        Bleibt es konstant, meldet sich das Gerät trotzdem über andere Werte
        (Linkqualität, Batterie, Feuchte) – das zählt auch als „lebt“.
        """
        st = self.hass.states.get(entity_id)
        seen = st.last_reported if st else dt_util.utc_from_timestamp(0)
        reg = er.async_get(self.hass)
        ent = reg.async_get(entity_id)
        if ent and ent.device_id:
            for cand in er.async_entries_for_device(reg, ent.device_id):
                cs = self.hass.states.get(cand.entity_id)
                if cs and cs.state not in BAD and cs.last_reported > seen:
                    seen = cs.last_reported
        return seen

    async def _evaluate(self, force: bool) -> None:
        now = dt_util.now()
        e = self.entry
        home = self.home

        trvs = _opt(e, CONF_TRVS) or []
        # Raumfühler – ausgefallen, wenn unavailable oder zu lange stumm
        room_temp = self.num(_opt(e, CONF_TEMP_SENSOR))
        if room_temp is not None and (stale := _opt(e, CONF_SENSOR_STALE)):
            if (now - self._sensor_last_seen(_opt(e, CONF_TEMP_SENSOR))).total_seconds() > stale * 60:
                room_temp = None
        fallback = room_temp is None and bool(trvs)
        if fallback:
            # Notbetrieb: Mittelwert der Thermostat-Fühler, TRVs regeln selbst
            vals = [v for t in trvs if (v := self.num(t, "current_temperature")) is not None]
            self.current = round(sum(vals) / len(vals), 1) if vals else None
        else:
            self.current = room_temp
        # Ausfall erst nach 5 min protokollieren (Neustart/Funkaussetzer ignorieren)
        if fallback:
            self._fallback_since = self._fallback_since or now
            if (not self._fallback_logged and self._settled(now)
                    and (now - self._fallback_since).total_seconds() >= 300):
                self._fallback_logged = True
                self.log(self.name, "sensor", "Raumfühler ausgefallen",
                         "Notbetrieb: geregelt über die Thermostat-Fühler", self._climate_id)
        else:
            if self._fallback_logged:
                self.log(self.name, "sensor", "Raumfühler wieder da",
                         "zurück zur Regelung über den Raumfühler", self._climate_id)
            self._fallback_since, self._fallback_logged = None, False
        self.sensor_fallback = fallback
        self.humidity = self.num(_opt(e, CONF_HUMIDITY_SENSOR))

        # Fenster mit Verzögerung
        raw_open = any(self.is_on(w) for w in (_opt(e, CONF_WINDOWS) or []))
        if raw_open:
            self._window_since = self._window_since or now
            self.window_open = (now - self._window_since).total_seconds() >= _opt(e, CONF_WINDOW_DELAY)
        else:
            self._window_since, self.window_open = None, False
        if self.window_open != self._window_logged and self._settled(now):
            if self.window_open:
                self.log(self.name, "fenster", "Fenster auf", "Heizung pausiert", self._climate_id)
            else:
                self.log(self.name, "fenster", "Fenster zu", "Heizung läuft weiter", self._climate_id)
        self._window_logged = self.window_open

        # Raum leer (optional)
        empty_min = _opt(e, CONF_ROOM_EMPTY_MIN) or 0
        room_empty = False
        pres = _opt(e, CONF_PRESENCE) or []
        if empty_min and pres:
            if any(self.is_on(p) for p in pres):
                self._empty_since = None
            else:
                self._empty_since = self._empty_since or now
                room_empty = (now - self._empty_since) >= timedelta(minutes=empty_min)

        # Boost endet nach Zeit oder wenn Ziel erreicht
        if self.boost_until and (
            now >= self.boost_until
            or (self.current is not None
                and self.current >= self.comfort_value + _opt(e, CONF_BOOST_DELTA))
        ):
            why = "Zeit abgelaufen" if now >= self.boost_until else "Zieltemperatur erreicht"
            self.boost_until = None
            self.log(self.name, "boost", "Boost beendet", why, self._climate_id)

        if self.manual_until and now >= self.manual_until:
            self.manual_target = self.manual_until = None

        sched_on = sched_next = sched_temp = None
        if (sid := _opt(e, CONF_SCHEDULE)) and (sst := self.hass.states.get(sid)) and sst.state in ("on", "off"):
            sched_on = sst.state == "on"
            nxt = sst.attributes.get("next_event")
            if not sched_on and nxt is not None:
                sched_next = nxt if isinstance(nxt, datetime) else dt_util.parse_datetime(str(nxt))
            if sched_on:
                sched_temp = self.num(sid, "temperature")
        self.schedule_active = sched_on

        inp = logic.RoomInput(
            now=now,
            current=self.current,
            comfort=self.comfort_value,
            summer=bool(home and home.summer),
            party_temp=(self.party_temp if home and home.party_on and self.party_temp > 0 else None),
            night=_opt(e, CONF_NIGHT),
            eco=_opt(e, CONF_ECO),
            away_long=_opt(e, CONF_AWAY_LONG),
            day_start=_time(_opt(e, CONF_DAY_START), DEFAULTS[CONF_DAY_START]),
            day_end=_time(_opt(e, CONF_DAY_END), DEFAULTS[CONF_DAY_END]),
            presence=home.presence.state if home else logic.HOME,
            window_open=self.window_open,
            external_heat=self.is_on(_opt(e, CONF_EXTERNAL_HEAT)),
            hvac_off=self.hvac_off,
            manual_target=self.manual_target,
            room_empty=room_empty,
            preheat=_opt(e, CONF_PREHEAT),
            preheating=self.status == logic.S_PREHEAT,
            heat_rate=self.rate.rate,
            schedule_on=sched_on,
            schedule_next_on=sched_next,
            schedule_temp=sched_temp,
            boost=self.boost_until is not None,
            guest_temp=(
                _opt(e, CONF_GUEST_TEMP)
                if home and home.guests and (_opt(e, CONF_GUEST_TEMP) or 0) > 0 else None
            ),
            boost_delta=_opt(e, CONF_BOOST_DELTA),
        )
        prev = (self.target, self.status)
        self.target, self.status = logic.decide(inp)
        if (self.target, self.status) != prev and self._settled(now):
            grund = logic.reason(self.status, inp.presence)
            if self.status == logic.S_HEAT and sched_temp is not None:
                grund = f"Zeitplan – {sched_temp:.1f} °C"
            self.log(self.name, "ziel", f"Ziel {self.target:.1f} °C".replace(".", ","), grund, self._climate_id)
        self._started = True

        heat_ok = self.status in (logic.S_GUESTS, logic.S_BOOST, logic.S_HEAT, logic.S_IDLE, logic.S_PREHEAT, logic.S_MANUAL,
                                  logic.S_NIGHT, logic.S_EMPTY, logic.S_AWAY)
        self.demand = round(self.target - self.current, 1) if heat_ok and self.current is not None else None

        # Kaltalarm: Raum liegt zu lange deutlich unter dem Ziel
        # Vorheizen zählt nicht: die Uhr startet erst, wenn das Ziel wirklich gilt
        too_cold = ((heat_ok or self.status == logic.S_PARTY) and self.status != logic.S_PREHEAT
                    and self.current is not None
                    and self.target > 5 and self.current < self.target - 0.5)
        if not too_cold:
            if self.cold_alarm:
                self.log(self.name, "kaltalarm", "Kaltalarm beendet",
                         f"{self.current:.1f} °C".replace(".", ",") if self.current is not None else "", self._climate_id)
            self.cold_since, self.cold_alarm = None, False
        else:
            if self.cold_since is None:
                self.cold_since = now
            limit_h = home.cold_alarm_h if home else 3.0
            if not self.cold_alarm and (now - self.cold_since).total_seconds() >= limit_h * 3600:
                self.cold_alarm = True
                self.log(self.name, "kaltalarm",
                         f"Zu kalt: {self.current:.1f} statt {self.target:.1f} °C".replace(".", ","),
                         f"seit {limit_h:g} h nicht auf Temperatur", self._climate_id)

        # Lernen
        heating = self.current is not None and self.target - self.current > 0.3 and heat_ok
        learned = self.rate.track(heating, self.current, now)
        if learned:
            await self._store.async_save(self.rate.as_dict())
            rise, mins = learned
            t_out = f" bei {home.outdoor_temp:.1f} °C draußen" if home and home.outdoor_temp is not None else ""
            self.log(self.name, "lernen", f"Aufgeheizt: +{rise} °C in {mins} min",
                     f"{self.rate.rate} °C pro Stunde{t_out} – gelernt aus {self.rate.episodes} Aufheizvorgängen",
                     self._climate_id)

        # Feuchte / Schimmel / Lüften
        t_out = home.outdoor_temp if home else None
        rh_out = home.outdoor_humidity if home else None
        if self.current is not None and self.humidity is not None:
            self.dew_point = logic.dew_point(self.current, self.humidity)
            self.abs_humidity = logic.abs_humidity(self.current, self.humidity)
            self.mold, self.mold_rh_wall = logic.mold_risk(self.current, self.humidity, t_out)
            self.vent, self.vent_minutes = logic.ventilation(
                self.current, self.humidity, t_out, rh_out, _opt(e, CONF_HUMIDITY_LIMIT)
            )
        else:
            self.dew_point = self.abs_humidity = self.mold_rh_wall = None
            self.mold, self.vent, self.vent_minutes = False, logic.VENT_OK, 0

        self._read_valves()
        self._read_batteries()

        # Thermostate
        self.planned = {}
        self.push = 0.0 if self.sensor_fallback else logic.room_push(self.target, self.current)
        for trv in trvs:
            off = self.offsets.setdefault(trv, logic.TrvOffset())
            if not self.sensor_fallback:
                off.update(self.num(trv, "current_temperature"), self.current)
            if self.status == logic.S_BOOST:
                self.planned[trv] = 30.0  # Ventil voll auf
            elif self.sensor_fallback:
                # Kein Raumfühler: Ziel direkt ans TRV, es regelt mit eigenem Fühler
                self.planned[trv] = logic.trv_setpoint(self.target, 0.0)
            else:
                self.planned[trv] = logic.trv_setpoint(self.target, off.value, push=self.push)

        status_changed = self.status != self._last_status
        self._last_status = self.status
        if not self.shadow:
            for trv, sp in self.planned.items():
                await self._send_trv(trv, sp, now, force or status_changed)

        # PV-Heizen
        self.pv_candidate = self.pv_allowed and bool(_opt(e, CONF_PV_HEATER)) and self.status in (
            logic.S_HEAT, logic.S_PREHEAT, logic.S_MANUAL, logic.S_BOOST
        )
        want_pv = bool(home and home.pv_active and self.pv_candidate)
        if not self.shadow and home and home.write_enabled and want_pv != self.pv_heating:
            await self._pv_heater(want_pv)
        elif self.shadow:
            self.pv_heating = want_pv  # nur Anzeige

        async_dispatcher_send(self.hass, SIGNAL_ROOM_UPDATE.format(e.entry_id))

    def _trv_matches(self, st, sp: float) -> bool:
        cur = st.attributes.get("temperature")
        on_mode = _trv_on_mode(st)
        mode_ok = (on_mode is None or st.state == on_mode) and not _tuya_forced_open(st)
        return cur is not None and abs(float(cur) - sp) < 0.25 and mode_ok

    def _is_hand_change(self, trv: str, cur: float, info: dict, now: datetime) -> bool:
        """Nur echte Handbedienung, keine Echos, Nachläufer oder Neuverbindungen."""
        st = self.hass.states.get(trv)
        # Tuya-Köpfe im Modus „auto“ verstellen den Sollwert selbst (internes Programm,
        # Preset-Temperaturen) – nicht von Hand unterscheidbar → nie als Handbedienung werten
        if st and _trv_on_mode(st) == "auto":
            return False
        # Kopf zeigt noch den zuletzt bestätigten Wert → nur neuer Sollwert fällig
        if abs(cur - float(info["expected"])) < 0.25:
            return False
        # Echo eines eigenen Befehls (alter oder gerade gesendeter Wert)
        last = self._sent.get(trv)
        if last and (abs(cur - last[0]) < 0.25
                     or (now - last[1]).total_seconds() < HAND_GRACE_AFTER_SEND):
            return False
        # Kopf war gerade weg (Z2M-Neustart, Funkaussetzer) → alte/interne Werte
        gone = self._unavail_at.get(trv)
        if gone and (now - gone).total_seconds() < HAND_GRACE_AFTER_RECONNECT:
            return False
        # Zustand (nicht nur Attribut) gerade gewechselt, z. B. unavailable → heat
        # zwischen zwei Regelzyklen; Drehen am Kopf ändert nur das Attribut.
        if st and (now - st.last_changed).total_seconds() < HAND_GRACE_AFTER_RECONNECT:
            return False
        return True

    async def _send_trv(self, trv: str, sp: float, now: datetime, force: bool) -> None:
        st = self.hass.states.get(trv)
        if st is None or st.state in BAD:
            self.sync[trv] = {"state": SYNC_UNAVAILABLE, "expected": sp, "attempts": 0}
            self._unavail_at[trv] = now
            return
        info = self.sync.get(trv)
        if self._trv_matches(st, sp):
            if not info or info["state"] != SYNC_PENDING:
                self.sync[trv] = {"state": SYNC_OK, "expected": sp, "attempts": 0}
            return
        # Abweichung: jemand hat am TRV gedreht oder Befehl kam nicht an
        if info and info["state"] == SYNC_PENDING and info["expected"] == sp:
            return  # Prüfung läuft bereits
        cur = st.attributes.get("temperature")
        if (info and info["state"] == SYNC_OK and cur is not None and float(cur) > 5
                and self.status not in (logic.S_WINDOW, logic.S_OFF, logic.S_BOOST)
                and self._is_hand_change(trv, float(cur), info, now)):
            # Bestätigter Wert wurde danach am Gerät geändert → als Wunsch übernehmen
            wish = round((float(cur) - self.offsets[trv].value - self.push) * 2) / 2
            self.log(self.name, "hand", f"Am Thermostat gedreht: {float(cur):.1f} °C",
                     f"wird neue Wunschtemperatur {wish:.1f} °C", self._climate_id)
            self.sync[trv] = {"state": SYNC_OK, "expected": float(cur), "attempts": 0}
            self.hass.async_create_task(self.async_set_manual(wish))
            return
        last = self._sent.get(trv)
        if not force and last and last[0] == sp and (now - last[1]).total_seconds() < TRV_MIN_RESEND:
            if info and info["state"] == SYNC_OK:
                info["state"] = SYNC_DRIFT
            return
        await self._write_trv(trv, sp, attempt=1)

    async def _write_trv(self, trv: str, sp: float, attempt: int) -> None:
        st = self.hass.states.get(trv)
        if st is None or st.state in BAD:
            self.sync[trv] = {"state": SYNC_UNAVAILABLE, "expected": sp, "attempts": attempt - 1}
            return
        data: dict[str, Any] = {"entity_id": trv, "temperature": sp}
        on_mode = _trv_on_mode(st)
        if on_mode and st.state != on_mode:
            data["hvac_mode"] = on_mode
        if _tuya_forced_open(st):
            # Preset „on“ = Ventil fest 100 % → zurück auf Sollwert-Regelung
            await self.hass.services.async_call(
                "climate", "set_preset_mode", {"entity_id": trv, "preset_mode": "comfort"}, blocking=False
            )
        _LOGGER.info("%s: %s → %.1f °C (%s, Versuch %d)", self.name, trv, sp, self.status, attempt)
        self.sync[trv] = {"state": SYNC_PENDING, "expected": sp, "attempts": attempt}
        self._sent[trv] = (sp, dt_util.now())
        await self.hass.services.async_call("climate", "set_temperature", data, blocking=False)
        delay = SYNC_VERIFY_DELAY * attempt  # 20 s, 40 s, 60 s …
        if old := self._timers.pop(trv, None):
            old()
        @callback
        def _later(_now) -> None:
            self.hass.async_create_task(self._verify(trv, sp, attempt))

        self._timers[trv] = async_call_later(self.hass, delay, _later)

    async def async_stop(self) -> None:
        for t in self._timers.values():
            t()
        self._timers.clear()
        await super().async_stop()

    async def _verify(self, trv: str, sp: float, attempt: int) -> None:
        self._timers.pop(trv, None)
        if self.shadow:
            return
        info = self.sync.get(trv)
        if not info or info["expected"] != sp:
            return  # inzwischen neuer Sollwert
        st = self.hass.states.get(trv)
        if st is not None and st.state not in BAD and self._trv_matches(st, sp):
            info["state"] = SYNC_OK
            if trv in self._failed_notified:
                self._failed_notified.discard(trv)
                persistent_notification.async_dismiss(self.hass, f"{DOMAIN}_{trv}")
        elif attempt < SYNC_MAX_RETRIES:
            await self._write_trv(trv, sp, attempt + 1)
            return
        else:
            info["state"] = SYNC_FAILED
            _LOGGER.warning("%s: %s übernimmt %.1f °C nicht (%d Versuche)", self.name, trv, sp, attempt)
            if trv not in self._failed_notified:
                self._failed_notified.add(trv)
                self.log(self.name, "sync", f"Thermostat reagiert nicht: {trv}",
                         f"{sp} °C nach {attempt} Versuchen nicht übernommen", self._climate_id)
                persistent_notification.async_create(
                    self.hass,
                    f"{trv} hat {sp} °C nach {attempt} Versuchen nicht übernommen. "
                    "Batterie/Funkverbindung prüfen. Neuer Versuch in 10 Minuten.",
                    title=f"Heizklima {self.name}: Thermostat reagiert nicht",
                    notification_id=f"{DOMAIN}_{trv}",
                )
        async_dispatcher_send(self.hass, SIGNAL_ROOM_UPDATE.format(self.entry.entry_id))

    @property
    def sync_state(self) -> str:
        if self.shadow:
            return SYNC_SHADOW
        states = [i["state"] for i in self.sync.values()]
        for s in (SYNC_FAILED, SYNC_UNAVAILABLE, SYNC_PENDING, SYNC_DRIFT):
            if s in states:
                return s
        return SYNC_OK

    async def _pv_heater(self, on: bool) -> None:
        ent = _opt(self.entry, CONF_PV_HEATER)
        if not ent:
            return
        if on:
            await self.hass.services.async_call(
                "climate", "set_temperature",
                {"entity_id": ent, "temperature": self.target, "hvac_mode": "heat"}, blocking=False,
            )
        else:
            await self.hass.services.async_call(
                "climate", "set_hvac_mode", {"entity_id": ent, "hvac_mode": "off"}, blocking=False
            )
        self.pv_heating = on
        _LOGGER.info("%s: PV-Heizen %s", self.name, "an" if on else "aus")
        self.log(self.name, "pv", f"Klima {'an' if on else 'aus'}",
                 "PV-Überschuss bei vollem Speicher" if on else "PV-Heizen beendet", self._climate_id)
