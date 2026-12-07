"""Exercise the pinned Smartbridge dependency without contacting a hub."""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from ucapi import cover, light

from bridge import SmartHub
from const import LutronConfig


@pytest.fixture
def hub():
    loop = asyncio.new_event_loop()
    device = SmartHub(LutronConfig("hub", "192.0.2.1", "Test Hub", "Caseta"), loop=loop)
    yield device
    loop.close()


def test_device_lists_preserve_lights_switches_covers_and_scenes(hub):
    client = Mock()
    client.get_devices_by_domain.side_effect = lambda domain: {
        "light": [{"device_id": "2", "current_state": 50, "type": "dimmer", "name": "Desk"}],
        "switch": [{"device_id": "3", "current_state": 100, "type": "claro", "name": "Porch"}],
        "cover": [{"device_id": "4", "current_state": 70, "name": "Shade"}],
    }[domain]
    client.get_scenes.return_value = {"5": {"scene_id": "5", "name": "Evening"}}
    hub._lutron_smart_hub = client

    assert [(item.device_id, item.current_state) for item in hub.get_lights()] == [("2", 50), ("3", 100)]
    assert hub.get_covers()[0].device_id == "4"
    assert hub.get_scenes()[0].name == "Evening"


def test_commands_update_cached_state(hub):
    client = Mock(set_value=AsyncMock(), turn_off=AsyncMock())
    hub._lutron_smart_hub = client
    hub.push_update = Mock()

    asyncio.run(hub.turn_on_light("2", brightness=50))
    client.set_value.assert_awaited_once_with("2", 50)
    assert hub.get_light_state("2").BRIGHTNESS == 127
    assert hub.get_light_state("2").STATE == light.States.ON

    asyncio.run(hub.turn_off_light("2"))
    client.turn_off.assert_awaited_once_with("2")
    assert hub.get_light_state("2").STATE == light.States.OFF

    asyncio.run(hub.set_cover_position("4", 70))
    client.set_value.assert_awaited_with("4", 70)
    assert hub.get_cover_state("4").POSITION == 70
    assert hub.get_cover_state("4").STATE == cover.States.OPEN


def test_certificate_files_use_configured_contents(hub, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    hub.device_config.key = "test key"
    hub.device_config.cert = "test certificate"
    hub.device_config.ca_cert = "test CA"

    paths = hub._ensure_certificate_files()
    assert [Path(path).read_text() for path in paths] == ["test key", "test certificate", "test CA"]
    assert hub._ensure_certificate_files() == paths
