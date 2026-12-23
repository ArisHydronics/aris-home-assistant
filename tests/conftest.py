"""Shared fixtures."""

import asyncio
from collections.abc import AsyncGenerator, Generator
import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

from aioaris import ArisConnectionError, State, Update
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.aris.const import DOMAIN
from homeassistant.const import CONF_API_TOKEN, CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant

RECORDED = Path(__file__).parents[1] / "library/tests/fixtures"

ADDRESS = {CONF_HOST: "192.0.2.10", CONF_PORT: 80}
DATA = {**ADDRESS, CONF_API_TOKEN: "test-control-token"}


def load(name: str) -> Any:
    """Return a body that the real API server answered with."""
    return json.loads((RECORDED / f"{name}.json").read_text())["body"]


class FakeUpdates:
    """Stands in for the WebSocket: a test pushes what it receives."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Start without anything received."""
        self._hass = hass
        self._queue: asyncio.Queue[Update | Exception] = asyncio.Queue()
        self.connections = 0

    async def push(self, *received: Update | Exception) -> None:
        """Receive updates or an error, and wait until that is dealt with."""
        for item in received:
            self._queue.put_nowait(item)
        for _ in range(20):
            await asyncio.sleep(0)
        await self._hass.async_block_till_done()

    async def __call__(self) -> AsyncGenerator[Update]:
        """Yield what is pushed."""
        self.connections += 1
        while True:
            received = await self._queue.get()
            if isinstance(received, Exception):
                raise received
            yield received


@pytest.fixture
def state() -> State:
    """Return the house as the real API server describes it."""
    return State.from_dict(load("state"))


@pytest.fixture
def updates(hass: HomeAssistant) -> FakeUpdates:
    """Return the WebSocket of `client`."""
    return FakeUpdates(hass)


@pytest.fixture
def client(state: State, updates: FakeUpdates) -> Generator[AsyncMock]:
    """Replace the client. `client.class_mock` is called to make one."""
    with (
        patch("custom_components.aris.ArisClient", autospec=True) as class_mock,
        patch("custom_components.aris.config_flow.ArisClient", new=class_mock),
    ):
        client = class_mock.return_value
        client.class_mock = class_mock
        client.get_state.return_value = state
        client.get_system.return_value = state.system
        client.updates = updates
        yield client


@pytest.fixture
def entry(hass: HomeAssistant) -> MockConfigEntry:
    """Return an entry that is not set up yet."""
    entry = MockConfigEntry(
        domain=DOMAIN, title="Test House", unique_id="TEST123", data=DATA
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
async def setup(
    hass: HomeAssistant, client: AsyncMock, entry: MockConfigEntry
) -> MockConfigEntry:
    """Set up the integration."""
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


@pytest.fixture
def no_wait() -> Generator[list[float]]:
    """Connect again at once, and return how long it would have waited."""
    waited: list[float] = []
    sleep = asyncio.sleep

    async def record(seconds: float) -> None:
        waited.append(seconds)
        await sleep(0)

    with (
        patch("custom_components.aris.coordinator.uniform", return_value=1),
        patch("custom_components.aris.coordinator.asyncio", wraps=asyncio) as module,
    ):
        module.sleep = record
        yield waited


DROPPED = ArisConnectionError("The connection closed (1001)")
