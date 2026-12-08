"""Update platform for Moen Flo NAB."""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.update import UpdateEntity, UpdateEntityFeature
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
    """Set up Moen Flo NAB update entities."""
    coordinator: MoenFloNABDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_setup_device_entities(
        coordinator,
        entry,
        async_add_entities,
        lambda coord, duid, name, _data: [MoenFloNABFirmwareUpdate(coord, duid, name)],
    )


class MoenFloNABFirmwareUpdate(MoenFloNABEntity, UpdateEntity):
    """Firmware update entity for Moen Flo NAB devices."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_supported_features = UpdateEntityFeature(0)
    _attr_title = "Moen Sump Pump Firmware"
    _requires_online = False

    def __init__(
        self,
        coordinator: MoenFloNABDataUpdateCoordinator,
        device_duid: str,
        device_name: str,
    ) -> None:
        """Initialize the update entity."""
        super().__init__(coordinator, device_duid, device_name)
        self._attr_unique_id = f"{device_duid}_firmware_update"
        self._attr_name = f"{device_name} Firmware"

    @property
    def installed_version(self) -> str | None:
        """Return the currently installed firmware version."""
        info = self.device_data.get("info", {})
        return info.get("firmwareVersion")

    @property
    def latest_version(self) -> str | None:
        """Return the latest available firmware version."""
        firmware_info = self.device_data.get("firmware_info", {})
        return firmware_info.get("latest")

    @property
    def in_progress(self) -> bool:
        """Return whether an update is in progress."""
        return False
