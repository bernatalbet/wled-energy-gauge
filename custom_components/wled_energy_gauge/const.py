"""Constants for WLED Energy Gauge."""

DOMAIN = "wled_energy_gauge"

CONF_GRID_SENSOR = "grid_sensor"
CONF_EXPORT_SENSOR = "export_sensor"
CONF_INVERT = "invert_sign"
CONF_CONTRACTED = "contracted_power"
CONF_DEADBAND = "deadband"
CONF_IMPORT_COLOR = "import_color"
CONF_EXPORT_COLOR = "export_color"
CONF_BATTERY_SENSOR = "battery_sensor"
CONF_BATTERY_COLOR = "battery_color"
CONF_BRIGHTNESS = "brightness"
CONF_BACKGROUND = "background_color"
CONF_LED0_TOP = "led0_top"
CONF_MIN_INTERVAL = "min_update_interval"
CONF_SCHEDULE = "schedule_enabled"
CONF_OFF_TIME = "off_time"
CONF_ON_TIME = "on_time"

DEFAULTS = {
    CONF_INVERT: False,
    CONF_CONTRACTED: 4600,
    CONF_DEADBAND: 50,
    CONF_IMPORT_COLOR: [255, 0, 0],
    CONF_EXPORT_COLOR: [0, 255, 0],
    CONF_BATTERY_COLOR: [0, 80, 255],
    CONF_BRIGHTNESS: 120,
    CONF_BACKGROUND: [1, 1, 1],
    CONF_LED0_TOP: False,
    CONF_MIN_INTERVAL: 5,
    CONF_SCHEDULE: False,
    CONF_OFF_TIME: "23:00:00",
    CONF_ON_TIME: "07:00:00",
}

# Fallback values if the effect/palette list can't be read from the WLED
FALLBACK_FX_PERCENT = 98
FALLBACK_PAL_COLOR1 = 2
