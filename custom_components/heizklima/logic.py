"""Reine Regellogik ohne Home-Assistant-Abhängigkeiten (testbar)."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

# ---------------------------------------------------------------- Feuchte


def abs_humidity(temp: float, rh: float) -> float:
    """Absolute Feuchte in g/m³ (Magnus)."""
    sdd = 6.112 * math.exp((17.62 * temp) / (243.12 + temp))
    return round(216.7 * (rh / 100.0 * sdd) / (273.15 + temp), 1)


def dew_point(temp: float, rh: float) -> float:
    """Taupunkt in °C (Magnus)."""
    rh = max(rh, 1.0)
    g = math.log(rh / 100.0) + (17.62 * temp) / (243.12 + temp)
    return round(243.12 * g / (17.62 - g), 1)


def rh_at(temp: float, ah: float) -> float:
    """Relative Feuchte bei Temperatur temp für absolute Feuchte ah."""
    sdd = 6.112 * math.exp((17.62 * temp) / (243.12 + temp))
    return 100.0 * ah * (273.15 + temp) / (216.7 * sdd)


def mold_risk(t_in: float, rh_in: float, t_out: float | None, frsi: float = 0.8) -> tuple[bool, float]:
    """Schimmelrisiko an der kältesten Wandstelle.

    Wandoberfläche ≈ t_out + fRsi * (t_in - t_out); fRsi 0.8 = Ecke/Laibung eines Hauses Bj. 2000. Ab 80 % rF an der Wand
    gilt Schimmelrisiko (DIN 4108-2). Rückgabe: (Risiko, rF an der Wand).
    """
    if t_out is None:
        t_out = 0.0
    t_wall = t_out + frsi * (t_in - t_out)
    rh_wall = min(100.0, rh_at(t_wall, abs_humidity(t_in, rh_in)))
    return rh_wall >= 80.0, round(rh_wall, 0)


VENT_OK = "ok"
VENT_AIR = "lueften"
VENT_NO_USE = "lueften_zwecklos"


def ventilation(t_in, rh_in, t_out, rh_out, limit) -> tuple[str, int]:
    """Lüftungsempfehlung + empfohlene Minuten."""
    if t_in is None or rh_in is None:
        return VENT_OK, 0
    too_humid = rh_in >= limit
    risk, _ = mold_risk(t_in, rh_in, t_out)
    if not (too_humid or risk):
        return VENT_OK, 0
    if t_out is None or rh_out is None:
        return VENT_AIR, 10
    if abs_humidity(t_out, rh_out) >= abs_humidity(t_in, rh_in) - 0.5:
        return VENT_NO_USE, 0
    minutes = 5 if t_out < 0 else 10 if t_out < 10 else 15
    return VENT_AIR, minutes


# ---------------------------------------------------------------- Anwesenheit

HOME = "zuhause"
AWAY = "weg"
AWAY_LONG = "lange_weg"


@dataclass
class PresenceDebouncer:
    """Entprellt Personen-Anwesenheit: 'weg' erst nach delay Minuten."""

    delay: timedelta
    long_after: timedelta
    state: str = HOME
    _left_at: datetime | None = None

    def update(self, anyone_home: bool, now: datetime) -> str:
        if anyone_home:
            self._left_at = None
            self.state = HOME
            return self.state
        if self._left_at is None:
            self._left_at = now
        gone = now - self._left_at
        if gone >= self.long_after:
            self.state = AWAY_LONG
        elif gone >= self.delay:
            self.state = AWAY
        # Innerhalb der Entprellzeit: alten Zustand halten
        return self.state


# ---------------------------------------------------------------- Lernen


@dataclass
class HeatRate:
    """Gelernte Aufheizrate in K/h (gleitender Mittelwert über Episoden)."""

    rate: float = 1.0
    episodes: int = 0
    _start: tuple[datetime, float] | None = None

    def track(self, heating: bool, temp: float | None, now: datetime) -> tuple[float, int] | None:
        """Gibt (Anstieg K, Minuten) zurück, wenn eine Episode gelernt wurde."""
        if temp is None:
            return None
        if heating and self._start is None:
            self._start = (now, temp)
            return None
        if not heating and self._start is not None:
            t0, temp0 = self._start
            self._start = None
            hours = (now - t0).total_seconds() / 3600
            rise = temp - temp0
            if hours >= 0.5 and rise >= 0.3:
                sample = max(0.2, min(5.0, rise / hours))
                alpha = 0.3 if self.episodes < 5 else 0.15
                self.rate = round(self.rate + alpha * (sample - self.rate), 2)
                self.episodes += 1
                return round(rise, 1), round(hours * 60)
        return None

    def as_dict(self) -> dict:
        return {"rate": self.rate, "episodes": self.episodes}


# ---------------------------------------------------------------- Zielwert

S_HEAT = "heizen"
S_IDLE = "warm"
S_WINDOW = "fenster_offen"
S_STOVE = "ofen"
S_AWAY = "abwesend"
S_NIGHT = "nacht"
S_PREHEAT = "vorheizen"
S_MANUAL = "manuell"
S_OFF = "aus"
S_EMPTY = "raum_leer"
S_NO_SENSOR = "sensor_fehlt"
S_BOOST = "boost"
S_GUESTS = "gaeste"
S_SUMMER = "sommer"
S_PARTY = "party"


@dataclass
class RoomInput:
    now: datetime
    current: float | None
    comfort: float
    night: float
    eco: float
    away_long: float
    day_start: time
    day_end: time
    presence: str = HOME
    window_open: bool = False
    external_heat: bool = False
    hvac_off: bool = False
    manual_target: float | None = None
    room_empty: bool = False
    preheat: bool = True
    heat_rate: float = 1.0
    max_preheat_min: int = 120
    # Optionaler HA-Zeitplan (schedule-Helfer): an = Komfort, aus = Nacht
    schedule_on: bool | None = None
    schedule_next_on: datetime | None = None
    schedule_temp: float | None = None
    boost: bool = False
    guest_temp: float | None = None  # gesetzt = Gäste da und Gästeraum
    boost_delta: float = 2.0
    summer: bool = False  # Heizgrenze überschritten → nicht heizen
    party_temp: float | None = None  # Partymodus aktiv und Raum macht mit
    preheating: bool = False  # Vorheizen lief schon im letzten Zyklus → bis Planbeginn halten


def _in_day(t: time, start: time, end: time) -> bool:
    if start <= end:
        return start <= t < end
    return t >= start or t < end


def minutes_until(now: datetime, target: time) -> float:
    nxt = now.replace(hour=target.hour, minute=target.minute, second=0, microsecond=0)
    if nxt <= now:
        nxt += timedelta(days=1)
    return (nxt - now).total_seconds() / 60


def decide(r: RoomInput) -> tuple[float, str]:
    """Zieltemperatur und Status. Reihenfolge = Priorität."""
    if r.hvac_off:
        return 5.0, S_OFF
    if r.window_open:
        return 5.0, S_WINDOW
    if r.boost:
        # Boost schlägt Ofen/Abwesenheit/Nacht, aber nicht Fenster/Aus
        return r.comfort + r.boost_delta, S_BOOST
    if r.summer and r.manual_target is None:
        # Sommerbetrieb: Ventile zu; Boost und Handverstellung gehen weiter
        return 5.0, S_SUMMER
    if r.external_heat:
        return r.eco, S_STOVE
    if r.guest_temp is not None and r.manual_target is None:
        # Gäste: rund um die Uhr warm, nachts 1 K weniger, Anwesenheit egal
        day = r.schedule_on if r.schedule_on is not None else _in_day(r.now.time(), r.day_start, r.day_end)
        return (r.guest_temp if day else r.guest_temp - 1.0), S_GUESTS
    if r.manual_target is not None:
        return r.manual_target, S_MANUAL
    if r.party_temp is not None:
        # Partymodus: Temperatur halten, keine Nacht/Abwesenheit
        return r.party_temp, S_PARTY
    if r.presence == AWAY_LONG:
        return r.away_long, S_AWAY
    if r.presence == AWAY:
        return r.eco, S_AWAY

    if r.schedule_on is not None:
        day = r.schedule_on
        comfort = r.schedule_temp if r.schedule_temp is not None else r.comfort
        until_day = (
            (r.schedule_next_on - r.now).total_seconds() / 60 if r.schedule_next_on else None
        )
    else:
        day = _in_day(r.now.time(), r.day_start, r.day_end)
        comfort = r.comfort
        until_day = minutes_until(r.now, r.day_start)

    if day:
        if r.room_empty:
            return max(r.eco, comfort - 1.0), S_EMPTY
        return comfort, _heat_or_idle(r, comfort)

    # Nacht – rechtzeitig vorheizen?
    if r.preheat and until_day is not None and r.current is not None:
        # Einmal begonnen, läuft das Vorheizen bis zum Planbeginn weiter (kein Hin und Her,
        # wenn der Raum zwischendurch etwas wärmer gemessen wird)
        if r.preheating and 0 <= until_day <= r.max_preheat_min:
            return comfort, S_PREHEAT
        if comfort > r.current:
            need_min = (comfort - r.current) / max(r.heat_rate, 0.2) * 60
            need_min = min(need_min, r.max_preheat_min)
            if 0 <= until_day <= need_min:
                return comfort, S_PREHEAT
    return r.night, S_NIGHT


def _heat_or_idle(r: RoomInput, target: float) -> str:
    if r.current is None:
        return S_NO_SENSOR
    return S_HEAT if r.current < target - 0.2 else S_IDLE


# ---------------------------------------------------------------- Thermostat


@dataclass
class TrvOffset:
    """Geglätteter Versatz TRV-Fühler minus Raumfühler."""

    value: float = 0.0
    initialized: bool = False

    def update(self, trv_temp: float | None, room_temp: float | None, alpha: float = 0.1) -> float:
        if trv_temp is None or room_temp is None:
            return self.value
        diff = max(-6.0, min(6.0, trv_temp - room_temp))
        if not self.initialized:
            self.value, self.initialized = diff, True
        else:
            self.value += alpha * (diff - self.value)
        return self.value


def room_push(target: float, room: float | None) -> float:
    """Nachschub auf den TRV-Sollwert aus der Raumabweichung.

    TRVs drosseln kurz vor ihrem Sollwert; ohne Nachschub bleibt der Raum
    knapp unter dem Ziel hängen. Unter dem Ziel: bis +3 K, darüber: bis −2 K.
    """
    if room is None or target <= 5.0:
        return 0.0
    err = target - room
    if err > 0.2:
        return min(3.0, 1.5 * err)
    if err < -0.3:
        return max(-2.0, err)
    return 0.0


def trv_setpoint(target: float, offset: float, lo: float = 5.0, hi: float = 30.0,
                 step: float = 0.5, push: float = 0.0) -> float:
    """Sollwert für das TRV, damit der Raumfühler das Ziel erreicht."""
    if target <= 5.0:
        return lo
    raw = target + offset + push
    return max(lo, min(hi, round(raw / step) * step))


# ---------------------------------------------------------------- Wolf


def wolf_delta(demands: list[float], max_delta: int) -> int:
    """Sollwertkorrektur-Delta aus dem Wärmebedarf der Räume.

    demands = Ziel minus Ist je Raum (nur Räume, die heizen dürfen).
    """
    if not demands:
        return -max_delta
    worst = max(demands)
    if worst >= 1.5:
        d = 2
    elif worst >= 0.7:
        d = 1
    elif worst >= 0.0:
        d = 0
    elif worst >= -1.0:
        d = -1
    else:
        d = -2
    return max(-max_delta, min(max_delta, d))


# ---------------------------------------------------------------- PV


@dataclass
class PvSwitch:
    """Hysterese mit Haltezeit für PV-Überschuss-Heizen.

    Start: Einspeisung >= start_w. Läuft die Klimaanlage, frisst sie den
    Überschuss selbst – deshalb Stopp erst bei Netzbezug > stop_w.
    """

    start_w: float
    stop_w: float
    hold: timedelta
    active: bool = False
    _since: datetime | None = None

    def update(self, surplus_w: float | None, allowed: bool, now: datetime) -> bool:
        if surplus_w is None or not allowed:
            self.active, self._since = False, None
            return self.active
        if self.active:
            want = surplus_w >= -self.stop_w
        else:
            want = surplus_w >= self.start_w
        if want == self.active:
            self._since = None
            return self.active
        if self._since is None:
            self._since = now
        if now - self._since >= self.hold:
            self.active, self._since = want, None
        return self.active


REASONS = {
    S_HEAT: "Zeitplan – Komfort",
    S_IDLE: "Zeitplan – Komfort erreicht",
    S_NIGHT: "Nachtabsenkung",
    S_PREHEAT: "Vorheizen, damit es zum Zeitplan warm ist",
    S_AWAY: "niemand zuhause",
    S_WINDOW: "Fenster offen – Heizung pausiert",
    S_STOVE: "Ofen an – Heizung pausiert",
    S_MANUAL: "von Hand verstellt – gilt bis zum nächsten Zeitplanwechsel",
    S_OFF: "Raum ausgeschaltet",
    S_EMPTY: "Raum länger leer – 1 K weniger",
    S_NO_SENSOR: "Temperatursensor liefert nichts",
    S_BOOST: "Boost – Ventile voll auf",
    S_GUESTS: "Gäste da – Gästetemperatur",
    S_SUMMER: "Sommerbetrieb – draußen warm genug",
    S_PARTY: "Partymodus – Temperatur halten",
}


def reason(status: str, presence: str = HOME) -> str:
    if status == S_AWAY and presence == AWAY_LONG:
        return "länger niemand zuhause"
    return REASONS.get(status, status)


def estimate_valve(setpoint: float | None, trv_temp: float | None, action: str | None,
                   band: float = 2.0) -> float | None:
    """Ventilöffnung schätzen, wenn das TRV keine Stellung meldet (z. B. Sonoff TRVZB).

    P-Regler-Näherung: offen proportional zur Abweichung Soll − TRV-Fühler,
    voll offen ab `band` K. Meldet das TRV „idle/off“, ist es zu.
    """
    if action in ("idle", "off"):
        return 0.0
    if setpoint is None or trv_temp is None:
        return None
    diff = setpoint - trv_temp
    if diff <= 0:
        return 0.0 if action != "heating" else 10.0
    pct = min(100.0, diff / band * 100.0)
    if action == "heating":
        pct = max(pct, 10.0)
    return round(pct / 5) * 5


# ---------------------------------------------------------------- Heizgrenze


@dataclass
class SummerSwitch:
    """Sommerbetrieb nach 24-h-Mittel der Außentemperatur, mit Hysterese."""

    off_above: float = 16.0   # Heizung aus, wenn Mittel darüber
    on_below: float = 14.0    # wieder an, wenn Mittel darunter
    active: bool = False

    def update(self, mean: float | None) -> bool:
        if mean is None:
            return self.active
        if not self.active and mean > self.off_above:
            self.active = True
        elif self.active and mean < self.on_below:
            self.active = False
        return self.active


def mean_24h(samples: list[tuple[datetime, float]], now: datetime, hours: float = 24) -> float | None:
    """Zeitgewichteter Mittelwert der letzten `hours` Stunden (Stufenfunktion)."""
    start = now - timedelta(hours=hours)
    pts = sorted(samples)
    if not pts:
        return None
    total = 0.0
    span = 0.0
    for i, (t, v) in enumerate(pts):
        t0 = max(t, start)
        t1 = pts[i + 1][0] if i + 1 < len(pts) else now
        t1 = min(t1, now)
        if t1 <= t0:
            continue
        d = (t1 - t0).total_seconds()
        total += v * d
        span += d
    if span < 3 * 3600:  # weniger als 3 h Daten → noch kein Urteil
        return None
    return round(total / span, 1)
