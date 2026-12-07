"""Repairs for Moen Smart Sump Pump Monitor."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant import data_entry_flow
from homeassistant.components.repairs import ConfirmRepairFlow, RepairsFlow
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from . import async_move_device, async_reload_after_move
from .const import DOMAIN
from .entity import device_display_name

REMOVE = "remove"


class DeviceRemovedRepairFlow(RepairsFlow):
    """Handle a device that is no longer in the Moen account.

    The user either moves it onto a device that is in the account (a monitor
    that was re-added in the Moen app under a different name), keeping its
    entity IDs and history, or deletes it.
    """

    def __init__(self, entry_id: str, old_duid: str) -> None:
        """Initialize the flow."""
        self._entry_id = entry_id
        self._old_duid = old_duid

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> data_entry_flow.FlowResult:
        """Ask what to do with the device."""
        coordinator = self.hass.data.get(DOMAIN, {}).get(self._entry_id)
        dev_reg = dr.async_get(self.hass)
        old_device = dev_reg.async_get_device(identifiers={(DOMAIN, self._old_duid)})
        if coordinator is None or old_device is None:
            return self.async_abort(reason="device_gone")

        if user_input is not None:
            choice = user_input["action"]
            if choice == REMOVE:
                dev_reg.async_update_device(
                    old_device.id, remove_config_entry_id=self._entry_id
                )
                coordinator.forget_device(self._old_duid)
            elif choice in (coordinator.data or {}):
                if async_move_device(self.hass, coordinator, self._old_duid, choice):
                    entry = self.hass.config_entries.async_get_entry(self._entry_id)
                    async_reload_after_move(self.hass, entry, coordinator)
            return self.async_create_entry(data={})

        options = {
            duid: device_display_name(duid, data)
            for duid, data in (coordinator.data or {}).items()
        }
        options[REMOVE] = "Delete this device"
        name = old_device.name_by_user or old_device.name or self._old_duid
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({vol.Required("action", default=REMOVE): vol.In(options)}),
            description_placeholders={"name": name},
        )


async def async_create_fix_flow(
    hass: HomeAssistant,
    issue_id: str,
    data: dict[str, str | int | float | None] | None,
) -> RepairsFlow:
    """Create a fix flow for an issue."""
    if issue_id.startswith("device_removed_") and data:
        return DeviceRemovedRepairFlow(str(data["entry_id"]), str(data["old_duid"]))
    return ConfirmRepairFlow()
