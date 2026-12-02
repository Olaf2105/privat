"""Konstanten für Heizklima."""

DOMAIN = "heizklima"
PLATFORMS = ["climate", "sensor", "binary_sensor", "switch", "select", "number"]
BOOST_OPTIONS = ["15", "30", "45", "60", "90", "120"]

CONF_ENTRY_TYPE = "entry_type"
TYPE_HOME = "home"
TYPE_ROOM = "room"

# --- Zuhause (Hub) ---
CONF_PERSONS = "persons"
CONF_AWAY_DELAY = "away_delay"            # min bis "weg" gilt
CONF_AWAY_LONG_HOURS = "away_long_hours"  # h bis "lange weg"
CONF_OUTDOOR_TEMP = "outdoor_temp"
CONF_OUTDOOR_HUMIDITY = "outdoor_humidity"
CONF_WEATHER = "weather"
CONF_GRID_POWER = "grid_power"            # W, + = Bezug, - = Einspeisung
CONF_PV_START_W = "pv_start_w"
CONF_PV_STOP_W = "pv_stop_w"
CONF_PV_MIN_OUTDOOR = "pv_min_outdoor"
CONF_BATTERY_SOC = "battery_soc"        # Speicher-Ladestand %
CONF_BATTERY_START = "battery_start"    # PV-Heizen erst ab SoC
CONF_BATTERY_STOP = "battery_stop"      # PV-Heizen aus unter SoC
CONF_WOLF_CORRECTION = "wolf_correction"  # number-Entität Sollwertkorrektur
CONF_WOLF_BASE = "wolf_base"
CONF_WOLF_MAX_DELTA = "wolf_max_delta"

# --- Raum ---
CONF_NAME = "name"
CONF_TEMP_SENSOR = "temp_sensor"
CONF_HUMIDITY_SENSOR = "humidity_sensor"
CONF_SENSOR_STALE = "sensor_stale"      # min ohne Meldung = ausgefallen
CONF_TRVS = "trvs"
CONF_WINDOWS = "windows"
CONF_WINDOW_DELAY = "window_delay"        # s
CONF_PRESENCE = "presence"
CONF_EXTERNAL_HEAT = "external_heat"      # z. B. Ofen an
CONF_PV_HEATER = "pv_heater"              # Klimaanlage für PV-Heizen
CONF_COMFORT = "comfort"
CONF_NIGHT = "night"
CONF_ECO = "eco"                          # kurz weg
CONF_AWAY_LONG = "away_long"              # lange weg
CONF_SCHEDULE = "schedule"              # optional: schedule-Helfer
CONF_DAY_START = "day_start"
CONF_DAY_END = "day_end"
CONF_PREHEAT = "preheat"
CONF_HUMIDITY_LIMIT = "humidity_limit"
CONF_GUEST_TEMP = "guest_temp"          # >0 = Gästeraum mit dieser Temperatur
CONF_BOOST_MINUTES = "boost_minutes"
CONF_BOOST_DELTA = "boost_delta"
CONF_ROOM_EMPTY_MIN = "room_empty_min"    # 0 = aus

DEFAULTS = {
    CONF_AWAY_DELAY: 15,
    CONF_AWAY_LONG_HOURS: 24,
    CONF_PV_START_W: 1200,
    CONF_PV_STOP_W: 400,
    CONF_PV_MIN_OUTDOOR: -5.0,
    CONF_BATTERY_START: 95,
    CONF_BATTERY_STOP: 85,
    CONF_WOLF_BASE: 2,
    CONF_WOLF_MAX_DELTA: 2,
    CONF_WINDOW_DELAY: 60,
    CONF_SENSOR_STALE: 90,
    CONF_COMFORT: 21.0,
    CONF_NIGHT: 19.0,
    CONF_ECO: 19.0,
    CONF_AWAY_LONG: 17.0,
    CONF_DAY_START: "06:00:00",
    CONF_DAY_END: "22:00:00",
    CONF_PREHEAT: True,
    CONF_HUMIDITY_LIMIT: 65,
    CONF_BOOST_MINUTES: 30,
    CONF_BOOST_DELTA: 2.0,
    CONF_ROOM_EMPTY_MIN: 0,
}

FROST_TEMP = 5.0
TRV_MIN_RESEND = 600       # s zwischen zwei TRV-Befehlen ohne Statuswechsel
WOLF_MIN_INTERVAL = 1800   # s zwischen Wolf-Änderungen
PV_HOLD = 600              # s Bedingung muss stabil sein

SIGNAL_HOME_UPDATE = "heizklima_home_update"
SIGNAL_ROOM_UPDATE = "heizklima_room_update_{}"

# Sync-Prüfung
SYNC_VERIFY_DELAY = 20     # s, wächst je Versuch
HAND_GRACE_AFTER_SEND = 60       # s: keine Handerkennung nach eigenem Befehl
HAND_GRACE_AFTER_RECONNECT = 120 # s: keine Handerkennung nach TRV-Ausfall
SYNC_MAX_RETRIES = 5
SYNC_OK = "ok"
SYNC_PENDING = "ausstehend"
SYNC_FAILED = "fehlgeschlagen"
SYNC_DRIFT = "abweichung"
SYNC_UNAVAILABLE = "nicht_erreichbar"
SYNC_SHADOW = "schattenmodus"

EVENT_LOG = "heizklima_ereignis"
LOG_SIZE = 100

BATTERY_LOW = 20           # % ab hier „schwach“
