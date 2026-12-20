"""Offline reproducers for lifecycle gaps in pylutron-caseta 0.30.1.

Keep these strict expected failures until the dependency supplies the guarantees.
Only transport/login boundaries are mocked; monitor, health and close are real.
"""

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest
from pylutron_caseta.smartbridge import Smartbridge


@pytest.mark.parametrize("contract", ["health_during_reconnect", "await_worker_shutdown"])
@pytest.mark.xfail(
    strict=True, raises=AssertionError, reason="pylutron-caseta 0.30.1 lifecycle gaps; see docs/lifecycle.md"
)
def test_smartbridge_lifecycle_contract(contract):
    async def scenario():
        lost, reconnecting = asyncio.Event(), asyncio.Event()
        leap = Mock(run=AsyncMock(side_effect=lost.wait))

        async def connect():
            return leap

        client = Smartbridge(connect, on_disconnect_callback=reconnecting.set)

        async def login():
            client._login_completed.set_result(None)

        client._login = AsyncMock(side_effect=login)
        client._ping = AsyncMock()
        try:
            await client.connect()
            assert client.logged_in
            if contract == "health_during_reconnect":
                lost.set()
                await asyncio.wait_for(reconnecting.wait(), timeout=1)
                assert not client.logged_in
            else:
                await client.close()
                assert client._monitor_task.done()
        finally:
            await client.close()
            # The test owns cleanup of the library workers for this reproducer.
            await asyncio.gather(
                *(task for task in (client._monitor_task, client._login_task, client._ping_task) if task is not None),
                return_exceptions=True,
            )

    asyncio.run(scenario())
