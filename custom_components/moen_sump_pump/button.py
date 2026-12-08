"""Button platform for Moen Flo NAB."""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MoenFloNABDataUpdateCoordinator
from .const import DOMAIN
from .entity import MoenFloNABEntity, async_setup_device_entities

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Moen Flo NAB button entities."""
    coordinator: MoenFloNABDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_setup_device_entities(coordinator, entry, async_add_entities, _build_entities)


def _build_entities(coordinator, device_duid, device_name, device_data) -> list:
    """Return the buttons for one device."""
    entities = [
        MoenFloNABDismissAlertsButton(coordinator, device_duid, device_name),
        MoenFloNABResetPrimaryPumpButton(coordinator, device_duid, device_name),
    ]
    pump_info = device_data.get("info", {}).get("pumpInfo", {})
    if pump_info.get("hasBackupPump"):
        entities.append(
            MoenFloNABResetBackupPumpButton(coordinator, device_duid, device_name)
        )
    return entities


class MoenFloNABButtonBase(MoenFloNABEntity, ButtonEntity):
    """Base class for Moen Flo NAB buttons."""

    # Commands go through Moen's cloud, so keep them usable while offline.
    _requires_online = False


class MoenFloNABDismissAlertsButton(MoenFloNABButtonBase):
    """Button to dismiss all active alerts."""

    _attr_icon = "mdi:bell-cancel"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the button."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_dismiss_alerts"
        self._attr_name = f"{device_name} Dismiss Alerts"

    async def async_press(self) -> None:
        """Handle button press to dismiss all active alerts."""
        client_id = self.device_data.get("clientId")

        if not client_id:
            _LOGGER.error("No client ID found for device %s", self.device_duid)
            return

        _LOGGER.info("Dismissing all active alerts for device %s", self.device_duid)

        try:
            # Call the API to dismiss all alerts
            results = await self.coordinator.client.dismiss_all_alerts(client_id)

            if results:
                dismissed_count = sum(1 for success in results.values() if success)
                total_count = len(results)
                _LOGGER.info(
                    "Dismissed %d of %d active alerts for device %s",
                    dismissed_count,
                    total_count,
                    self.device_duid,
                )

                # Refresh coordinator data to update sensors
                await self.coordinator.async_request_refresh()
            else:
                _LOGGER.info("No active alerts to dismiss for device %s", self.device_duid)

        except Exception as err:
            _LOGGER.error("Failed to dismiss alerts: %s", err)


class MoenFloNABResetPrimaryPumpButton(MoenFloNABButtonBase):
    """Button to reset primary pump status (clears 'Main Pump Not Stopping' class alerts)."""

    _attr_icon = "mdi:pump"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the button."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_reset_primary_pump"
        self._attr_name = f"{device_name} Reset Primary Pump Status"

    async def async_press(self) -> None:
        """Send rst_primary shadow command to the device."""
        client_id = self.device_data.get("clientId")
        if not client_id:
            _LOGGER.error("No client ID found for device %s", self.device_duid)
            return

        _LOGGER.info("Resetting primary pump status for device %s", self.device_duid)
        try:
            success = await self.coordinator.client.reset_pump_status(client_id, pump="primary")
            if success:
                _LOGGER.info("Primary pump status reset accepted for device %s", self.device_duid)
                await self.coordinator.async_request_refresh()
            else:
                _LOGGER.warning("Primary pump status reset may not have been accepted for device %s", self.device_duid)
        except Exception as err:
            _LOGGER.error("Failed to reset primary pump status: %s", err)


class MoenFloNABResetBackupPumpButton(MoenFloNABButtonBase):
    """Button to reset backup pump status (clears 'Backup Pump Not Stopping' class alerts)."""

    _attr_icon = "mdi:pump"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the button."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_reset_backup_pump"
        self._attr_name = f"{device_name} Reset Backup Pump Status"

    async def async_press(self) -> None:
        """Send rst_backup shadow command to the device."""
        client_id = self.device_data.get("clientId")
        if not client_id:
            _LOGGER.error("No client ID found for device %s", self.device_duid)
            return

        _LOGGER.info("Resetting backup pump status for device %s", self.device_duid)
        try:
            success = await self.coordinator.client.reset_pump_status(client_id, pump="backup")
            if success:
                _LOGGER.info("Backup pump status reset accepted for device %s", self.device_duid)
                await self.coordinator.async_request_refresh()
            else:
                _LOGGER.warning("Backup pump status reset may not have been accepted for device %s", self.device_duid)
        except Exception as err:
            _LOGGER.error("Failed to reset backup pump status: %s", err)
