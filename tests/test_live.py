"""The whole integration against the real API server with its made-up house."""

import asyncio
from collections.abc import Callable
from datetime import timedelta
from unittest.mock import patch

from aioaris import ArisClient, SystemMode
import pytest
from pytest_homeassistant.common import async_capture_events

from custom_components.aris.const import DOMAIN
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import (
    CONF_API_TOKEN,
    CONF_HOST,
    CONF_PORT,
    EVENT_STATE_CHANGED,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from library.tests.live_server import SOURCE_DIR, live_server

pytestmark = [
    pytest.mark.skipif(not SOURCE_DIR, reason="ARIS_SOURCE_DIR is not set"),
    pytest.mark.usefixtures("socket_enabled"),
]

ROOM = "climate.living_room"
MODE = "select.test_house_mode"


async def _until(is_so: Callable[[], bool]) -> None:
    async with asyncio.timeout(30):
        while not is_so():
            await asyncio.sleep(0.05)


async def _connect(hass: HomeAssistant, port: int, token: str) -> None:
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"],
        {CONF_HOST: "127.0.0.1", CONF_PORT: port, CONF_API_TOKEN: token},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()


async def _select(hass: HomeAssistant, option: str) -> None:
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": MODE, "option": option},
        blocking=True,
    )


async def test_control_restart_and_recovery(hass: HomeAssistant) -> None:
    """Set up, control, lose the system, and get it back."""

    def shows(entity_id: str, state: str) -> Callable[[], bool]:
        return lambda: hass.states.is_state(entity_id, state)

    async with live_server() as server:
        await _connect(hass, server.port, server.control_token)
        assert hass.states.is_state(ROOM, "heat")
        await _select(hass, "cool")
        assert hass.states.is_state(ROOM, "cool")
        await hass.services.async_call(
            "climate",
            "set_temperature",
            {"entity_id": ROOM, "temperature": 25},
            blocking=True,
        )
        room = hass.states.get(ROOM)
        assert room
        assert room.attributes["temperature"] == 25
        await hass.services.async_call(
            "water_heater",
            "set_operation_mode",
            {"entity_id": "water_heater.hot_water", "operation_mode": "boost"},
            blocking=True,
        )
        assert hass.states.is_state("water_heater.hot_water", "boost")

    await _until(shows(ROOM, "unavailable"))
    async with live_server(server.port):
        # A new test house starts in heat.
        await _until(shows(ROOM, "heat"))
        (entry,) = hass.config_entries.async_entries(DOMAIN)
        await hass.config_entries.async_unload(entry.entry_id)


async def test_read_token(hass: HomeAssistant) -> None:
    """A read token shows everything, and a control says why it fails."""
    async with live_server() as server:
        await _connect(hass, server.port, server.read_token)
        assert hass.states.is_state(MODE, "heat")
        with pytest.raises(HomeAssistantError, match="can only read"):
            await _select(hass, "cool")
        assert hass.states.is_state(MODE, "heat")
        (entry,) = hass.config_entries.async_entries(DOMAIN)
        await hass.config_entries.async_unload(entry.entry_id)


async def test_planned_new_connection(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """Connecting again on purpose is not seen as a loss, and changes still arrive."""
    changes = async_capture_events(hass, EVENT_STATE_CHANGED)
    with patch(
        "custom_components.aris.coordinator.RECONNECT_INTERVAL",
        timedelta(seconds=0.2),
    ):
        async with live_server() as server:
            await _connect(hass, server.port, server.control_token)
            await asyncio.sleep(2)
            client = ArisClient(
                async_get_clientsession(hass),
                server.host,
                server.control_token,
                port=server.port,
            )
            await client.set_mode(SystemMode.COOL)
            await _until(lambda: hass.states.is_state(ROOM, "cool"))
            (entry,) = hass.config_entries.async_entries(DOMAIN)
            shown = [change.data["new_state"].state for change in changes]
            assert "unavailable" not in shown
            assert "Lost" not in caplog.text
            await hass.config_entries.async_unload(entry.entry_id)
