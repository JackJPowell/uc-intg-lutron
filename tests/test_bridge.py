"""Exercise the pinned Smartbridge dependency without contacting a hub."""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from ucapi import cover, light
from ucapi_framework import DeviceEvents

from bridge import SmartHub
from const import LutronConfig, LutronLightInfo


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


def make_client():
    """Mock the library boundary while exercising the real framework lifecycle."""
    return Mock(
        connect=AsyncMock(),
        close=AsyncMock(),
        logged_in=True,
        get_devices_by_domain=Mock(return_value=[]),
        get_scenes=Mock(return_value={}),
    )


def test_concurrent_connect_waits_for_entity_initialization(hub):
    async def scenario():
        started, release = asyncio.Event(), asyncio.Event()
        client = make_client()

        async def connect():
            started.set()
            await release.wait()

        client.connect.side_effect = connect
        client.get_devices_by_domain.side_effect = lambda domain: (
            [{"device_id": "2", "current_state": 50}] if domain == "light" else []
        )
        hub.create_client = AsyncMock(return_value=client)
        hub.push_update = Mock()
        ready = []
        hub.events.on(DeviceEvents.CONNECTED, lambda _: ready.append(hub.get_light_state("2")))
        first = asyncio.create_task(hub.connect())
        await started.wait()
        second = asyncio.create_task(hub.connect())
        assert not hub.is_connected
        assert ready == []
        release.set()
        assert await asyncio.gather(first, second) == [True, True]
        assert ready[0].BRIGHTNESS == 127
        assert len(ready) == 1
        hub.create_client.assert_awaited_once()
        client.connect.assert_awaited_once()
        assert await hub.connect() is True
        hub.create_client.assert_awaited_once()
        await hub.disconnect()
        client.close.assert_awaited_once()
        assert not hub.is_connected
        assert hub.get_light_state("2") is None
        assert hub.lights == []

    asyncio.run(scenario())


def test_failed_initialization_cleans_client_and_partial_state(hub):
    async def scenario():
        client = make_client()
        client.get_devices_by_domain.side_effect = RuntimeError("discovery failed")
        hub.create_client = AsyncMock(return_value=client)
        # Disable automatic retry so this test observes just the failed attempt.
        hub._enable_watchdog = False
        hub._lights = [LutronLightInfo("stale", 100, "dimmer", "Old", "")]
        ready = Mock()
        hub.events.on(DeviceEvents.CONNECTED, ready)
        assert await hub.connect() is False
        ready.assert_not_called()
        client.close.assert_awaited_once()
        assert hub._client is None
        assert hub._lutron_smart_hub is None
        assert hub.lights == []
        assert not hub.is_connected

    asyncio.run(scenario())


def test_cancelled_connect_propagates_and_closes_client(hub):
    async def scenario():
        started = asyncio.Event()
        client = make_client()

        async def connect():
            started.set()
            await asyncio.Event().wait()

        client.connect.side_effect = connect
        hub.create_client = AsyncMock(return_value=client)
        task = asyncio.create_task(hub.connect())
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        client.close.assert_awaited_once()
        assert hub._lutron_smart_hub is None
        assert not hub.is_connected
        await hub.disconnect()
        client.close.assert_awaited_once()

    asyncio.run(scenario())


def test_disconnect_during_startup_serializes_reconnect_after_cleanup(hub):
    async def scenario():
        started, closing, release_close = asyncio.Event(), asyncio.Event(), asyncio.Event()
        first_client, next_client = make_client(), make_client()

        async def connect():
            started.set()
            await asyncio.Event().wait()

        async def close():
            closing.set()
            await release_close.wait()

        first_client.connect.side_effect = connect
        first_client.close.side_effect = close
        hub.create_client = AsyncMock(side_effect=[first_client, next_client])
        hub.push_update = Mock()
        startup = asyncio.create_task(hub.connect())
        await started.wait()
        disconnect = asyncio.create_task(hub.disconnect())
        await closing.wait()
        assert hub._lutron_smart_hub is None
        reconnect_started = asyncio.Event()

        async def reconnect():
            reconnect_started.set()
            return await hub.connect()

        reconnect_task = asyncio.create_task(reconnect())
        await reconnect_started.wait()
        assert hub.create_client.await_count == 1
        assert not reconnect_task.done()
        release_close.set()
        await disconnect
        with pytest.raises(asyncio.CancelledError):
            await startup
        assert await reconnect_task is True
        assert hub._lutron_smart_hub is next_client
        first_client.close.assert_awaited_once()
        await hub.disconnect()
        next_client.close.assert_awaited_once()

    asyncio.run(scenario())


def test_disconnect_closes_client_before_local_alias_exists(hub):
    async def scenario():
        client = make_client()
        hub._client = client
        await hub.disconnect()
        client.close.assert_awaited_once()
        assert hub._client is None

    asyncio.run(scenario())


def test_failed_close_still_clears_alias_and_cached_state(hub):
    async def scenario():
        client = make_client()
        client.close.side_effect = RuntimeError("close failed")
        hub._client = hub._lutron_smart_hub = client
        hub._lights = [LutronLightInfo("stale", 100, "dimmer", "Old", "")]
        await hub.disconnect()
        assert hub._client is None
        assert hub._lutron_smart_hub is None
        assert not hub.check_client_connected()
        assert hub.lights == []

    asyncio.run(scenario())


def test_watchdog_recovers_after_library_reports_connection_loss(hub):
    async def scenario():
        first_client, next_client = make_client(), make_client()
        hub.create_client = AsyncMock(side_effect=[first_client, next_client])
        hub.push_update = Mock()
        recovered = asyncio.Event()

        def on_connected(_):
            if hub._lutron_smart_hub is first_client:
                # Lose transport as soon as initialization is announced, before
                # the watchdog's first health check.
                first_client.logged_in = False
            else:
                recovered.set()

        hub.events.on(DeviceEvents.CONNECTED, on_connected)
        # Zero retry delay, with events controlling progress rather than sleeps.
        hub._reconnect_delay = 0
        try:
            assert await hub.connect() is True
            assert not hub.is_connected
            await asyncio.wait_for(recovered.wait(), timeout=1)
            first_client.close.assert_awaited_once()
            next_client.connect.assert_awaited_once()
            assert hub.is_connected
        finally:
            await hub.disconnect()
        next_client.close.assert_awaited_once()

    asyncio.run(scenario())


def test_connect_without_library_readiness_fails_and_can_retry(hub):
    async def scenario():
        failed, healthy = make_client(), make_client()
        failed.logged_in = False
        hub.create_client = AsyncMock(side_effect=[failed, healthy])
        hub._enable_watchdog = False
        ready, errors = Mock(), Mock()
        hub.events.on(DeviceEvents.CONNECTED, ready)
        hub.events.on(DeviceEvents.ERROR, errors)
        assert await hub.connect() is False
        ready.assert_not_called()
        errors.assert_called_once()
        failed.close.assert_awaited_once()
        assert hub._client is None
        assert await hub.connect() is True
        ready.assert_called_once_with(hub.identifier)
        await hub.disconnect()
        healthy.close.assert_awaited_once()

    asyncio.run(scenario())


def test_retired_client_callback_cannot_publish_against_new_client(hub):
    async def scenario():
        old, new = make_client(), make_client()
        old.get_devices_by_domain.side_effect = lambda domain: (
            [{"device_id": "2", "current_state": 50}] if domain == "light" else []
        )
        hub.create_client = AsyncMock(side_effect=[old, new])
        hub.push_update = Mock()
        assert await hub.connect()
        callback = old.add_subscriber.call_args.args[1]
        await hub.disconnect()
        callback()
        assert await hub.connect()
        hub.push_update.reset_mock()
        new.get_devices_by_domain.reset_mock()
        callback()
        hub.push_update.assert_not_called()
        new.get_devices_by_domain.assert_not_called()
        await hub.disconnect()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "command,transport",
    [
        (lambda h: h.turn_on_light("2", 50), "set_value"),
        (lambda h: h.turn_on_light("2"), "turn_on"),
        (lambda h: h.turn_off_light("2"), "turn_off"),
        (lambda h: h.toggle_light("2"), "turn_off"),
        (lambda h: h.open_cover("4"), "set_value"),
        (lambda h: h.close_cover("4"), "set_value"),
        (lambda h: h.set_cover_position("4", 50), "set_value"),
        (lambda h: h.activate_scene("5"), "activate_scene"),
    ],
)
def test_inflight_command_cannot_repopulate_state_after_disconnect(hub, command, transport):
    async def scenario():
        started, release = asyncio.Event(), asyncio.Event()
        old, new = make_client(), make_client()
        old.get_scenes.return_value = {"5": {"scene_id": "5", "name": "Evening"}}

        async def request(*_):
            started.set()
            await release.wait()

        setattr(old, transport, AsyncMock(side_effect=request))
        hub.create_client = AsyncMock(side_effect=[old, new])
        hub.push_update = Mock()
        assert await hub.connect()
        pending = asyncio.create_task(command(hub))
        await started.wait()
        await hub.disconnect()
        assert await hub.connect()
        hub.push_update.reset_mock()
        release.set()
        await pending
        assert hub.get_light_state("2") is None
        assert hub.get_cover_state("4") is None
        assert hub.scene is None
        hub.push_update.assert_not_called()
        await hub.disconnect()

    asyncio.run(scenario())


def test_cancelled_disconnect_keeps_cleanup_running_and_reconnect_waits(hub):
    async def scenario():
        closing, release = asyncio.Event(), asyncio.Event()
        old, new = make_client(), make_client()

        async def close():
            closing.set()
            await release.wait()

        old.close.side_effect = close
        hub.create_client = AsyncMock(side_effect=[old, new])
        hub.push_update = Mock()
        assert await hub.connect()
        disconnect = asyncio.create_task(hub.disconnect())
        await closing.wait()
        disconnect.cancel()
        with pytest.raises(asyncio.CancelledError):
            await disconnect
        assert hub._lutron_smart_hub is None
        reconnecting = asyncio.Event()

        async def reconnect():
            reconnecting.set()
            return await hub.connect()

        reconnect_task = asyncio.create_task(reconnect())
        await reconnecting.wait()
        assert not reconnect_task.done()
        assert hub.create_client.await_count == 1
        release.set()
        assert await reconnect_task
        old.close.assert_awaited_once()
        await hub.disconnect()

    asyncio.run(scenario())
