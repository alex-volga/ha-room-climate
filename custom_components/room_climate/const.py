"""Constants for the Room Climate Controller integration."""

from __future__ import annotations

DOMAIN = "room_climate"

PLATFORMS: list[str] = [
    "climate",
    "switch",
    "button",
    "number",
    "sensor",
]

# Config keys
CONF_ROOM_NAME = "room_name"
CONF_TEMP_SENSOR = "temp_sensor"
CONF_HUMIDITY_SENSOR = "humidity_sensor"
CONF_OUTDOOR_TEMP_SENSOR = "outdoor_temp_sensor"
CONF_OUTDOOR_HUMIDITY_SENSOR = "outdoor_humidity_sensor"
CONF_WEATHER_ENTITY = "weather_entity"
CONF_AC_ENTITY = "ac_entity"
CONF_FAN_ENTITY = "fan_entity"
CONF_WINDOW_SENSOR = "window_sensor"
CONF_DOOR_SENSOR = "door_sensor"
CONF_CO2_SENSOR = "co2_sensor"
CONF_POWER_SENSOR = "power_sensor"

# Room & equipment physics
CONF_ROOM_VOLUME = "room_volume"
CONF_FAN_MAX_FLOW = "fan_max_flow"
CONF_FAN_MODE = "fan_mode"
CONF_OCCUPANTS = "occupants"

FAN_MODE_SUPPLY = "supply_only"
FAN_MODE_REVERSE = "reverse"

# Control tuning options
CONF_TARGET_TEMP = "target_temp"
CONF_TEMP_STEP = "temp_step"
CONF_DEADBAND = "deadband"
CONF_HYSTERESIS = "hysteresis"
CONF_WINDOW_OPEN_DELAY = "window_open_delay"
CONF_WINDOW_CLOSE_DELAY = "window_close_delay"
CONF_DOOR_BEHAVIOR = "door_behavior"
CONF_MAX_OUTDOOR_HUMIDITY = "max_outdoor_humidity"
CONF_NIGHT_START = "night_start"
CONF_NIGHT_END = "night_end"
CONF_NIGHT_MAX_FAN_PCT = "night_max_fan_pct"
CONF_NIGHT_AC_FAN_MODE = "night_ac_fan_mode"
CONF_DAY_AC_FAN_MODE = "day_ac_fan_mode"
CONF_POWER_RESTORE_DELAY = "power_restore_delay"
CONF_MANUAL_OVERRIDE_PAUSES = "manual_override_pauses"

DOOR_BEHAVIOR_WIDER = "wider_hysteresis"
DOOR_BEHAVIOR_PAUSE = "pause"

# Defaults
DEFAULT_ROOM_VOLUME = 35.0
DEFAULT_FAN_MAX_FLOW = 60.0
DEFAULT_FAN_MODE = FAN_MODE_SUPPLY
DEFAULT_OCCUPANTS = 2
DEFAULT_TARGET_TEMP = 22.0
DEFAULT_TEMP_STEP = 0.5
DEFAULT_DEADBAND = 0.7
DEFAULT_HYSTERESIS = 0.3
DEFAULT_WINDOW_OPEN_DELAY = 30
DEFAULT_WINDOW_CLOSE_DELAY = 15
DEFAULT_DOOR_BEHAVIOR = DOOR_BEHAVIOR_WIDER
DEFAULT_MAX_OUTDOOR_HUMIDITY = 80.0
DEFAULT_NIGHT_START = "22:00"
DEFAULT_NIGHT_END = "07:00"
DEFAULT_NIGHT_MAX_FAN_PCT = 40
DEFAULT_NIGHT_AC_FAN_MODE = "quiet"
DEFAULT_DAY_AC_FAN_MODE = "auto"
DEFAULT_POWER_RESTORE_DELAY = 120
DEFAULT_MANUAL_OVERRIDE_PAUSES = True

# Ventilation constants
FRESH_AIR_PER_PERSON_M3H = 25.0
EMPTY_ROOM_ACH = 0.2
CO2_TARGET_PPM = 800.0
CO2_MAX_PPM = 1200.0

# HVAC modes for our virtual climate
MODE_OFF = "off"
MODE_HEAT_COOL = "heat_cool"
MODE_COOL = "cool"
MODE_HEAT = "heat"

# Status / reason codes
STATUS_OFF = "off"
STATUS_IDLE = "idle"
STATUS_FREE_COOLING = "free_cooling"
STATUS_FREE_HEATING = "free_heating"
STATUS_AC_COOLING = "ac_cooling"
STATUS_AC_HEATING = "ac_heating"
STATUS_PAUSED_WINDOW = "paused_window"
STATUS_PAUSED_DOOR = "paused_door"
STATUS_PAUSED_POWER = "paused_power"
STATUS_MANUAL_OVERRIDE = "manual_override"

UPDATE_INTERVAL_SECONDS = 60
