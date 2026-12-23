"""Tests of connecting, of staying connected and of what is in the house."""

import asyncio
from collections.abc import Generator
from dataclasses import replace
from datetime import timedelta
from unittest.mock import AsyncMock, patch

from aioaris import (
    ArisAuthError,
    ArisConnectionError,
    ArisError,
    ArisUnsupportedError,
    State,
)
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.aris.const import DOMAIN
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .conftest import DROPPED, FakeUpdates

ROOM = "climate.living_room"


def _state(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    assert state
    return state.state


def _devices(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, dr.DeviceEntry]:
    registry = dr.async_get(hass)
    return {
        identifier: device
        for device in dr.async_entries_for_config_entry(registry, entry.entry_id)
        for _, identifier in device.identifiers
    }


@pytest.fixture
def reconnect_at_once() -> Generator[None]:
    """Make every connection due for a new one, as if an hour went by."""
    with patch(
        "custom_components.aris.coordinator.RECONNECT_INTERVAL",
        timedelta(milliseconds=20),
    ):
        yield


async def test_setup_and_unload(
    hass: HomeAssistant, client: AsyncMock, updates: FakeUpdates, setup: MockConfigEntry
) -> None:
    """The entry connects once and can be unloaded."""
    assert setup.state is ConfigEntryState.LOADED
    client.get_state.assert_awaited_once()
    assert updates.connections == 1

    assert await hass.config_entries.async_unload(setup.entry_id)
    assert not hass.config_entries.async_loaded_entries(DOMAIN)
    assert _state(hass, ROOM) == STATE_UNAVAILABLE


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (ArisConnectionError("No route"), "cannot be reached: No route"),
        (ArisUnsupportedError(), "needs an update"),
        (ArisError(), "cannot be reached"),
    ],
)
async def test_setup_is_tried_again(
    hass: HomeAssistant,
    client: AsyncMock,
    entry: MockConfigEntry,
    failure: Exception,
    reason: str,
) -> None:
    """A system that is away, or too old, is tried again and says why."""
    client.get_state.side_effect = failure
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert entry.reason
    assert reason in entry.reason


async def test_setup_with_a_refused_token(
    hass: HomeAssistant, client: AsyncMock, entry: MockConfigEntry
) -> None:
    """A refused token asks for a new one."""
    client.get_state.side_effect = ArisAuthError
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    (flow,) = hass.config_entries.flow.async_progress()
    assert flow["context"]["source"] == SOURCE_REAUTH


async def test_lost_connection(
    hass: HomeAssistant,
    no_wait: list[float],
    setup: MockConfigEntry,
    updates: FakeUpdates,
    state: State,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Everything is unavailable until a snapshot arrives, and it is logged once."""
    assert _state(hass, ROOM) == "heat"
    caplog.clear()

    await updates.push(DROPPED, *[ArisConnectionError("Refused")] * 5)
    assert _state(hass, ROOM) == STATE_UNAVAILABLE
    assert _state(hass, "sensor.living_room_temperature") == STATE_UNAVAILABLE
    assert _state(hass, "select.test_house_mode") == STATE_UNAVAILABLE
    assert no_wait == [5, 10, 20, 40, 60, 60]
    assert caplog.text.count("Lost the connection to Test House") == 1

    warmer = replace(state.zones[0], temp_c=23.4)
    await updates.push(state.apply(warmer))
    assert _state(hass, ROOM) == "heat"
    assert _state(hass, "sensor.living_room_temperature") == "23.4"
    assert caplog.text.count("Connected to Test House again") == 1

    await updates.push(DROPPED)
    assert no_wait[-1] == 5
    assert not [record for record in caplog.records if record.levelname == "ERROR"]


async def test_token_refused_later(
    hass: HomeAssistant, setup: MockConfigEntry, updates: FakeUpdates
) -> None:
    """A token that was deleted asks for a new one and stops trying."""
    await updates.push(ArisAuthError())
    assert _state(hass, ROOM) == STATE_UNAVAILABLE
    (flow,) = hass.config_entries.flow.async_progress()
    assert flow["context"]["source"] == SOURCE_REAUTH
    assert updates.connections == 1


async def test_connects_again_now_and_then(
    hass: HomeAssistant,
    reconnect_at_once: None,
    setup: MockConfigEntry,
    updates: FakeUpdates,
    state: State,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A planned new connection is not a loss."""
    await asyncio.sleep(0.1)
    assert updates.connections > 1
    await updates.push(state)
    assert _state(hass, ROOM) == "heat"
    assert "Lost" not in caplog.text


async def test_devices(
    hass: HomeAssistant, setup: MockConfigEntry, state: State
) -> None:
    """Every item is a device behind the system, named and identified by id."""
    devices = _devices(hass, setup)
    hub = devices.pop("TEST123")
    assert hub.name == "Test House"
    assert hub.sw_version == state.system.version
    assert hub.configuration_url == "http://192.0.2.10"
    assert set(devices) == {
        "TEST123_zone_living",
        "TEST123_zone_bedroom",
        "TEST123_zone_bath",
        "TEST123_hot_water_dhw_main",
        "TEST123_heat_pump_hp_1",
        "TEST123_heat_pump_hp_2",
        "TEST123_room_unit_fcu_living",
        "TEST123_pump_station_pump_station_1",
        "TEST123_buffer_tank_buffer_main",
    }
    assert {device.via_device_id for device in devices.values()} == {hub.id}

    assert devices["TEST123_zone_living"].name == "Living Room"


async def test_new_and_renamed(
    hass: HomeAssistant, setup: MockConfigEntry, updates: FakeUpdates, state: State
) -> None:
    """New items appear without a reload, and a name is not an identity."""
    attic = replace(state.zones[0], id="attic", name="Attic")
    lounge = replace(state.zones[0], name="Lounge")
    pumps = state.equipment.heat_pumps
    pump = replace(pumps[0], id="hp_3", name="Garage Heat Pump")
    await updates.push(
        attic, lounge, replace(state.equipment, heat_pumps=(*pumps, pump))
    )
    assert _state(hass, "climate.attic") == "heat"
    assert _state(hass, "sensor.attic_temperature") == "19.4"
    assert _state(hass, "sensor.garage_heat_pump_activity")
    assert _devices(hass, setup)["TEST123_zone_living"].name == "Lounge"
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("climate", DOMAIN, "TEST123_zone_living")
    assert updates.connections == 1


async def test_reading_that_starts_later(
    hass: HomeAssistant, setup: MockConfigEntry, updates: FakeUpdates, state: State
) -> None:
    """A reading appears with its first value, and stays when that goes away."""
    humidity = "sensor.bathroom_humidity"
    assert hass.states.get(humidity) is None

    bath = next(zone for zone in state.zones if zone.id == "bath")
    await updates.push(replace(bath, humidity_percent=61))
    assert _state(hass, humidity) == "61"
    await updates.push(bath)
    assert _state(hass, humidity) == "unknown"

    await hass.config_entries.async_reload(setup.entry_id)
    await hass.async_block_till_done()
    assert _state(hass, humidity) == "unknown"


async def test_removed(
    hass: HomeAssistant,
    no_wait: list[float],
    client: AsyncMock,
    setup: MockConfigEntry,
    updates: FakeUpdates,
    state: State,
) -> None:
    """A room that is gone goes, but not because the system just started."""
    smaller = replace(state, zones=state.zones[1:])
    client.get_state.return_value = smaller

    await updates.push(DROPPED, smaller)
    assert _state(hass, ROOM) == STATE_UNAVAILABLE
    assert "TEST123_zone_living" in _devices(hass, setup)

    await updates.push(TimeoutError(), smaller)
    assert hass.states.get(ROOM) is None
    assert "TEST123_zone_living" not in _devices(hass, setup)
    assert _state(hass, "climate.bathroom") == "heat"

    await updates.push(state)
    assert _state(hass, ROOM) == "heat"


@pytest.mark.parametrize("disconnects", [True, False])
async def test_gone_without_errors(
    hass: HomeAssistant,
    caplog: pytest.LogCaptureFixture,
    no_wait: list[float],
    setup: MockConfigEntry,
    updates: FakeUpdates,
    state: State,
    disconnects: bool,
) -> None:
    """What is gone is unavailable, and says so without an error each update."""
    smaller = replace(state, zones=state.zones[1:], hot_water=())
    await updates.push(*([DROPPED] if disconnects else []), smaller)
    await updates.push(*[replace(smaller, faults=()) for _ in range(3)])

    assert _state(hass, ROOM) == STATE_UNAVAILABLE
    assert _state(hass, "water_heater.hot_water") == STATE_UNAVAILABLE
    assert _state(hass, "climate.bathroom") == "heat"
    assert not [record for record in caplog.records if record.levelname == "ERROR"]


async def test_nothing_removed(
    hass: HomeAssistant,
    client: AsyncMock,
    setup: MockConfigEntry,
    updates: FakeUpdates,
    state: State,
) -> None:
    """The usual new connection does not reload anything."""
    await updates.push(TimeoutError(), state)
    assert updates.connections == 2
    client.get_state.assert_awaited_once()
    assert _state(hass, ROOM) == "heat"
