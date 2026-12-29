"""Shared entity base and helpers for Moen Smart Sump Pump Monitor."""
from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, NamedTuple

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import callback
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import ALERT_CODES, DOMAIN, WATER_READING_MAX_AGE

if TYPE_CHECKING:
    from . import MoenFloNABDataUpdateCoordinator

# Most severe first; used to pick the alert shown by the alert text sensor.
SEVERITY_RANK = {"critical": 0, "warning": 1, "info": 2}


def device_display_name(device_duid: str, device_data: dict[str, Any]) -> str:
    """Return the device name: "<location> <nickname>", or the nickname alone."""
    info = device_data.get("info", {})
    base_name = info.get("nickname") or f"Sump Pump {device_duid[:8]}"
    location_name = device_data.get("locationName")
    return f"{location_name} {base_name}" if location_name else base_name


def device_is_offline(device_data: dict[str, Any]) -> bool:
    """Return True when the monitor is disconnected from Moen's cloud.

    Moen's connected flag can stick at false after a quick reconnect while the
    monitor keeps reporting, so a recent water reading overrules it.
    """
    if device_data.get("info", {}).get("connected") is not False:
        return False
    last_reported = device_data.get("last_reported")
    if last_reported is None:
        return True
    age = (datetime.now(timezone.utc) - last_reported).total_seconds()
    return age > WATER_READING_MAX_AGE


def water_reading_is_valid(device_data: dict[str, Any]) -> bool:
    """Return True when crockTofDistance is a current, real reading.

    The monitor reports -1 when it can't read the water sensor (alert 301,
    "Water Level Sensor Communication Lost"). The shadow metadata timestamp
    says when the device last reported a distance; a working monitor updates
    it on every poll, so an old one means the reading is stale.
    """
    distance = device_data.get("info", {}).get("crockTofDistance")
    try:
        if distance is None or float(distance) < 0:
            return False
    except (TypeError, ValueError):
        return False

    last_reading = device_data.get("last_reading")
    if last_reading is None:
        # No MQTT metadata this poll (REST fallback): can't judge age.
        return True
    age = (datetime.now(timezone.utc) - last_reading).total_seconds()
    return age <= WATER_READING_MAX_AGE


def events_for_device(events: list[dict[str, Any]], client_id: Any) -> list[dict[str, Any]]:
    """Return the event-log entries that belong to one monitor.

    The device logs endpoint returns the whole account's events, whatever duid
    is asked for; each entry carries its monitor's numeric clientId in "duid".
    Entries without a duid are kept.
    """
    return [
        event for event in events
        if event.get("duid") is None or str(event["duid"]) == str(client_id)
    ]


def alert_is_active(state: str | None) -> bool:
    """Return True while an alert's condition is occurring and not suppressed.

    States are "{active|inactive}_{unlack|lack}_{unrack|rack}_{unsuppressed|suppressed}".
    A cleared alert ("inactive_unlack_...") stays in the app's list until it is
    acknowledged, but the problem is over, so it doesn't count.
    """
    if not state:
        return False
    return state.startswith("active_") and not state.endswith("_suppressed")


class Alert(NamedTuple):
    """One alert, with title and severity resolved from the available sources."""

    id: str
    description: str
    severity: str
    timestamp: str | None
    state: str
    text: str | None = None  # Moen's explanation, e.g. what to do about it

    @property
    def active(self) -> bool:
        return alert_is_active(self.state)

    def as_dict(self) -> dict[str, Any]:
        data = {
            "id": self.id,
            "description": self.description,
            "severity": self.severity,
            "timestamp": self.timestamp,
            "state": self.state,
        }
        if self.text:
            data["text"] = self.text
        return data


def iter_alerts(device_data: dict[str, Any]) -> Iterator[Alert]:
    """Yield every alert for a device.

    Title and severity come from the v2 alerts API when present, then from the
    notification metadata mined from event logs, then from ALERT_CODES.
    """
    alerts = device_data.get("info", {}).get("alerts")
    if not isinstance(alerts, dict):
        return
    metadata = device_data.get("notification_metadata", {})
    for alert_id, alert_data in alerts.items():
        if not isinstance(alert_data, dict):
            continue
        meta = metadata.get(str(alert_id), {})
        known = ALERT_CODES.get(str(alert_id), {})
        description = (
            alert_data.get("title")
            or meta.get("title")
            or known.get("title")
            or f"Alert {alert_id}"
        )
        severity = (
            alert_data.get("severity") or meta.get("severity") or known.get("severity") or "unknown"
        ).lower()
        yield Alert(
            id=str(alert_id),
            description=description,
            severity=severity,
            timestamp=alert_data.get("timestamp"),
            state=alert_data.get("state", ""),
            text=alert_data.get("text") or meta.get("text"),
        )


def active_alerts(device_data: dict[str, Any], severity: str | None = None) -> list[Alert]:
    """Return active alerts, most severe then newest first, optionally of one severity."""
    found = [
        a for a in iter_alerts(device_data)
        if a.active and (severity is None or a.severity == severity)
    ]
    found.sort(key=lambda a: a.timestamp or "", reverse=True)
    found.sort(key=lambda a: SEVERITY_RANK.get(a.severity, 3))
    return found


def async_setup_device_entities(
    coordinator: MoenFloNABDataUpdateCoordinator,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
    build: Callable[[Any, str, str, dict[str, Any]], list[Entity]],
) -> None:
    """Add entities for every device now, and for devices that appear later.

    build(coordinator, device_duid, device_name, device_data) returns the
    entities for one device. A device added to the Moen account shows up on the
    next poll without reloading the integration.
    """
    known: set[str] = set()

    @callback
    def _add_new_devices() -> None:
        if coordinator.reload_pending:
            return
        new_entities: list[Entity] = []
        for device_duid, device_data in (coordinator.data or {}).items():
            if device_duid in known:
                continue
            known.add(device_duid)
            name = device_display_name(device_duid, device_data)
            new_entities.extend(build(coordinator, device_duid, name, device_data))
        if new_entities:
            async_add_entities(new_entities)

    _add_new_devices()
    entry.async_on_unload(coordinator.async_add_listener(_add_new_devices))


class MoenFloNABEntity(CoordinatorEntity):
    """Base for all Moen Smart Sump Pump Monitor entities.

    Entities go unavailable when the device is no longer in the Moen account,
    so they never compute states from missing data. Entities that show a live
    reading (_requires_online) also go unavailable while the monitor is offline,
    so week-old values don't look current.
    """

    _requires_online = True

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self.device_duid = device_duid
        self.device_name = device_name

    @property
    def device_data(self) -> dict[str, Any]:
        """Return this device's data from the coordinator."""
        return (self.coordinator.data or {}).get(self.device_duid, {})

    @property
    def available(self) -> bool:
        """Return whether the entity has a trustworthy state."""
        if not super().available:
            return False
        if self.device_duid not in (self.coordinator.data or {}):
            return False
        if self._requires_online and device_is_offline(self.device_data):
            return False
        return True

    @property
    def device_info(self):
        """Return device info."""
        info = self.device_data.get("info", {})
        return {
            "identifiers": {(DOMAIN, self.device_duid)},
            "name": self.device_name,
            "manufacturer": "Moen",
            "model": "Moen Smart Sump Pump Monitor",
            "sw_version": info.get("firmwareVersion"),
        }
