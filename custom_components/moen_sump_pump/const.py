"""Constants for the Moen Smart Sump Pump Monitor integration."""

DOMAIN = "moen_sump_pump"

# A water reading older than this is stale. A working monitor reports a fresh
# distance on every poll (at most every 300 s), so this allows three missed polls.
WATER_READING_MAX_AGE = 900  # seconds

# Sensor Types
SENSOR_WATER_LEVEL = "water_level"
SENSOR_TEMPERATURE = "temperature"
SENSOR_HUMIDITY = "humidity"
SENSOR_PUMP_CAPACITY = "pump_capacity"
SENSOR_LAST_CYCLE = "last_cycle"

# Binary Sensor Types
BINARY_SENSOR_CONNECTIVITY = "connectivity"
BINARY_SENSOR_FLOOD_RISK = "flood_risk"
BINARY_SENSOR_POWER = "power"

# Device Classes
DEVICE_CLASS_WATER_LEVEL = "distance"

# Alert and event IDs for the NAB (sump pump monitor), with Moen's title and
# severity. The fallback when neither the v2 alerts API nor the event log gives
# a title. Checked against live event logs and the v2 alerts API (2026-12-08);
# see API_DOCUMENTATION.md for sources. tests/catalog_alert_ids.py compares
# this table with what an account's devices report.
ALERT_CODES: dict[str, dict[str, str]] = {
    "218": {"title": "Backup Test Scheduled", "severity": "info"},
    "224": {"title": "High Water Level", "severity": "warning"},
    "225": {"title": "Normal Water Level", "severity": "info"},
    "232": {"title": "Overflow Water Level", "severity": "critical"},
    "236": {"title": "Sensor Too Close", "severity": "critical"},
    # 250/252 drive the Water Detection sensor; not yet seen in a live log.
    "250": {"title": "Water Detected", "severity": "critical"},
    "252": {"title": "Water Was Detected", "severity": "warning"},
    "254": {"title": "Critical Flood Risk", "severity": "critical"},
    "256": {"title": "High Flood Risk", "severity": "critical"},
    "258": {"title": "Flood Risk", "severity": "warning"},
    "259": {"title": "Flood Risk Cleared", "severity": "info"},
    "260": {"title": "Main Pump Failed", "severity": "critical"},
    "261": {"title": "Main Pump Reset", "severity": "info"},
    "262": {"title": "Main Pump Overwhelmed", "severity": "critical"},
    "263": {"title": "Main Pump Recovered", "severity": "info"},
    "266": {"title": "Main Pump Not Stopping", "severity": "warning"},
    "267": {"title": "Main Pump Stops Normally", "severity": "info"},
    "268": {"title": "Backup Pump Failed", "severity": "critical"},
    "269": {"title": "Backup Pump Reset", "severity": "info"},
    "301": {"title": "Water Level Sensor Communication Lost", "severity": "critical"},
    "302": {"title": "Water Level Sensor Communication Restored", "severity": "info"},
    "303": {"title": "Faulty Sensor Installation", "severity": "critical"},
    "304": {"title": "Faulty Sensor Corrected", "severity": "info"},
    "1718": {"title": "Main Power Lost", "severity": "warning"},
    "2802": {"title": "Network Connected", "severity": "info"},
    "2803": {"title": "Device Lost", "severity": "critical"},
}
