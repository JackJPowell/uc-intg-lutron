"""Verify process cancellation and failed startup release framework resources."""

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

import driver


@pytest.mark.parametrize("startup_failure", [False, True])
def test_main_shuts_down_driver(startup_failure, monkeypatch):
    async def scenario():
        initialized = asyncio.Event()

        async def init(*_):
            initialized.set()
            if startup_failure:
                raise RuntimeError("API startup failed")

        async def run():
            await asyncio.Event().wait()

        integration = Mock(
            api=Mock(config_dir_path="/unused", init=AsyncMock(side_effect=init)),
            register_all_device_instances=AsyncMock(),
            run=AsyncMock(side_effect=run),
            shutdown=AsyncMock(),
        )
        monkeypatch.setattr(driver, "BaseIntegrationDriver", Mock(return_value=integration))
        monkeypatch.setattr(driver, "BaseConfigManager", Mock())
        monkeypatch.setattr(driver, "get_config_path", Mock(return_value="/unused"))
        monkeypatch.setattr(driver, "LutronDiscovery", Mock())
        monkeypatch.setattr(driver, "LutronSetupFlow", Mock())
        task = asyncio.create_task(driver.main())
        await initialized.wait()
        if startup_failure:
            with pytest.raises(RuntimeError, match="API startup failed"):
                await task
        else:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        integration.shutdown.assert_awaited_once()

    asyncio.run(asyncio.wait_for(scenario(), timeout=3))


@pytest.mark.parametrize(
    "suspend,resume", [("on_r2_enter_standby", "on_r2_exit_standby"), ("on_r2_disconnect_cmd", "on_r2_connect_cmd")]
)
@pytest.mark.parametrize("cleanup", ["unsubscribe", "remove"])
def test_real_driver_preserves_subscriptions_and_joins_wake_connect(suspend, resume, cleanup, monkeypatch, tmp_path):
    from ucapi import Events, light
    from ucapi_framework import BaseConfigManager, BaseIntegrationDriver

    from bridge import SmartHub
    from const import LutronConfig
    from light import LutronLight

    async def scenario():
        integration = BaseIntegrationDriver(
            SmartHub,
            [lambda cfg, dev: [LutronLight(cfg, item, dev) for item in dev.lights]],
            require_connection_before_registry=True,
        )
        config = LutronConfig("hub", "192.0.2.1", "Test Hub", "Caseta")
        integration.config_manager = BaseConfigManager(str(tmp_path), config_class=LutronConfig)
        integration.config_manager.add_or_update(config)
        started, release = asyncio.Event(), asyncio.Event()

        def client():
            return Mock(
                connect=AsyncMock(),
                close=AsyncMock(),
                logged_in=True,
                get_devices_by_domain=Mock(
                    side_effect=lambda domain: (
                        [{"device_id": "2", "current_state": 50, "name": "Desk"}] if domain == "light" else []
                    )
                ),
                get_scenes=Mock(return_value={}),
            )

        first, second = client(), client()

        async def connect():
            started.set()
            await release.wait()

        second.connect.side_effect = connect
        create = AsyncMock(side_effect=[first, second])
        monkeypatch.setattr(SmartHub, "create_client", create)
        eid = "light.hub.2"
        try:
            await integration.register_all_device_instances()
            hub = integration.get_device("hub")
            # Exercise the callbacks actually registered with ucapi, including
            # per-client intent. Losing one client must preserve the other.
            subscribe_event = integration.api._events.listeners(Events.SUBSCRIBE_ENTITIES)[0]
            first_remote, second_remote = object(), object()
            await subscribe_event([eid], websocket=first_remote)
            await subscribe_event([eid], websocket=second_remote)
            integration.api._events.emit(Events.CLIENT_DISCONNECTED, websocket=first_remote)
            entity = integration.api.configured_entities.get(eid)
            assert entity is not None
            await entity.sync_state()
            assert entity.attributes[light.Attributes.BRIGHTNESS] == 127
            await getattr(integration, suspend)()
            first.close.assert_awaited_once()
            assert not hub.is_connected
            assert integration.api.available_entities.get(eid) is entity
            assert integration.api.configured_entities.get(eid) is entity
            # Requests during standby are retained, and a withdrawn sibling is
            # not recreated when wake and subscribe race each other.
            await integration.on_subscribe_entities([eid, "light.hub.99"])
            await integration.on_unsubscribe_entities(["light.hub.99"])
            await getattr(integration, resume)()
            await started.wait()
            subscribe = asyncio.create_task(integration.on_subscribe_entities([eid]))
            release.set()
            await subscribe
            assert create.await_count == 2
            second.connect.assert_awaited_once()
            assert hub.is_connected
            resumed = integration.api.configured_entities.get(eid)
            assert resumed.id == entity.id
            assert resumed.name == entity.name
            assert resumed.features == entity.features
            await resumed.sync_state()
            assert resumed.attributes[light.Attributes.BRIGHTNESS] == 127
            assert integration.api.configured_entities.get("light.hub.99") is None
            if cleanup == "unsubscribe":
                # Match ucapi: it removes configured entities before unsubscribe.
                integration.api.configured_entities.remove(eid)
                unsubscribe_event = integration.api._events.listeners(Events.UNSUBSCRIBE_ENTITIES)[0]
                await unsubscribe_event([eid], websocket=second_remote)
            else:
                integration.on_device_removed(config)
                await integration.shutdown()
                assert integration.api.available_entities.get(eid) is None
                assert integration.api.configured_entities.get(eid) is None
            assert integration.get_device("hub") is None
            second.close.assert_awaited_once()
        finally:
            release.set()
            await integration.shutdown()

    asyncio.run(asyncio.wait_for(scenario(), timeout=3))
