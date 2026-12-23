"""Tests against the real API server with its made-up house."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import aclosing
from datetime import UTC, datetime, timedelta

import aiohttp
import pytest

from aioaris import (
    ArisApiError,
    ArisAuthError,
    ArisClient,
    ArisConnectionError,
    ArisReadOnlyTokenError,
    HotWaterMode,
    State,
    System,
    SystemMode,
    Update,
    Zone,
)

from .conftest import load
from .live_server import SOURCE_DIR, LiveServer, live_server

pytestmark = pytest.mark.skipif(not SOURCE_DIR, reason="ARIS_SOURCE_DIR is not set")


@pytest.fixture
def live_client(session: aiohttp.ClientSession, live: LiveServer) -> ArisClient:
    """Return a client that can control."""
    return ArisClient(session, live.host, live.control_token, port=live.port)


async def test_recording_is_current(live_client: ArisClient) -> None:
    """The server still answers what was recorded, apart from versions and times."""
    recorded = State.from_dict(load("state")[1]).to_dict()
    now = (await live_client.get_state()).to_dict()
    for state in (recorded, now):
        del state["system"]["version"]
        for fault in state["faults"]:
            del fault["since"]
    assert now == recorded


async def test_control(live_client: ArisClient) -> None:
    """Commands change the house, and say when they do not."""
    result = await live_client.update_zone("living", heat_setpoint_c=21)
    assert result.zone.heat_setpoint_c == 21
    result = await live_client.update_zone("living", cool_setpoint_c=25)
    assert result.ignored[0].reason == "inactive_direction"
    result = await live_client.update_zone("living", heat_setpoint_c=40)
    assert result.adjusted[0].reason == "out_of_range"
    assert not (await live_client.update_zone("living", enabled=False)).zone.enabled

    await live_client.set_mode(SystemMode.OFF)
    result = await live_client.update_zone("bath", heat_setpoint_c=20)
    assert result.ignored[0].reason == "system_off"
    assert (await live_client.get_system()).mode is SystemMode.OFF


async def test_hot_water(live_client: ArisClient) -> None:
    """Every hot water mode is accepted."""
    tank = "dhw_main"
    assert (
        await live_client.set_hot_water_target(tank, 52)
    ).hot_water.target_temp_c == 52
    boost = await live_client.boost_hot_water(tank, timedelta(minutes=90))
    assert boost.hot_water.mode is HotWaterMode.BOOST
    ready_by = (datetime.now(UTC) + timedelta(days=9)).replace(microsecond=0)
    vacation = await live_client.set_hot_water_vacation(tank, ready_by)
    assert vacation.hot_water.vacation_ready_by == ready_by
    assert (
        await live_client.set_hot_water_auto(tank)
    ).hot_water.mode is HotWaterMode.AUTO
    with pytest.raises(ArisApiError, match="between 25°C and 70°C"):
        await live_client.set_hot_water_target(tank, 90)


async def test_tokens(session: aiohttp.ClientSession, live: LiveServer) -> None:
    """A read token reads, and a wrong one does nothing."""
    reader = ArisClient(session, live.host, live.read_token, port=live.port)
    assert (await reader.get_system()).id == "TEST123"
    with pytest.raises(ArisReadOnlyTokenError):
        await reader.set_mode(SystemMode.COOL)
    async with aclosing(reader.updates()) as updates:
        assert isinstance(await anext(updates), State)

    stranger = ArisClient(session, live.host, "wrong", port=live.port)
    with pytest.raises(ArisAuthError):
        await stranger.get_state()
    with pytest.raises(ArisAuthError):
        await anext(stranger.updates())


async def _read_to_the_end(updates: AsyncGenerator[Update]) -> None:
    async for _ in updates:
        pass


async def test_updates(session: aiohttp.ClientSession) -> None:
    """Changes arrive, a restart raises, and the next connection starts over."""
    async with asyncio.timeout(90):
        async with live_server() as server:
            client = ArisClient(
                session, server.host, server.control_token, port=server.port
            )
            updates = client.updates()
            state = await anext(updates)
            assert isinstance(state, State)

            await client.set_mode(SystemMode.COOL)
            while state.system.mode is not SystemMode.COOL:
                update = await anext(updates)
                assert isinstance(update, System | Zone)
                state = state.apply(update)

        with pytest.raises(ArisConnectionError):
            await _read_to_the_end(updates)
        with pytest.raises(ArisConnectionError):
            await anext(client.updates())

        async with live_server(server.port), aclosing(client.updates()) as updates:
            assert isinstance(await anext(updates), State)
