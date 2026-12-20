"""
This module implements the Lutron communication of the Remote Two/3 integration driver.

"""

import logging
import os
import sys
from asyncio import AbstractEventLoop
from functools import partial
from typing import Any

from pylutron_caseta.smartbridge import Smartbridge
from ucapi import button, cover, light
from ucapi_framework import (
    BaseConfigManager,
    BaseIntegrationDriver,
    ButtonAttributes,
    CoverAttributes,
    ExternalClientDevice,
    LightAttributes,
)

from const import LutronConfig, LutronCoverInfo, LutronLightInfo, LutronSceneInfo

_LOG = logging.getLogger(__name__)


class SmartHub(ExternalClientDevice):
    """Representing a Lutron Smart Hub Device."""

    def __init__(
        self,
        device_config: LutronConfig,
        loop: AbstractEventLoop | None = None,
        config_manager: BaseConfigManager[LutronConfig] | None = None,
        driver: BaseIntegrationDriver | None = None,
    ) -> None:
        """Create instance."""
        super().__init__(
            device_config,
            loop=loop,
            watchdog_interval=30,
            reconnect_delay=5,
            max_reconnect_attempts=0,  # Infinite retries
            config_manager=config_manager,
            driver=driver,
        )

        self._lutron_smart_hub: Smartbridge | None = None
        self._lights: list[LutronLightInfo] = []
        self._covers: list[LutronCoverInfo] = []
        self._scenes: list[LutronSceneInfo] = []
        self._scene: LutronSceneInfo | None = None

        # Store device state indexed by device_id (not entity_id)
        self._light_states: dict[str, LightAttributes] = {}
        self._cover_states: dict[str, CoverAttributes] = {}
        self._button_states: dict[str, ButtonAttributes] = {}

    @property
    def device_config(self) -> LutronConfig:
        """Return the device configuration."""
        return self._device_config

    @property
    def identifier(self) -> str:
        """Return the device identifier."""
        return self.device_config.identifier

    @property
    def log_id(self) -> str:
        """Return a log identifier."""
        return self.device_config.identifier

    @property
    def name(self) -> str:
        """Return the device name."""
        return self.device_config.name

    @property
    def address(self) -> str | None:
        """Return the optional device address."""
        return self.device_config.address

    @property
    def state(self) -> str:
        """Return the device state."""
        return "ON" if self.is_connected else "OFF"

    @property
    def attributes(self) -> dict[str, Any]:
        """Return the device attributes."""
        return {
            "STATE": self.state,
        }

    @property
    def lights(self) -> list[LutronLightInfo]:
        """Return the list of light entities."""
        return self._lights

    @property
    def covers(self) -> list[LutronCoverInfo]:
        """Return the list of cover entities."""
        return self._covers

    @property
    def scenes(self) -> list[LutronSceneInfo]:
        """Return the list of scene entities."""
        return self._scenes

    @property
    def scene(self) -> str | None:
        """Return the current scene."""
        return self._scene.name if self._scene else None

    async def create_client(self) -> Smartbridge:
        """Create the Smartbridge client instance."""
        # Ensure certificate files exist and get their paths
        key_path, cert_path, ca_cert_path = self._ensure_certificate_files()

        return Smartbridge.create_tls(
            self._device_config.address,
            key_path,
            cert_path,
            ca_cert_path,
        )

    async def connect_client(self) -> None:
        """Connect and populate required entity data before framework readiness."""
        self._lutron_smart_hub = self._client
        await self._lutron_smart_hub.connect()
        if not self.check_client_connected():
            raise ConnectionError("Smartbridge initialization completed without a live connection")
        _LOG.info("[%s] Connected to Lutron device", self.log_id)

        # Populate lights, covers, and scenes after connection
        self._lights = self.get_lights()
        self._covers = self.get_covers()
        self._scenes = self.get_scenes()

        # Initialize state for each light device
        for light_info in self._lights:
            self._light_states[light_info.device_id] = LightAttributes(
                STATE=light.States.ON if light_info.current_state > 0 else light.States.OFF,
                BRIGHTNESS=int(light_info.current_state * 255 / 100),
            )
            # Subscribe to light updates
            self._lutron_smart_hub.add_subscriber(
                light_info.device_id, partial(self._update_lights, self._lutron_smart_hub)
            )

        # Initialize state for each cover device
        for cover_info in self._covers:
            state = cover.States.OPEN if cover_info.current_state >= 5 else cover.States.CLOSED
            self._cover_states[cover_info.device_id] = CoverAttributes(
                STATE=state,
                POSITION=cover_info.current_state,
            )

        # Initialize state for each scene/button
        for scene_info in self._scenes:
            self._button_states[scene_info.scene_id] = ButtonAttributes(
                STATE=button.States.AVAILABLE,
            )

        self.push_update()

    async def disconnect_client(self) -> None:
        """Close the framework-owned client, including partially initialized clients."""
        client = self._client
        # Stop commands/callbacks from using the client while it is closing, even
        # if the library raises from close(). The framework clears _client.
        self._lutron_smart_hub = None
        if client is not None:
            await client.close()

    async def cleanup_resources(self) -> None:
        """Discard cached state after failed startup or full disconnection."""
        self._lights.clear()
        self._covers.clear()
        self._scenes.clear()
        self._scene = None
        self._light_states.clear()
        self._cover_states.clear()
        self._button_states.clear()

    def check_client_connected(self) -> bool:
        """Check if the Smartbridge client is connected."""
        return self._lutron_smart_hub is not None and self._lutron_smart_hub.logged_in

    def get_light_state(self, device_id: str) -> LightAttributes | None:
        """Get light state by Lutron device_id."""
        return self._light_states.get(device_id)

    def get_cover_state(self, device_id: str) -> CoverAttributes | None:
        """Get cover state by Lutron device_id."""
        return self._cover_states.get(device_id)

    def get_button_state(self, scene_id: str) -> ButtonAttributes | None:
        """Get button state by scene_id."""
        return self._button_states.get(scene_id)

    def _update_lights(self, client: Smartbridge) -> None:
        """Update light states from Lutron hub and notify subscribed entities."""
        # Library workers may deliver queued callbacks after close() returns.
        if self._lutron_smart_hub is not client:
            return
        try:
            self._lights = self.get_lights()

            changed = False
            for entity in self._lights:
                old_state = self._light_states.get(entity.device_id)
                new_state = LightAttributes(
                    STATE=light.States.ON if entity.current_state > 0 else light.States.OFF,
                    BRIGHTNESS=int(entity.current_state * 255 / 100),
                )
                if old_state != new_state:
                    self._light_states[entity.device_id] = new_state
                    changed = True

            if changed:
                self.push_update()

        except Exception:  # pylint: disable=broad-exception-caught
            _LOG.exception("[%s] Light update error", self.log_id)

    def get_lights(self) -> list[LutronLightInfo]:
        """Return the list of light entities."""
        if not self._lutron_smart_hub:
            return []
        lights = self._lutron_smart_hub.get_devices_by_domain("light")
        switches = self._lutron_smart_hub.get_devices_by_domain("switch")
        light_list = []
        for entity in lights:
            light_list.append(
                LutronLightInfo(
                    device_id=entity.get("device_id", ""),
                    current_state=entity.get("current_state", 0),
                    type=entity.get("type", ""),
                    name=entity.get("name", ""),
                    model=entity.get("model", ""),
                )
            )
        # Merge switches into light list
        for entity in switches:
            light_list.append(
                LutronLightInfo(
                    device_id=entity.get("device_id", ""),
                    current_state=entity.get("current_state", 0),
                    type=entity.get("type", ""),
                    name=entity.get("name", ""),
                    model=entity.get("model", ""),
                )
            )
        return light_list

    def get_covers(self) -> list[LutronCoverInfo]:
        """Return the list of cover entities."""
        if not self._lutron_smart_hub:
            return []
        covers = self._lutron_smart_hub.get_devices_by_domain("cover")
        cover_list = []
        for entity in covers:
            cover_list.append(
                LutronCoverInfo(
                    device_id=entity.get("device_id", ""),
                    current_state=entity.get("current_state", 0),
                    type=entity.get("type", ""),
                    name=entity.get("name", ""),
                    model=entity.get("model", ""),
                )
            )
        return cover_list

    def get_scenes(self) -> list[LutronSceneInfo]:
        """Return the list of scene entities."""
        if not self._lutron_smart_hub:
            return []
        scenes = self._lutron_smart_hub.get_scenes()
        scene_list = []
        for scene in scenes.values():
            scene_list.append(
                LutronSceneInfo(
                    scene_id=scene.get("scene_id", ""),
                    name=scene.get("name", ""),
                )
            )
        return scene_list

    async def activate_scene(self, scene_id: str) -> None:
        """Activate a scene."""
        # Commands can outlive disconnect. Capture the owner and only publish
        # their result while it is still current (the same rule applies below).
        client = self._lutron_smart_hub
        if client is None:
            _LOG.error("[%s] Not connected", self.log_id)
            return
        scene: LutronSceneInfo | None = next((s for s in self.scenes if s.scene_id == scene_id), None)
        if scene is None:
            _LOG.error("[%s] Scene %s not found", self.log_id, scene_id)
            return
        try:
            await client.activate_scene(scene.scene_id)
            if self._lutron_smart_hub is not client:
                return
            self._scene = scene
        except Exception as err:  # pylint: disable=broad-exception-caught
            _LOG.error("[%s] Error activating scene %s: %s", self.log_id, scene.name, err)

    async def turn_on_light(self, light_id: str, brightness: int | None = None) -> None:
        """Turn on a light with a specific brightness."""
        client = self._lutron_smart_hub
        if client is None:
            _LOG.error("[%s] Not connected", self.log_id)
            return
        try:
            if brightness is not None:
                await client.set_value(light_id, brightness)
            else:
                await client.turn_on(light_id)

            # Convert Lutron brightness (0-100) back to ucapi (0-255)
            ucapi_brightness = int(brightness * 255 / 100) if brightness is not None else 255
            if self._lutron_smart_hub is not client:
                return
            self._light_states[light_id] = LightAttributes(
                STATE=light.States.ON,
                BRIGHTNESS=ucapi_brightness,
            )
            self.push_update()
        except Exception as err:  # pylint: disable=broad-exception-caught
            _LOG.error("[%s] Error turning on light %s: %s", self.log_id, light_id, err)

    async def turn_off_light(self, light_id: str) -> None:
        """Turn off a light."""
        client = self._lutron_smart_hub
        if client is None:
            _LOG.error("[%s] Not connected", self.log_id)
            return
        try:
            await client.turn_off(light_id)

            if self._lutron_smart_hub is not client:
                return
            self._light_states[light_id] = LightAttributes(
                STATE=light.States.OFF,
                BRIGHTNESS=0,
            )
            self.push_update()
        except Exception as err:  # pylint: disable=broad-exception-caught
            _LOG.error("[%s] Error turning off light %s: %s", self.log_id, light_id, err)

    async def open_cover(self, cover_id: str) -> None:
        """Open a cover."""
        client = self._lutron_smart_hub
        if client is None:
            _LOG.error("[%s] Not connected", self.log_id)
            return
        try:
            await client.set_value(cover_id, 100)

            if self._lutron_smart_hub is not client:
                return
            self._cover_states[cover_id] = CoverAttributes(
                STATE=cover.States.OPEN,
                POSITION=100,
            )
            self.push_update()
        except Exception as err:  # pylint: disable=broad-exception-caught
            _LOG.error("[%s] Error opening cover %s: %s", self.log_id, cover_id, err)

    async def close_cover(self, cover_id: str) -> None:
        """Close a cover."""
        client = self._lutron_smart_hub
        if client is None:
            _LOG.error("[%s] Not connected", self.log_id)
            return
        try:
            await client.set_value(cover_id, 0)

            if self._lutron_smart_hub is not client:
                return
            self._cover_states[cover_id] = CoverAttributes(
                STATE=cover.States.CLOSED,
                POSITION=0,
            )
            self.push_update()
        except Exception as err:  # pylint: disable=broad-exception-caught
            _LOG.error("[%s] Error closing cover %s: %s", self.log_id, cover_id, err)

    async def stop_cover(self, cover_id: str) -> None:
        """Stop a cover."""
        client = self._lutron_smart_hub
        if client is None:
            _LOG.error("[%s] Not connected", self.log_id)
            return
        try:
            await client.stop_cover(cover_id)
        except Exception as err:  # pylint: disable=broad-exception-caught
            _LOG.error("[%s] Error stopping cover %s: %s", self.log_id, cover_id, err)

    async def set_cover_position(self, cover_id: str, position: int) -> None:
        """Set cover position (0-100)."""
        client = self._lutron_smart_hub
        if client is None:
            _LOG.error("[%s] Not connected", self.log_id)
            return
        try:
            await client.set_value(cover_id, position)

            if self._lutron_smart_hub is not client:
                return
            state = cover.States.OPEN if position >= 5 else cover.States.CLOSED
            self._cover_states[cover_id] = CoverAttributes(
                STATE=state,
                POSITION=position,
            )
            self.push_update()
        except Exception as err:  # pylint: disable=broad-exception-caught
            _LOG.error("[%s] Error setting cover %s position: %s", self.log_id, cover_id, err)

    async def toggle_light(self, light_id: str) -> None:
        """Toggle a light."""
        client = self._lutron_smart_hub
        if client is None:
            _LOG.error("[%s] Not connected", self.log_id)
            return
        try:
            is_on = client.is_on(light_id)
            if is_on:
                await client.turn_off(light_id)
            else:
                await client.turn_on(light_id)

            if self._lutron_smart_hub is not client:
                return
            self._light_states[light_id] = LightAttributes(
                STATE=light.States.ON if not is_on else light.States.OFF,
                BRIGHTNESS=255 if not is_on else 0,
            )
            self.push_update()
        except Exception as err:  # pylint: disable=broad-exception-caught
            _LOG.error("[%s] Error toggling light %s: %s", self.log_id, light_id, err)

    def _ensure_certificate_files(self) -> tuple[str, str, str]:
        """
        Ensure certificate files exist in the data directory.

        Writes certificates from config to files if they don't exist or if force_write is True.
        Returns the paths to the certificate files.

        :return: Tuple of (key_path, cert_path, ca_cert_path)
        """
        # Determine data path - write access on remote is limited to data directory
        if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            data_path = os.environ["UC_DATA_HOME"]
        else:
            data_path = "./data"

        # Create data directory if it doesn't exist
        os.makedirs(data_path, exist_ok=True)

        # Certificate file paths
        key_path = os.path.join(data_path, "caseta.key")
        cert_path = os.path.join(data_path, "caseta.crt")
        ca_cert_path = os.path.join(data_path, "caseta-bridge.crt")

        # Check if any certificate files are missing
        if not os.path.exists(key_path) or not os.path.exists(cert_path) or not os.path.exists(ca_cert_path):
            _LOG.debug("[%s] Certificate files missing, creating from config", self.log_id)

            with open(key_path, "w", encoding="utf-8") as key_file:
                key_file.write(self._device_config.key)

            with open(cert_path, "w", encoding="utf-8") as cert_file:
                cert_file.write(self._device_config.cert)

            with open(ca_cert_path, "w", encoding="utf-8") as ca_cert_file:
                ca_cert_file.write(self._device_config.ca_cert)

        return key_path, cert_path, ca_cert_path
