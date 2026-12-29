"""Binary sensor platform for Moen Flo NAB."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MoenFloNABDataUpdateCoordinator
from .const import DOMAIN
from .entity import (
    MoenFloNABEntity,
    active_alerts,
    async_setup_device_entities,
    device_is_offline,
)

_LOGGER = logging.getLogger(__name__)

# droplet.floodRisk values that mean there is no flood risk. Live devices report
# strings ("normal" when the backend has assessed the basin, "unknown" when it
# hasn't); any other value, including one Moen adds later, counts as a risk so
# the sensor fails safe.
NO_FLOOD_RISK_VALUES = frozenset({"normal", "unknown"})


def _is_flood_risk(flood_risk: Any) -> bool:
    """Return whether a droplet.floodRisk value indicates a flood risk."""
    if isinstance(flood_risk, str):
        value = flood_risk.strip().lower()
        return bool(value) and value not in NO_FLOOD_RISK_VALUES
    # API_DOCUMENTATION.md describes a 0-100 integer score; keep the existing
    # behavior for that shape (a missing or zero score is no risk).
    return bool(flood_risk)


def _ms_to_iso(value: Any) -> str | None:
    """Convert a Unix millisecond timestamp to an ISO 8601 string."""
    if not isinstance(value, (int, float)) or value <= 0:
        return None
    return datetime.fromtimestamp(value / 1000, timezone.utc).isoformat()


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Moen Flo NAB binary sensors."""
    coordinator: MoenFloNABDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_setup_device_entities(coordinator, entry, async_add_entities, _build_entities)


def _build_entities(coordinator, device_duid, device_name, device_data) -> list:
    """Return the binary sensors for one device."""
    return [
        MoenFloNABConnectivitySensor(coordinator, device_duid, device_name),
        MoenFloNABFloodRiskSensor(coordinator, device_duid, device_name),
        MoenFloNABPowerSensor(coordinator, device_duid, device_name),
        # Remote sensing cable
        MoenFloNABWaterDetectionSensor(coordinator, device_duid, device_name),
        MoenFloNABCriticalAlertSensor(coordinator, device_duid, device_name),
        MoenFloNABWarningAlertSensor(coordinator, device_duid, device_name),
    ]


class MoenFloNABBinarySensorBase(MoenFloNABEntity, BinarySensorEntity):
    """Base class for Moen Flo NAB binary sensors."""


class MoenFloNABConnectivitySensor(MoenFloNABBinarySensorBase):
    """Device connectivity binary sensor."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _requires_online = False  # shows the offline state itself

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_connectivity"
        self._attr_name = f"{device_name} Connectivity"

    @property
    def is_on(self) -> bool | None:
        """Return true if device is connected."""
        if self.device_data.get("info", {}).get("connected") is None:
            return None
        return not device_is_offline(self.device_data)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional attributes."""
        info = self.device_data.get("info", {})
        return {
            "wifi_rssi": info.get("wifiRssi"),
            "wifi_network": info.get("wifiNetwork"),
            "last_connect": _ms_to_iso(info.get("lastConnect")),
            "firmware_version": info.get("firmwareVersion"),
        }


class MoenFloNABFloodRiskSensor(MoenFloNABBinarySensorBase):
    """Flood risk binary sensor."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_flood_risk"
        self._attr_name = f"{device_name} Flood Risk"

    @property
    def is_on(self) -> bool:
        """Return true if there is a flood risk.

        This sensor reflects the device's flood risk assessment from the
        droplet.floodRisk field. The sensor is OFF when floodRisk is missing,
        "normal" or "unknown", and ON for any other value.
        """
        info = self.device_data.get("info", {})
        droplet = info.get("droplet", {})
        return _is_flood_risk(droplet.get("floodRisk"))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional attributes."""
        info = self.device_data.get("info", {})
        droplet = info.get("droplet", {})

        attrs = {
            "water_level_mm": info.get("crockTofDistance"),
            "water_trend": droplet.get("trend"),  # rising/stable/receding
            "flood_risk_level": droplet.get("floodRisk"),
            "primary_pump_state": droplet.get("primaryState"),
            "backup_pump_state": droplet.get("backupState"),
        }

        return {k: v for k, v in attrs.items() if v is not None}


class MoenFloNABPowerSensor(MoenFloNABBinarySensorBase):
    """Power status binary sensor."""

    _attr_device_class = BinarySensorDeviceClass.POWER
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_power"
        self._attr_name = f"{device_name} AC Power"

    @property
    def is_on(self) -> bool | None:
        """Return true if AC power is available.

        Unknown (None) when powerSource is missing, so missing data is never
        reported as a power loss.
        """
        power_source = self.device_data.get("info", {}).get("powerSource")
        if not power_source:
            return None
        return power_source == "ac"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional attributes."""
        info = self.device_data.get("info", {})
        return {
            "power_source": info.get("powerSource"),
            "battery_percentage": info.get("batteryPercentage"),
            "battery_life_remaining": info.get("batteryLifeRemaining"),
        }


class MoenFloNABWaterDetectionSensor(MoenFloNABBinarySensorBase):
    """Water detection binary sensor (remote sensing cable)."""

    _attr_device_class = BinarySensorDeviceClass.MOISTURE

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_water_detection"
        self._attr_name = f"{device_name} Water Detection"

    @property
    def is_on(self) -> bool:
        """Return true if water is detected by remote sensing cable.

        Event ID 250 = Water Detected (critical)
        Event ID 252 = Water Was Detected (warning - no longer detected)
        """
        event_logs = self.device_data.get("event_logs", {})
        events = event_logs.get("events", [])

        if not events:
            return False

        # Check most recent water detection events
        for event in events:
            event_id = str(event.get("id", ""))

            # Event 250 = Water currently detected
            if event_id == "250":
                return True

            # Event 252 = Water was detected (cleared)
            # If we see this before 250, water is no longer detected
            if event_id == "252":
                return False

        return False

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional attributes."""
        event_logs = self.device_data.get("event_logs", {})
        events = event_logs.get("events", [])

        if not events:
            return {}

        # Find the most recent water detection event (250 or 252)
        for event in events:
            event_id = str(event.get("id", ""))
            if event_id in ["250", "252"]:
                return {
                    "event_id": event.get("id"),
                    "event_title": event.get("title"),
                    "event_severity": event.get("severity"),
                    "event_time": event.get("time"),
                    "event_details": event.get("text"),
                }

        return {}


class MoenFloNABAlertSeveritySensor(MoenFloNABBinarySensorBase):
    """Problem sensor that is on while an alert of one severity is active.

    Problem sensors appear on Home Assistant's Maintenance dashboard. Alerts
    count while their condition is occurring (state "active_..."), whether or
    not they have been acknowledged in the app; suppressed alerts don't count.
    """

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _requires_online = False  # alerts such as "device offline" must stay visible
    _severity: str

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_{self._severity}_alerts"
        self._attr_name = f"{device_name} {self._severity.title()} Alerts"

    @property
    def is_on(self) -> bool:
        """Return true if any alert of this severity is active."""
        return bool(active_alerts(self.device_data, self._severity))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the active alerts of this severity."""
        alerts = [a.as_dict() for a in active_alerts(self.device_data, self._severity)]
        attrs: dict[str, Any] = {f"{self._severity}_alert_count": len(alerts)}
        if alerts:
            attrs[f"{self._severity}_alerts"] = alerts
        return attrs


class MoenFloNABCriticalAlertSensor(MoenFloNABAlertSeveritySensor):
    """Binary sensor for critical severity alerts (enabled by default)."""

    _severity = "critical"


class MoenFloNABWarningAlertSensor(MoenFloNABAlertSeveritySensor):
    """Binary sensor for warning severity alerts."""

    _severity = "warning"
    _attr_entity_registry_enabled_default = False
