"""API client for the BIQU Panda Branch Plus."""

import asyncio
import logging
import weakref
from collections.abc import Callable

import aiohttp
import async_timeout

_LOGGER = logging.getLogger(__name__)


class PandaBranchPlusAPI:
    """API client for the BIQU Panda Branch Plus."""

    def __init__(self, ip_address: str) -> None:
        """Initialize the API client."""
        self._base_url = f"ws://{ip_address}/ws"
        self._session = aiohttp.ClientSession()
        self._power_states = {}
        self._listeners = {}
        self._epoch = 0
        self._connection_task = None

        self.device = {}

    def __del__(self) -> None:
        """Clean up resources."""
        self.disconnect()

    def states(self) -> dict:
        """Return the current power states."""
        return self._power_states

    def get_power_state(self, port: str) -> bool | None:
        """Get the current power state for a given port."""
        state = self._power_states.get(port)
        return state.get("is_on") if state is not None else None

    async def set_power_state(self, port: str, is_on: bool) -> None:
        """Set the power state for a given port."""
        if self._ws is not None and (state := self._power_states.get(port)) is not None:
            await self._ws.send_json(
                {
                    state["control_type"]: {
                        "id": state["idx"],
                        "on": 1 if is_on else 0,
                    }
                }
            )

    def subscribe_to_state_changes(
        self, port: str, callback: Callable[[bool | None], None]
    ) -> None:
        """Subscribe to state changes for a given port."""
        if port not in self._listeners:
            self._listeners[port] = weakref.WeakSet()
        self._listeners[port].add(callback)

    async def connect(self) -> bool:
        """Connect to the device and start monitoring power states."""
        self.disconnect()
        initialized_future = asyncio.Future()
        self._connection_task = asyncio.create_task(
            self._monitor_power_states(initialized_future)
        )
        return await initialized_future

    def disconnect(self) -> None:
        """Disconnect from the device."""
        self._epoch += 1

    async def _monitor_power_states(
        self, initialized_future: asyncio.Future | None = None
    ) -> None:
        """Continuously monitor power states from the device."""
        backoff_delay = 1.0  # Start with 1 second
        max_backoff = 60.0  # Maximum 60 seconds
        epoch = self._epoch

        while epoch == self._epoch:
            try:
                async with self._session.ws_connect(self._base_url) as ws:
                    _LOGGER.info(
                        "Connected to BIQU Panda Branch Plus at %s", self._base_url
                    )
                    backoff_delay = 1.0  # Reset backoff on successful connection
                    self._ws = ws
                    while epoch == self._epoch:
                        try:
                            async with async_timeout.timeout(10):
                                msg = await ws.receive()
                                if msg.type == aiohttp.WSMsgType.TEXT:
                                    self._process_message(msg.json())

                                    if (
                                        initialized_future is not None
                                        and len(self._power_states) > 0
                                    ):
                                        initialized_future.set_result(True)
                                        initialized_future = None
                                elif msg.type == aiohttp.WSMsgType.ERROR:
                                    break
                        except TimeoutError:
                            continue
                    self._ws = None
            except (TimeoutError, aiohttp.ClientError, OSError) as e:
                _LOGGER.warning(
                    "Connection error while connecting to Panda Branch Plus at %s: %s",
                    self._base_url,
                    e,
                )

            self._devices_unavailable()

            if initialized_future is not None:
                initialized_future.set_result(False)
                initialized_future = None

            # Exponential backoff before reconnecting
            await asyncio.sleep(backoff_delay)
            backoff_delay = min(backoff_delay * 2, max_backoff)

    def _process_message(self, message: dict) -> None:
        """Process incoming WebSocket messages."""
        if (control := message.get("control")) is not None:
            if (mx24v := control.get("mx24v")) is not None:
                for state in mx24v:
                    self._update_power_state("mx24v", state)

            if (usb := control.get("usb")) is not None:
                for state in usb:
                    self._update_power_state("usb", state)

        if (sta := message.get("sta")) is not None and (
            hn := sta.get("hostname")
        ) is not None:
            self.device["hostname"] = hn

        if (settings := message.get("settings")) is not None and (
            fw_version := settings.get("fw_version")
        ) is not None:
            self.device["fw_version"] = fw_version

    def _update_power_state(self, control_type: str, state: dict) -> None:
        """Update the power state for a given port."""
        if (idx := state.get("id")) is not None and (
            is_on := state.get("on")
        ) is not None:
            port_id = f"{control_type}_{idx}"
            self._power_states[port_id] = {
                "is_on": is_on == 1,
                "control_type": control_type,
                "idx": idx,
            }
            self._notify_listeners(port_id)

    def _devices_unavailable(self) -> None:
        """Mark all devices as unavailable."""
        for port_id, state in self._power_states.items():
            state["is_on"] = None
            self._notify_listeners(port_id)

    def _notify_listeners(self, port_id: str) -> None:
        """Notify listeners of a state change for a given port."""
        if (listeners := self._listeners.get(port_id)) is not None:
            for callback in listeners:
                callback(self.get_power_state(port_id))
