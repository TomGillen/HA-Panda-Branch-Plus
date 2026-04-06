"""Switch platform for Panda Branch Plus integration in Home Assistant."""

import logging
from typing import TYPE_CHECKING, Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN

if TYPE_CHECKING:
    from .websocket_api import PandaBranchPlusAPI

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Set up switch platform for Panda Branch Plus."""
    api: PandaBranchPlusAPI = hass.data[DOMAIN][entry.entry_id]

    async_add_entities(
        PowerSwitch(switch_id, api, entry, hass) for switch_id in api.states()
    )


class PowerSwitch(SwitchEntity):
    """A power switch entity for a specific port on the BIQU Panda Branch Plus."""

    class StateUpdateListener:
        """Helper class to manage state update listeners for a specific port."""

        def __init__(self, switch: Any) -> None:
            """Initialize the listener."""
            self._switch = switch

        def __call__(self, is_on: bool | None) -> None:
            """Handle state updates."""
            self._switch._update_state(is_on)  # noqa: SLF001

    def __init__(
        self, port_id: str, api: Any, entry: ConfigEntry, hass: HomeAssistant
    ) -> None:
        """Initialize the switch."""
        self._api = api
        self._entry = entry
        self._hass = hass
        self._port_id = port_id

        state = self._api.states()[port_id]

        _LOGGER.debug(
            "Initializing PowerSwitch for port %s with initial state: %s",
            port_id,
            state,
        )

        self._attr_is_on = state["is_on"]
        self._device_id = f"pandabranchplus_{self._entry.data['ip_address']}"
        self._attr_has_entity_name = True
        self._attr_name = f"{state['control_type']} {state['idx']}"
        self._attr_entity_category = EntityCategory.CONFIG
        self._attr_unique_id = f"{self._device_id}_{port_id}"
        self._attr_should_poll = False

        self._state_listener = self.StateUpdateListener(self)
        self._api.subscribe_to_state_changes(port_id, self._state_listener)

    @property
    def available(self) -> bool:
        """Return True if the device is available."""
        return self._api.get_power_state(self._port_id) is not None

    @property
    def device_info(self) -> dict:
        """Return device information for grouping in the UI."""
        return {
            "identifiers": {(DOMAIN, self._device_id)},
            "name": self._api.device.get("hostname", "PandaBranchPlus"),
            "manufacturer": "BIQU",
            "model": "Panda Branch Plus",
            "sw_version": self._api.device.get("fw_version"),
        }

    async def async_turn_on(self) -> None:
        """Turn on the power switch."""
        await self._api.set_power_state(self._port_id, is_on=True)

    async def async_turn_off(self) -> None:
        """Turn off the power switch."""
        await self._api.set_power_state(self._port_id, is_on=False)

    def _update_state(self, is_on: bool | None) -> None:
        """Update the switch state."""
        self._attr_is_on = is_on
        self.schedule_update_ha_state()
