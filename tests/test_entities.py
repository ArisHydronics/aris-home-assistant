"""Snapshots of every entity, and what odd values look like."""

from collections.abc import Generator
from dataclasses import replace
from unittest.mock import AsyncMock, patch

from aioaris import (
    HeatPumpActivity,
    HeatPumpStatus,
    HotWaterMode,
    RoomUnitActivity,
    State,
    SystemMode,
    ZoneActivity,
)
import pytest
from pytest_homeassistant.common import MockConfigEntry, snapshot_platform
from syrupy.assertion import SnapshotAssertion

from custom_components.aris import PLATFORMS
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .conftest import FakeUpdates


@pytest.fixture
def enable_all() -> Generator[None]:
    """Add the entities that start disabled too."""
    with patch(
        "homeassistant.helpers.entity.Entity.entity_registry_enabled_default",
        return_value=True,
    ):
        yield


@pytest.mark.parametrize("platform", PLATFORMS)
async def test_entities(
    hass: HomeAssistant,
    enable_all: None,
    client: AsyncMock,
    entry: MockConfigEntry,
    snapshot: SnapshotAssertion,
    platform: Platform,
) -> None:
    """Every entity of the recorded house is as it was."""
    with patch("custom_components.aris.PLATFORMS", [platform]):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        await snapshot_platform(hass, er.async_get(hass), snapshot, entry.entry_id)


async def test_values_added_to_the_api_later(
    hass: HomeAssistant, setup: MockConfigEntry, updates: FakeUpdates, state: State
) -> None:
    """A value this version does not know is unknown, and nothing breaks."""
    pump = replace(
        state.equipment.heat_pumps[0],
        activity=HeatPumpActivity.UNKNOWN,
        status=HeatPumpStatus.UNKNOWN,
    )
    unit = replace(state.equipment.room_units[0], activity=RoomUnitActivity.UNKNOWN)
    await updates.push(
        replace(state.zones[0], activity=ZoneActivity.UNKNOWN),
        replace(state.hot_water[0], mode=HotWaterMode.UNKNOWN),
        replace(state.equipment, heat_pumps=(pump,), room_units=(unit,)),
    )
    room = hass.states.get("climate.living_room")
    assert room
    assert room.state == "heat"
    assert room.attributes.get("hvac_action") is None
    for entity_id in (
        "water_heater.hot_water",
        "sensor.heat_pump_1_activity",
        "sensor.heat_pump_1_status",
        "sensor.living_room_unit_activity",
    ):
        found = hass.states.get(entity_id)
        assert found
        assert found.state == STATE_UNKNOWN

    capabilities = replace(
        state.system.capabilities, modes=(SystemMode.OFF, SystemMode.UNKNOWN)
    )
    await updates.push(
        replace(state.system, mode=SystemMode.UNKNOWN, capabilities=capabilities)
    )
    mode = hass.states.get("select.test_house_mode")
    assert mode
    assert mode.state == STATE_UNKNOWN
    assert mode.attributes["options"] == ["off"]
    room = hass.states.get("climate.living_room")
    assert room
    assert room.state == STATE_UNKNOWN
    assert room.attributes["hvac_modes"] == ["off"]


async def test_equipment_that_stops_reporting(
    hass: HomeAssistant, setup: MockConfigEntry, updates: FakeUpdates, state: State
) -> None:
    """Its readings are unavailable. A room without a sensor still works."""
    pump = replace(state.equipment.heat_pumps[0], online=False, supply_temp_c=None)
    await updates.push(
        replace(state.equipment, heat_pumps=(pump,)),
        replace(state.zones[0], online=False),
    )
    states = {
        entity_id: found.state
        for entity_id in (
            "sensor.heat_pump_1_supply_water_temperature",
            "binary_sensor.heat_pump_1_connectivity",
            "sensor.heat_pump_2_activity",
            "climate.living_room",
            "sensor.living_room_temperature",
            "binary_sensor.living_room_connectivity",
        )
        if (found := hass.states.get(entity_id))
    }
    assert states == {
        "sensor.heat_pump_1_supply_water_temperature": STATE_UNAVAILABLE,
        "binary_sensor.heat_pump_1_connectivity": "off",
        "sensor.heat_pump_2_activity": STATE_UNAVAILABLE,
        "climate.living_room": "heat",
        "sensor.living_room_temperature": "19.4",
        "binary_sensor.living_room_connectivity": "off",
    }
