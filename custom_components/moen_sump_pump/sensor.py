"""Sensor platform for Moen Flo NAB."""
from __future__ import annotations

from datetime import datetime, timezone, timedelta, date
import logging
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    UnitOfLength,
    UnitOfTemperature,
    UnitOfVolume,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MoenFloNABDataUpdateCoordinator
from .const import DOMAIN
from .entity import (
    MoenFloNABEntity,
    active_alerts,
    async_setup_device_entities,
    iter_alerts,
    water_reading_is_valid,
)

_LOGGER = logging.getLogger(__name__)


def _parse_iso(date_str: str) -> datetime | None:
    """Parse an ISO 8601 timestamp string, returning a timezone-aware datetime or None."""
    try:
        if date_str.endswith("Z"):
            date_str = date_str.replace("Z", "+00:00")
        dt = datetime.fromisoformat(date_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (ValueError, TypeError):
        return None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Moen Flo NAB sensors."""
    coordinator: MoenFloNABDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_setup_device_entities(coordinator, entry, async_add_entities, _build_entities)


_SENSOR_CLASSES: list[type[MoenFloNABSensorBase]] = []  # filled below the class definitions


def _build_entities(coordinator, device_duid, device_name, device_data) -> list:
    """Return the sensors for one device."""
    return [cls(coordinator, device_duid, device_name) for cls in _SENSOR_CLASSES]


class MoenFloNABSensorBase(MoenFloNABEntity, SensorEntity):
    """Base class for Moen Flo NAB sensors."""


class MoenFloNABWaterReadingSensor(MoenFloNABSensorBase):
    """Base for sensors computed from the current water distance.

    Unavailable while the monitor can't read its water sensor (it reports -1)
    or hasn't reported a reading recently, as well as while it is offline.
    """

    @property
    def available(self) -> bool:
        return super().available and water_reading_is_valid(self.device_data)


class MoenFloNABWaterDistanceSensor(MoenFloNABWaterReadingSensor):
    """Water distance sensor - distance from sensor to water surface."""

    _attr_device_class = SensorDeviceClass.DISTANCE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfLength.MILLIMETERS
    _attr_suggested_display_precision = 1
    _attr_icon = "mdi:arrow-expand-vertical"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_water_distance"
        self._attr_name = f"{device_name} Water Distance"

    @property
    def native_value(self) -> float | None:
        """Return the water distance in mm.

        crockTofDistance is in millimeters (282mm = 28.2cm).
        Lower value = water closer to sensor (basin fuller).
        Higher value = water farther from sensor (basin emptier).
        """
        info = self.device_data.get("info", {})
        distance = info.get("crockTofDistance")
        if distance is not None:
            try:
                return round(float(distance), 1)
            except (ValueError, TypeError):
                return None
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional attributes."""
        info = self.device_data.get("info", {})
        droplet = info.get("droplet", {})
        pump_info = info.get("pumpInfo", {})
        main_pump = pump_info.get("main", {})

        # Get pump thresholds from coordinator
        pump_thresholds = self.device_data.get("pump_thresholds", {})

        attrs = {
            "distance_cm": round(float(info.get("crockTofDistance", 0)) / 10, 1) if info.get("crockTofDistance") else None,
            "water_trend": droplet.get("trend"),  # rising/stable/receding
            "flood_risk": droplet.get("floodRisk"),
            "basin_diameter_inches": main_pump.get("crockDiameter"),
            "basin_diameter_mm": info.get("crockDiameterMM"),
            "pump_on_distance": pump_thresholds.get("pump_on_distance"),
            "pump_off_distance": pump_thresholds.get("pump_off_distance"),
        }

        return {k: v for k, v in attrs.items() if v is not None}


class MoenFloNABBasinFullnessSensor(MoenFloNABWaterReadingSensor):
    """Basin fullness sensor - percentage full based on pump cycle thresholds."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:hydraulic-oil-level"

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_basin_fullness"
        self._attr_name = f"{device_name} Water Level"

    @property
    def native_value(self) -> float | None:
        """Return the basin fullness percentage.

        100% = pump on distance (basin full, pump about to start)
        0% = pump off distance (basin empty, pump just finished)

        Formula: 100 - ((current - pump_on) / (pump_off - pump_on) * 100)
        """
        info = self.device_data.get("info", {})
        pump_thresholds = self.device_data.get("pump_thresholds", {})

        current_distance = info.get("crockTofDistance")
        pump_on_distance = pump_thresholds.get("pump_on_distance")
        pump_off_distance = pump_thresholds.get("pump_off_distance")

        # Need all three values to calculate
        if current_distance is None or pump_on_distance is None or pump_off_distance is None:
            return None

        # Avoid division by zero
        if pump_off_distance == pump_on_distance:
            return None

        try:
            # Calculate fullness percentage
            # Inverted because lower distance = fuller basin
            fullness = 100 - ((float(current_distance) - float(pump_on_distance)) /
                             (float(pump_off_distance) - float(pump_on_distance)) * 100)

            # Clamp to 0-100 range
            return max(0, min(100, round(fullness, 0)))
        except (ValueError, TypeError, ZeroDivisionError):
            return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional attributes."""
        info = self.device_data.get("info", {})
        pump_thresholds = self.device_data.get("pump_thresholds", {})

        attrs = {
            "current_distance_mm": info.get("crockTofDistance"),
            "pump_on_distance_mm": pump_thresholds.get("pump_on_distance"),
            "pump_off_distance_mm": pump_thresholds.get("pump_off_distance"),
            "observation_count": pump_thresholds.get("observation_count", 0),
        }

        return {k: v for k, v in attrs.items() if v is not None}


class MoenFloNABPumpOnDistanceSensor(MoenFloNABSensorBase):
    """Pump ON distance sensor - calculated from detected pump events."""

    _requires_online = False

    _attr_device_class = SensorDeviceClass.DISTANCE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfLength.MILLIMETERS
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:gauge-full"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_pump_on_distance"
        self._attr_name = f"{device_name} Estimated Pump On Distance"

    @property
    def native_value(self) -> int | None:
        """Return the pump ON distance threshold in mm.

        This is the water distance when the basin is full and pump starts.
        Lower distance = closer to sensor = fuller basin.
        """
        pump_thresholds = self.device_data.get("pump_thresholds", {})
        return pump_thresholds.get("pump_on_distance")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional attributes."""
        from datetime import datetime

        pump_thresholds = self.device_data.get("pump_thresholds", {})

        attrs = {
            "event_count": pump_thresholds.get("cycle_count", 0),
            "calculation_method": "event_detection" if pump_thresholds.get("cycle_count", 0) > 0 else "min_max_fallback",
            "history_mm": pump_thresholds.get("pump_on_history"),
        }

        # Add last event timestamp if available
        last_event = pump_thresholds.get("last_cycle")
        if last_event:
            attrs["last_event"] = datetime.fromtimestamp(last_event).isoformat()

        return {k: v for k, v in attrs.items() if v is not None}


class MoenFloNABPumpOffDistanceSensor(MoenFloNABSensorBase):
    """Pump OFF distance sensor - calculated from detected pump events."""

    _requires_online = False

    _attr_device_class = SensorDeviceClass.DISTANCE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfLength.MILLIMETERS
    _attr_suggested_display_precision = 0
    _attr_icon = "mdi:gauge-empty"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_pump_off_distance"
        self._attr_name = f"{device_name} Estimated Pump Off Distance"

    @property
    def native_value(self) -> int | None:
        """Return the pump OFF distance threshold in mm.

        This is the water distance when the basin is empty and pump stops.
        Higher distance = farther from sensor = emptier basin.
        """
        pump_thresholds = self.device_data.get("pump_thresholds", {})
        return pump_thresholds.get("pump_off_distance")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional attributes."""
        from datetime import datetime

        pump_thresholds = self.device_data.get("pump_thresholds", {})

        attrs = {
            "event_count": pump_thresholds.get("cycle_count", 0),
            "calculation_method": "event_detection" if pump_thresholds.get("cycle_count", 0) > 0 else "min_max_fallback",
            "history_mm": pump_thresholds.get("pump_off_history"),
        }

        # Add last event timestamp if available
        last_event = pump_thresholds.get("last_cycle")
        if last_event:
            attrs["last_event"] = datetime.fromtimestamp(last_event).isoformat()

        return {k: v for k, v in attrs.items() if v is not None}


class MoenFloNABTemperatureSensor(MoenFloNABSensorBase):
    """Temperature sensor."""

    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_temperature"
        self._attr_name = f"{device_name} Temperature"

    @property
    def native_unit_of_measurement(self) -> str:
        """Return the unit of measurement based on API response.

        The API returns unitOfMeasure as "F" or "C" based on user's
        Moen app settings. We use this to report the correct unit to HA.
        """
        env_data = self.device_data.get("environment", {})
        temp_data = env_data.get("tempData", {})
        unit = temp_data.get("unitOfMeasure", "F")

        if unit == "C":
            return UnitOfTemperature.CELSIUS
        # Default to Fahrenheit for backwards compatibility
        return UnitOfTemperature.FAHRENHEIT

    @property
    def native_value(self) -> float | None:
        """Return the temperature from environment data."""
        env_data = self.device_data.get("environment", {})
        temp_data = env_data.get("tempData", {})
        temp = temp_data.get("current")
        if temp is not None:
            try:
                return round(float(temp), 1)
            except (ValueError, TypeError):
                return None
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional attributes."""
        env_data = self.device_data.get("environment", {})
        temp_data = env_data.get("tempData", {})

        return {
            "low_threshold": temp_data.get("tempLowThreshold"),
            "high_threshold": temp_data.get("tempHighThreshold"),
            "api_unit": temp_data.get("unitOfMeasure"),
        }


class MoenFloNABHumiditySensor(MoenFloNABSensorBase):
    """Humidity sensor."""

    _attr_device_class = SensorDeviceClass.HUMIDITY
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = PERCENTAGE

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_humidity"
        self._attr_name = f"{device_name} Humidity"

    @property
    def native_value(self) -> float | None:
        """Return the humidity from environment data."""
        env_data = self.device_data.get("environment", {})
        humid_data = env_data.get("humidData", {})
        humidity = humid_data.get("current")
        if humidity is not None:
            try:
                return round(float(humidity), 1)
            except (ValueError, TypeError):
                return None
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional attributes."""
        env_data = self.device_data.get("environment", {})
        humid_data = env_data.get("humidData", {})
        
        return {
            "low_threshold": humid_data.get("humidLowThreshold"),
            "high_threshold": humid_data.get("humidHighThreshold"),
            "unit": humid_data.get("unitOfMeasure"),
        }


class MoenFloNABPumpCapacitySensor(MoenFloNABSensorBase):
    """Pump daily capacity sensor."""

    _requires_online = False

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_icon = "mdi:pump"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_pump_capacity"
        self._attr_name = f"{device_name} Daily Pump Capacity"

    @property
    def native_value(self) -> float | None:
        """Return the pump capacity percentage from TopTen data."""
        health_data = self.device_data.get("pump_health", {})
        
        # TopTen contains recent daily capacity usage
        if isinstance(health_data, dict) and "TopTen" in health_data:
            top_ten = health_data["TopTen"]
            if top_ten and len(top_ten) > 0:
                # Get the most recent day
                latest = top_ten[0]
                capacity = latest.get("capacity")
                if capacity is not None:
                    try:
                        return round(float(capacity), 1)
                    except (ValueError, TypeError):
                        return None
        
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional attributes."""
        health_data = self.device_data.get("pump_health", {})
        
        attrs = {
            "capacity_sufficient": health_data.get("pumpCapacitySufficient"),
            "pump_indicator": health_data.get("pumpIndicator"),
            "pump_size": health_data.get("pumpSize"),
        }
        
        # Add latest day info if available
        if isinstance(health_data, dict) and "TopTen" in health_data:
            top_ten = health_data["TopTen"]
            if top_ten and len(top_ten) > 0:
                latest = top_ten[0]
                attrs["date"] = latest.get("day")
                attrs["warn_color"] = latest.get("warnColor")
        
        return {k: v for k, v in attrs.items() if v is not None}


class MoenFloNABLastCycleSensor(MoenFloNABSensorBase):
    """Last pump cycle sensor with detailed Water In/Out data."""

    _requires_online = False

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:pump-off"

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_last_cycle"
        self._attr_name = f"{device_name} Last Pump Cycle"

    @property
    def native_value(self) -> datetime | None:
        """Return the last pump cycle time.

        Uses get_last_usage endpoint as primary source (likely updates sooner
        than the full session history after a new cycle completes), with the
        session history as fallback.
        """
        # Primary: last_usage endpoint (lightweight summary, may update sooner)
        last_usage = self.device_data.get("last_usage", {})
        last_usage_time = _parse_iso(last_usage.get("lastOutgoTime", ""))

        # Fallback: session history
        session_time = None
        cycles = self.device_data.get("pump_cycles", [])
        if cycles:
            session_time = _parse_iso(cycles[0].get("date", ""))

        if last_usage_time and session_time:
            return max(last_usage_time, session_time)
        return last_usage_time or session_time

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return comprehensive pump cycle data."""
        cycles = self.device_data.get("pump_cycles", [])
        
        if cycles and len(cycles) > 0:
            latest = cycles[0]
            
            # Calculate durations in human-readable format
            fill_time_sec = latest.get("fillTimeMS", 0) / 1000
            empty_time_sec = latest.get("emptyTimeMS", 0) / 1000
            
            fill_time_display = f"{int(fill_time_sec // 60)}min {int(fill_time_sec % 60)}sec" if fill_time_sec >= 60 else f"{int(fill_time_sec)}sec"
            empty_time_display = f"{int(empty_time_sec // 60)}min {int(empty_time_sec % 60)}sec" if empty_time_sec >= 60 else f"{int(empty_time_sec)}sec"
            
            attrs = {
                "water_in_rate": latest.get("fillVolume"),
                "water_in_units": latest.get("fillVolumeUnits"),
                "water_in_duration": fill_time_display,
                "water_out_volume": latest.get("emptyVolume"),
                "water_out_units": latest.get("emptyVolumeUnits"),
                "water_out_duration": empty_time_display,
                "backup_pump_ran": latest.get("backupRan"),
            }

            return {k: v for k, v in attrs.items() if v is not None}

        return {}


class MoenFloNABEstimatedNextRunSensor(MoenFloNABSensorBase):
    """Estimated next pump cycle sensor."""

    _requires_online = False

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:pump"

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_estimated_next_run"
        self._attr_name = f"{device_name} Next Pump Cycle"

    @property
    def native_value(self) -> datetime | None:
        """Return the estimated next pump cycle time.

        Uses now + estimatedTimeUntilNextRunMS (the backend's real-time prediction
        engine), rounded to the nearest minute to reduce recorder writes.
        Falls back to the static estimatedNextRun field if the countdown is absent.
        """
        last_usage = self.device_data.get("last_usage", {})
        estimated_next_run = last_usage.get("estimatedNextRun")
        ms_until = last_usage.get("estimatedTimeUntilNextRunMS")

        if not estimated_next_run or estimated_next_run == "-1":
            return None

        if ms_until is None:
            return _parse_iso(estimated_next_run)

        now = datetime.now(timezone.utc)
        raw = now + timedelta(milliseconds=ms_until)
        # Round to nearest minute to reduce recorder writes
        if raw.second >= 30:
            return raw.replace(second=0, microsecond=0) + timedelta(minutes=1)
        return raw.replace(second=0, microsecond=0)

class MoenFloNABBatterySensor(MoenFloNABSensorBase):
    """Battery level diagnostic sensor."""

    _attr_device_class = SensorDeviceClass.BATTERY
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_battery"
        self._attr_name = f"{device_name} Battery"

    @property
    def native_value(self) -> float | None:
        """Return the battery percentage."""
        info = self.device_data.get("info", {})
        battery = info.get("batteryPercentage")
        if battery is not None:
            try:
                return round(float(battery), 0)
            except (ValueError, TypeError):
                return None
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional attributes."""
        info = self.device_data.get("info", {})

        attrs = {
            "power_source": info.get("powerSource"),
            "battery_life_remaining": info.get("batteryLifeRemaining"),
        }

        return {k: v for k, v in attrs.items() if v is not None}


class MoenFloNABWiFiSignalSensor(MoenFloNABSensorBase):
    """WiFi signal strength diagnostic sensor."""

    _attr_device_class = SensorDeviceClass.SIGNAL_STRENGTH
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = SIGNAL_STRENGTH_DECIBELS_MILLIWATT
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:wifi"

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_wifi_signal"
        self._attr_name = f"{device_name} WiFi Signal"

    @property
    def available(self) -> bool:
        """Return False whenever Moen's connected flag is false.

        While that flag is stuck the signal strength stops updating too, even
        though the monitor's other readings are current.
        """
        return super().available and self.device_data.get("info", {}).get("connected") is not False

    @property
    def native_value(self) -> int | None:
        """Return the WiFi RSSI in dBm."""
        info = self.device_data.get("info", {})
        rssi = info.get("wifiRssi")
        if rssi is not None:
            try:
                return int(rssi)
            except (ValueError, TypeError):
                return None
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional attributes."""
        info = self.device_data.get("info", {})

        attrs = {
            "wifi_network": info.get("wifiNetwork"),
            "mac_address": info.get("macAddress"),
        }

        return {k: v for k, v in attrs.items() if v is not None}


# Home Assistant rejects states longer than 255 characters.
_MAX_STATE_LENGTH = 255


def join_alert_titles(titles: list[str]) -> str:
    """Join alert titles for a sensor state, or "None" when there are none.

    Titles that would push the state past Home Assistant's 255-character limit
    are summarised as "+N more".
    """
    if not titles:
        return "None"
    for shown in range(len(titles), 0, -1):
        text = ", ".join(titles[:shown])
        if shown < len(titles):
            text += f", +{len(titles) - shown} more"
        if len(text) <= _MAX_STATE_LENGTH:
            return text
    return titles[0][: _MAX_STATE_LENGTH - 1] + "…"


class MoenFloNABActiveAlertSensor(MoenFloNABSensorBase):
    """Every active alert, most severe first, or "None".

    The state lists the title of each active critical and warning alert, so a
    monitor with two problems shows both ("Main Pump Failed, Backup Pump
    Failed"). Info alerts such as "Backup Test Scheduled" are left out of the
    state, as in the Moen app, but stay in the alerts attribute.
    """

    _requires_online = False
    _attr_icon = "mdi:alert"

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_active_alert"
        self._attr_name = f"{device_name} Active Alert"

    @property
    def native_value(self) -> str:
        """Return the active alert titles, most severe then newest first."""
        titles = [
            a.description for a in active_alerts(self.device_data)
            if a.severity != "info"
        ]
        return join_alert_titles(titles)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return every active alert, and recently cleared ones for context."""
        alerts = active_alerts(self.device_data)
        shown = [a for a in alerts if a.severity != "info"]
        attrs: dict[str, Any] = {
            "count": len(shown),
            "alerts": [a.as_dict() for a in alerts],
        }
        if shown:
            attrs["severity"] = shown[0].severity
            attrs["alert_id"] = shown[0].id
            attrs["since"] = shown[0].timestamp
            if shown[0].text:
                attrs["text"] = shown[0].text
        cleared = sorted(
            (
                a for a in iter_alerts(self.device_data)
                if a.state.startswith("inactive_")
            ),
            key=lambda a: a.timestamp or "",
            reverse=True,
        )
        if cleared:
            attrs["recent_cleared_alerts"] = [a.as_dict() for a in cleared[:5]]
        return attrs


class MoenFloNABLastReadingSensor(MoenFloNABSensorBase):
    """When the monitor last reported a water level reading."""

    _requires_online = False
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:clock-check-outline"

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_last_reading"
        self._attr_name = f"{device_name} Last Reading"

    @property
    def native_value(self) -> datetime | None:
        """Return the time of the last reading, from the device shadow."""
        return self.device_data.get("last_reading")


class MoenFloNABPrimaryPumpManufacturerSensor(MoenFloNABSensorBase):
    """Primary pump manufacturer diagnostic sensor."""

    _requires_online = False

    _attr_icon = "mdi:factory"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_primary_pump_manufacturer"
        self._attr_name = f"{device_name} Primary Pump Manufacturer"

    @property
    def native_value(self) -> str | None:
        """Return the primary pump manufacturer."""
        info = self.device_data.get("info", {})
        pump_info = info.get("pumpInfo", {})
        main_pump = pump_info.get("main", {})
        manufacturer = main_pump.get("manufacturer")
        return manufacturer if manufacturer else None


class MoenFloNABPrimaryPumpModelSensor(MoenFloNABSensorBase):
    """Primary pump model number diagnostic sensor."""

    _requires_online = False

    _attr_icon = "mdi:pump"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_primary_pump_model"
        self._attr_name = f"{device_name} Primary Pump Model"

    @property
    def native_value(self) -> str | None:
        """Return the primary pump model number."""
        info = self.device_data.get("info", {})
        pump_info = info.get("pumpInfo", {})
        main_pump = pump_info.get("main", {})
        model = main_pump.get("model")
        return model if model else None


class MoenFloNABPrimaryPumpInstallDateSensor(MoenFloNABSensorBase):
    """Primary pump install date diagnostic sensor."""

    _requires_online = False

    _attr_device_class = SensorDeviceClass.DATE
    _attr_icon = "mdi:calendar-check"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_primary_pump_install_date"
        self._attr_name = f"{device_name} Primary Pump Install Date"

    @property
    def native_value(self) -> date | None:
        """Return the primary pump install date."""
        info = self.device_data.get("info", {})
        pump_info = info.get("pumpInfo", {})
        main_pump = pump_info.get("main", {})
        install_date_str = main_pump.get("installDate")
        if install_date_str:
            try:
                # Parse ISO timestamp and extract date
                # Format: "2010-12-31T08:54:53.000Z" → date(2010, 12, 31)
                dt = datetime.fromisoformat(install_date_str.replace("Z", "+00:00"))
                return dt.date()
            except (ValueError, AttributeError):
                pass
        return None


class MoenFloNABBasinDiameterSensor(MoenFloNABSensorBase):
    """Basin diameter diagnostic sensor."""

    _requires_online = False

    _attr_device_class = SensorDeviceClass.DISTANCE
    _attr_icon = "mdi:diameter"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_native_unit_of_measurement = UnitOfLength.MILLIMETERS

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_basin_diameter"
        self._attr_name = f"{device_name} Basin Diameter"

    @property
    def native_value(self) -> float | None:
        """Return the basin diameter in millimeters.

        Using mm as native unit allows Home Assistant to automatically
        convert to the user's preferred unit system (inches for imperial).

        Prefers pumpInfo.main.crockDiameter (inches, converted to mm) over
        crockDiameterMM because the Moen API can return inconsistent values
        between these two fields, and pumpInfo.main.crockDiameter reflects
        the user-configured value more reliably.
        """
        info = self.device_data.get("info", {})
        pump_info = info.get("pumpInfo", {})
        main_pump = pump_info.get("main", {})
        diameter_inches = main_pump.get("crockDiameter")
        if diameter_inches is not None:
            try:
                return float(diameter_inches) * 25.4
            except (ValueError, TypeError):
                pass
        diameter_mm = info.get("crockDiameterMM")
        if diameter_mm is not None:
            try:
                return float(diameter_mm)
            except (ValueError, TypeError):
                return None
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional attributes."""
        info = self.device_data.get("info", {})
        pump_info = info.get("pumpInfo", {})
        main_pump = pump_info.get("main", {})
        return {
            "basin_diameter_inches": main_pump.get("crockDiameter"),
        }


class MoenFloNABBackupPumpManufacturerSensor(MoenFloNABSensorBase):
    """Backup pump manufacturer diagnostic sensor."""

    _requires_online = False

    _attr_icon = "mdi:factory"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_backup_pump_manufacturer"
        self._attr_name = f"{device_name} Backup Pump Manufacturer"

    @property
    def native_value(self) -> str | None:
        """Return the backup pump manufacturer."""
        info = self.device_data.get("info", {})
        pump_info = info.get("pumpInfo", {})
        backup_pump = pump_info.get("backup", {})
        manufacturer = backup_pump.get("manufacturer")
        return manufacturer if manufacturer else None


class MoenFloNABBackupPumpModelSensor(MoenFloNABSensorBase):
    """Backup pump model number diagnostic sensor."""

    _requires_online = False

    _attr_icon = "mdi:pump"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_backup_pump_model"
        self._attr_name = f"{device_name} Backup Pump Model"

    @property
    def native_value(self) -> str | None:
        """Return the backup pump model number."""
        info = self.device_data.get("info", {})
        pump_info = info.get("pumpInfo", {})
        backup_pump = pump_info.get("backup", {})
        model = backup_pump.get("model")
        return model if model else None


class MoenFloNABBackupPumpInstallDateSensor(MoenFloNABSensorBase):
    """Backup pump install date diagnostic sensor."""

    _requires_online = False

    _attr_device_class = SensorDeviceClass.DATE
    _attr_icon = "mdi:calendar-check"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_backup_pump_install_date"
        self._attr_name = f"{device_name} Backup Pump Install Date"

    @property
    def native_value(self) -> date | None:
        """Return the backup pump install date."""
        info = self.device_data.get("info", {})
        pump_info = info.get("pumpInfo", {})
        backup_pump = pump_info.get("backup", {})
        install_date_str = backup_pump.get("installDate")
        if install_date_str:
            try:
                # Parse ISO timestamp and extract date
                dt = datetime.fromisoformat(install_date_str.replace("Z", "+00:00"))
                return dt.date()
            except (ValueError, AttributeError):
                pass
        return None


class MoenFloNABBackupPumpTestFrequencySensor(MoenFloNABSensorBase):
    """Backup pump test frequency diagnostic sensor."""

    _requires_online = False

    _attr_icon = "mdi:calendar-clock"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_backup_pump_test_frequency"
        self._attr_name = f"{device_name} Backup Pump Test Frequency"

    @property
    def native_value(self) -> str | None:
        """Return the backup pump test frequency."""
        info = self.device_data.get("info", {})
        pump_info = info.get("pumpInfo", {})
        backup_pump = pump_info.get("backup", {})
        frequency = backup_pump.get("pumpTestFrequency")
        return frequency if frequency else None


class MoenFloNABBackupPumpBatteryWaterSensor(MoenFloNABSensorBase):
    """Backup pump battery requires water diagnostic sensor."""

    _requires_online = False

    _attr_icon = "mdi:battery-plus"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_backup_pump_battery_water"
        self._attr_name = f"{device_name} Backup Pump Battery Requires Water"

    @property
    def native_value(self) -> str | None:
        """Return whether backup pump battery requires water."""
        info = self.device_data.get("info", {})
        pump_info = info.get("pumpInfo", {})
        backup_pump = pump_info.get("backup", {})
        requires_water = backup_pump.get("batteryNeedsWater")
        if requires_water is not None:
            return "Yes" if requires_water else "No"
        return None


class MoenFloNABBackupPumpInstalledSensor(MoenFloNABSensorBase):
    """Backup pump installed diagnostic sensor."""

    _requires_online = False

    _attr_icon = "mdi:pump"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_backup_pump_installed"
        self._attr_name = f"{device_name} Backup Pump Installed"

    @property
    def native_value(self) -> str | None:
        """Return whether backup pump is installed."""
        info = self.device_data.get("info", {})
        pump_info = info.get("pumpInfo", {})
        installed = pump_info.get("hasBackupPump")
        if installed is not None:
            return "Yes" if installed else "No"
        return None


class MoenFloNABPollingPeriodSensor(MoenFloNABSensorBase):
    """Polling period diagnostic sensor showing current update interval."""

    _requires_online = False

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = "s"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_icon = "mdi:timer-outline"

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_polling_period"
        self._attr_name = f"{device_name} Polling Period"

    @property
    def native_value(self) -> int | None:
        """Return the current polling interval in seconds."""
        if self.coordinator.update_interval:
            return int(self.coordinator.update_interval.total_seconds())
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional attributes."""
        from datetime import datetime, timezone

        # Count recent pump cycles for context
        pump_cycles = self.device_data.get("pump_cycles", [])
        now = datetime.now(timezone.utc)
        recent_cycles = 0

        for cycle in pump_cycles:
            try:
                cycle_time_str = cycle.get("date", "")
                if cycle_time_str:
                    cycle_time = datetime.fromisoformat(cycle_time_str.replace("Z", "+00:00"))
                    minutes_ago = (now - cycle_time).total_seconds() / 60
                    if minutes_ago <= 15:
                        recent_cycles += 1
            except (ValueError, AttributeError):
                continue

        # Check for active alerts
        info = self.device_data.get("info", {})
        alerts = info.get("alerts", {})
        active_alerts = sum(
            1 for alert_data in alerts.values()
            if isinstance(alert_data, dict)
            and "active" in alert_data.get("state", "")
            and "inactive" not in alert_data.get("state", "")
        )

        return {
            "cycles_last_15_min": recent_cycles,
            "active_alerts": active_alerts,
            "adaptive_polling": "enabled",
        }


class MoenFloNABPumpCyclesLast15MinSensor(MoenFloNABSensorBase):
    """Pump cycles in last 15 minutes diagnostic sensor."""

    _requires_online = False

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "cycles"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_icon = "mdi:counter"

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_pump_cycles_last_15_min"
        self._attr_name = f"{device_name} Pump Cycles Last 15 Minutes"

    @property
    def native_value(self) -> int | None:
        """Return the number of pump cycles in the last 15 minutes."""
        from datetime import datetime, timezone

        pump_cycles = self.device_data.get("pump_cycles", [])
        now = datetime.now(timezone.utc)
        recent_cycles = 0

        for cycle in pump_cycles:
            try:
                cycle_time_str = cycle.get("date", "")
                if cycle_time_str:
                    cycle_time = datetime.fromisoformat(cycle_time_str.replace("Z", "+00:00"))
                    minutes_ago = (now - cycle_time).total_seconds() / 60
                    if minutes_ago <= 15:
                        recent_cycles += 1
            except (ValueError, AttributeError):
                continue

        return recent_cycles

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional attributes."""
        from datetime import datetime, timezone

        pump_cycles = self.device_data.get("pump_cycles", [])
        now = datetime.now(timezone.utc)

        # Get timestamps of recent cycles
        recent_cycle_times = []
        for cycle in pump_cycles:
            try:
                cycle_time_str = cycle.get("date", "")
                if cycle_time_str:
                    cycle_time = datetime.fromisoformat(cycle_time_str.replace("Z", "+00:00"))
                    minutes_ago = (now - cycle_time).total_seconds() / 60
                    if minutes_ago <= 15:
                        recent_cycle_times.append(cycle_time_str)
            except (ValueError, AttributeError):
                continue

        attrs = {}
        if recent_cycle_times:
            attrs["recent_cycle_times"] = recent_cycle_times
            attrs["most_recent_cycle"] = recent_cycle_times[0] if recent_cycle_times else None

        return attrs


_SENSOR_CLASSES.extend([
    MoenFloNABWaterDistanceSensor,
    MoenFloNABBasinFullnessSensor,
    MoenFloNABPumpOnDistanceSensor,
    MoenFloNABPumpOffDistanceSensor,
    MoenFloNABTemperatureSensor,
    MoenFloNABHumiditySensor,
    MoenFloNABPumpCapacitySensor,
    MoenFloNABLastCycleSensor,
    MoenFloNABEstimatedNextRunSensor,
    # Diagnostic
    MoenFloNABBatterySensor,
    MoenFloNABWiFiSignalSensor,
    MoenFloNABPollingPeriodSensor,
    MoenFloNABPumpCyclesLast15MinSensor,
    MoenFloNABLastReadingSensor,
    # Alerts
    MoenFloNABActiveAlertSensor,
    # Pump configuration diagnostics
    MoenFloNABPrimaryPumpManufacturerSensor,
    MoenFloNABPrimaryPumpModelSensor,
    MoenFloNABPrimaryPumpInstallDateSensor,
    MoenFloNABBasinDiameterSensor,
    MoenFloNABBackupPumpManufacturerSensor,
    MoenFloNABBackupPumpModelSensor,
    MoenFloNABBackupPumpInstallDateSensor,
    MoenFloNABBackupPumpTestFrequencySensor,
    MoenFloNABBackupPumpBatteryWaterSensor,
    MoenFloNABBackupPumpInstalledSensor,
])
