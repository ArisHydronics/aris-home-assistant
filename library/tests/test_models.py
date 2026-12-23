"""Tests of parsing and of keeping a house up to date."""

import copy
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest

from aioaris import (
    FaultList,
    FaultSeverity,
    HeatPumpActivity,
    HotWaterMode,
    RoomUnitActivity,
    State,
    SystemMode,
    ZoneActivity,
)

from .conftest import load


@pytest.fixture
def raw() -> Any:
    """Return the body of `GET /state`."""
    return load("state")[1]


def _as_sent(value: Any) -> Any:
    """Write times the way the API does, to compare a round trip."""
    if isinstance(value, dict):
        return {key: _as_sent(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_as_sent(item) for item in value]
    if isinstance(value, str) and value.endswith("+00:00"):
        moment = datetime.fromisoformat(value)
        return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return value


def test_every_field_of_the_api_is_kept(raw: Any) -> None:
    """Nothing in the recorded state is dropped or renamed by accident."""
    assert _as_sent(State.from_dict(raw).to_dict()) == raw


def test_values(raw: Any) -> None:
    """Readings, enums, times and missing readings have the right types."""
    state = State.from_dict(raw)
    assert state.system.mode is SystemMode.HEAT
    living, bedroom, bath = state.zones
    assert living.activity is ZoneActivity.HEATING
    assert living.temp_c == 19.4
    assert not bedroom.online
    assert bath.humidity_percent is None
    assert state.hot_water[0].mode is HotWaterMode.AUTO
    assert state.faults[0].since.tzinfo is not None


def test_values_added_to_the_api_later(raw: Any) -> None:
    """An unknown enum value or field does not break an older library."""
    raw["system"]["mode"] = "emergency_heat"
    raw["system"]["capabilities"]["modes"].append("dry")
    raw["zones"][0]["activity"] = "drying"
    raw["zones"][0]["pm25"] = 4
    raw["hotWater"][0]["mode"] = "eco"
    raw["equipment"]["heatPumps"][0]["activity"] = "pumping_down"
    raw["equipment"]["roomUnits"][0]["activity"] = "purging"
    raw["faults"][0]["severity"] = "apocalyptic"
    raw["weather"] = {}

    state = State.from_dict(raw)
    assert state.system.mode is SystemMode.UNKNOWN
    assert state.system.capabilities.modes[-1] is SystemMode.UNKNOWN
    assert state.zones[0].activity is ZoneActivity.UNKNOWN
    assert state.hot_water[0].mode is HotWaterMode.UNKNOWN
    assert state.equipment.heat_pumps[0].activity is HeatPumpActivity.UNKNOWN
    assert state.equipment.room_units[0].activity is RoomUnitActivity.UNKNOWN
    assert state.faults[0].severity is FaultSeverity.UNKNOWN


def test_a_missing_field_is_an_error(raw: Any) -> None:
    """A required field that is gone is not quietly None."""
    del raw["system"]["id"]
    with pytest.raises(ValueError, match="system"):
        State.from_dict(raw)


def test_apply(raw: Any) -> None:
    """Each update replaces what it carries, and new objects are added."""
    state = State.from_dict(raw)
    other = State.from_dict(copy.deepcopy(raw))
    assert state.apply(other) is other

    system = replace(state.system, mode=SystemMode.OFF)
    assert state.apply(system).system is system

    zone = replace(state.zones[1], temp_c=22)
    zones = state.apply(zone).zones
    assert [item.id for item in zones] == [item.id for item in state.zones]
    assert zones[1] is zone
    attic = replace(zone, id="attic")
    assert state.apply(attic).zones == (*state.zones, attic)

    tank = replace(state.hot_water[0], top_temp_c=60)
    assert state.apply(tank).hot_water == (tank,)

    equipment = replace(state.equipment, room_units=())
    assert state.apply(equipment).equipment is equipment
    energy = replace(state.energy, heat_pumps=())
    assert state.apply(energy).energy is energy
    assert state.apply(FaultList(faults=())).faults == ()


def test_times_keep_their_zone(raw: Any) -> None:
    """Times from the API are aware and in UTC."""
    raw["hotWater"][0]["boostEndsAt"] = "2026-12-24T00:52:29.626Z"
    tank = State.from_dict(raw).hot_water[0]
    assert tank.boost_ends_at == datetime(2026, 12, 24, 0, 52, 29, 626000, UTC)
