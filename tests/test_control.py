"""Tests of changing things, and of saying so when that did not work."""

from dataclasses import replace
from typing import Any
from unittest.mock import AsyncMock

from aioaris import (
    ArisApiError,
    ArisAuthError,
    ArisConnectionError,
    ArisControlUnavailableError,
    ArisReadOnlyTokenError,
    HotWaterCommandResult,
    HotWaterMode,
    Ignored,
    State,
    SystemCommandResult,
    SystemMode,
    ZoneCommandResult,
)
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.config_entries import SOURCE_REAUTH
from homeassistant.core import HomeAssistant, State as EntityState
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM

from .conftest import DROPPED, FakeUpdates, load

ROOM = "climate.living_room"
BATH = "climate.bathroom"
MODE = "select.test_house_mode"
TANK = "water_heater.hot_water"

pytestmark = pytest.mark.usefixtures("setup")


async def _call(hass: HomeAssistant, service: str, entity_id: str, **data: Any) -> None:
    domain = entity_id.split(".", maxsplit=1)[0]
    await hass.services.async_call(
        domain, service, {"entity_id": entity_id, **data}, blocking=True
    )


def _state(hass: HomeAssistant, entity_id: str) -> EntityState:
    state = hass.states.get(entity_id)
    assert state
    return state


def _zone_result(name: str) -> ZoneCommandResult:
    return ZoneCommandResult.from_dict(load(name))


async def test_house_mode(hass: HomeAssistant, client: AsyncMock) -> None:
    """The select changes the house, and the rooms follow."""
    client.set_mode.return_value = SystemCommandResult.from_dict(load("system_auto"))
    await _call(hass, "select_option", MODE, option="auto")
    client.set_mode.assert_awaited_once_with(SystemMode.AUTO)
    assert _state(hass, MODE).state == "auto"
    assert _state(hass, ROOM).attributes["hvac_modes"] == ["off", "heat_cool"]
    # This room can only be heated.
    assert _state(hass, BATH).attributes["hvac_modes"] == ["off", "heat"]


@pytest.mark.parametrize(
    ("house", "living", "bath"),
    [
        (SystemMode.HEAT, ("heat", 20.0, None), ("heat", 22.0, None)),
        (SystemMode.COOL, ("cool", 24.0, None), ("off", None, None)),
        (SystemMode.AUTO, ("heat_cool", None, (20.0, 24.0)), ("heat", 22.0, None)),
        (SystemMode.OFF, ("off", None, None), ("off", None, None)),
    ],
)
async def test_rooms_follow_the_house(
    hass: HomeAssistant,
    updates: FakeUpdates,
    state: State,
    house: SystemMode,
    living: tuple[Any, ...],
    bath: tuple[Any, ...],
) -> None:
    """A room offers off and what the house does, with setpoints that count."""
    zones = (
        replace(state.zones[0], heat_setpoint_c=20, cool_setpoint_c=24),
        replace(state.zones[2], heat_setpoint_c=22, cool_setpoint_c=26),
    )
    await updates.push(replace(state.system, mode=house), *zones)

    def shown(entity_id: str) -> tuple[Any, ...]:
        room = _state(hass, entity_id)
        low = room.attributes.get("target_temp_low")
        high = room.attributes.get("target_temp_high")
        return (
            room.state,
            room.attributes.get("temperature"),
            None if low is None else (low, high),
        )

    assert shown(ROOM) == living
    assert shown(BATH) == bath


async def test_turn_room_off_and_on(
    hass: HomeAssistant, client: AsyncMock, updates: FakeUpdates, state: State
) -> None:
    """Off and on are about this room only."""
    off = _zone_result("zone_off")
    client.update_zone.return_value = replace(
        off, zone=replace(state.zones[0], enabled=False)
    )
    await _call(hass, "turn_off", ROOM)
    assert client.update_zone.await_args.args == ("living",)
    assert client.update_zone.await_args.kwargs["enabled"] is False
    assert _state(hass, ROOM).state == "off"
    assert _state(hass, ROOM).attributes["hvac_action"] == "off"

    client.update_zone.return_value = _zone_result("zone_applied")
    await _call(hass, "turn_on", ROOM)
    assert client.update_zone.await_args.kwargs["enabled"] is True
    assert _state(hass, ROOM).state == "heat"
    client.set_mode.assert_not_called()


async def test_turn_on_while_the_house_is_off(
    hass: HomeAssistant, client: AsyncMock, updates: FakeUpdates, state: State
) -> None:
    """A room cannot start a house that is off, and says so."""
    await updates.push(replace(state.system, mode=SystemMode.OFF))
    with pytest.raises(ServiceValidationError, match="house is off"):
        await _call(hass, "turn_on", ROOM)
    client.update_zone.assert_not_called()


async def test_a_room_cannot_change_the_house(
    hass: HomeAssistant, client: AsyncMock
) -> None:
    """Asking a room for another direction is refused."""
    with pytest.raises(ServiceValidationError):
        await _call(hass, "set_hvac_mode", ROOM, hvac_mode="cool")
    with pytest.raises(ServiceValidationError, match="mode of the house"):
        await _call(hass, "set_temperature", ROOM, temperature=21, hvac_mode="cool")
    client.update_zone.assert_not_called()


@pytest.mark.parametrize(
    ("house", "data", "sent"),
    [
        (SystemMode.HEAT, {"temperature": 21}, (None, 21, None)),
        (SystemMode.COOL, {"temperature": 25}, (None, None, 25)),
        (
            SystemMode.AUTO,
            {"target_temp_low": 20, "target_temp_high": 25},
            (None, 20, 25),
        ),
        (SystemMode.HEAT, {"temperature": 21, "hvac_mode": "heat"}, (True, 21, None)),
        (SystemMode.HEAT, {"temperature": 21, "hvac_mode": "off"}, (False, 21, None)),
    ],
)
async def test_set_temperature(
    hass: HomeAssistant,
    client: AsyncMock,
    updates: FakeUpdates,
    state: State,
    house: SystemMode,
    data: dict[str, Any],
    sent: tuple[Any, ...],
) -> None:
    """A temperature goes to the setpoint that counts, in one command."""
    await updates.push(replace(state.system, mode=house))
    client.update_zone.return_value = _zone_result("zone_applied")
    await _call(hass, "set_temperature", ROOM, **data)
    enabled, heat, cool = sent
    client.update_zone.assert_awaited_once_with(
        "living", enabled=enabled, heat_setpoint_c=heat, cool_setpoint_c=cool
    )


async def test_adjusted_setpoint_is_shown(
    hass: HomeAssistant, client: AsyncMock, updates: FakeUpdates, state: State
) -> None:
    """When the system chose another value, that is the one on the card."""
    await updates.push(replace(state.system, mode=SystemMode.HEAT))
    client.update_zone.return_value = _zone_result("zone_out_of_range")
    await _call(hass, "set_temperature", ROOM, temperature=30)
    assert _state(hass, ROOM).attributes["temperature"] == 32.2


@pytest.mark.parametrize(
    ("reason", "text"),
    [
        ("inactive_direction", "not heating or cooling in that direction"),
        ("system_off", "the house is off"),
        ("zone_off", "the room is off"),
        ("full_moon", r"did not use this change \(full_moon\)"),
    ],
)
async def test_ignored_setpoint_is_an_error(
    hass: HomeAssistant, client: AsyncMock, reason: str, text: str
) -> None:
    """A value that had no effect is never a success."""
    client.update_zone.return_value = replace(
        _zone_result("zone_ignored"),
        ignored=(Ignored(field="heatSetpointC", reason=reason),),
    )
    with pytest.raises(HomeAssistantError, match=text):
        await _call(hass, "set_temperature", ROOM, temperature=21)


@pytest.mark.parametrize(
    ("failure", "text"),
    [
        (
            ArisReadOnlyTokenError(403, "read_only_token", "No"),
            "token can only read.*Control access.*Reconfigure",
        ),
        (ArisControlUnavailableError(409, "control_unavailable", "No"), "not control"),
        (
            ArisApiError(503, "command_not_delivered", "Not sent"),
            "not do this: Not sent",
        ),
        (ArisConnectionError("No route"), "not do this: No route"),
    ],
)
async def test_refused_command_is_an_error(
    hass: HomeAssistant, client: AsyncMock, failure: Exception, text: str
) -> None:
    """Each kind of refusal has a message that says what to do."""
    client.set_mode.side_effect = failure
    with pytest.raises(HomeAssistantError, match=text):
        await _call(hass, "select_option", MODE, option="cool")
    assert _state(hass, MODE).state == "heat"


async def test_command_with_a_refused_token(
    hass: HomeAssistant, client: AsyncMock
) -> None:
    """A deleted token asks for a new one."""
    client.set_mode.side_effect = ArisAuthError
    with pytest.raises(HomeAssistantError, match="no longer accepts"):
        await _call(hass, "select_option", MODE, option="cool")
    await hass.async_block_till_done()
    (flow,) = hass.config_entries.flow.async_progress()
    assert flow["context"]["source"] == SOURCE_REAUTH


async def test_command_while_disconnected(
    hass: HomeAssistant, setup: MockConfigEntry, updates: FakeUpdates, state: State
) -> None:
    """One answer does not make a house available whose readings are old."""
    await updates.push(DROPPED)
    setup.runtime_data.async_apply(state.system)
    assert _state(hass, MODE).state == "unavailable"


async def test_hot_water_temperature(hass: HomeAssistant, client: AsyncMock) -> None:
    """The normal temperature can be set, alone or with a mode."""
    client.set_hot_water_target.return_value = HotWaterCommandResult.from_dict(
        load("hot_water_target")
    )
    await _call(hass, "set_temperature", TANK, temperature=52)
    client.set_hot_water_target.assert_awaited_once_with("dhw_main", 52)
    assert _state(hass, TANK).attributes["temperature"] == 52
    client.boost_hot_water.assert_not_called()

    client.boost_hot_water.return_value = HotWaterCommandResult.from_dict(
        load("hot_water_boost")
    )
    await _call(hass, "set_temperature", TANK, temperature=52, operation_mode="boost")
    client.boost_hot_water.assert_awaited_once_with("dhw_main")
    assert _state(hass, TANK).state == "boost"


async def test_hot_water_temperature_limits(
    hass: HomeAssistant, client: AsyncMock, updates: FakeUpdates, state: State
) -> None:
    """The limits that are shown work, and beyond them is an error in that unit."""
    hass.config.units = US_CUSTOMARY_SYSTEM
    client.set_hot_water_target.return_value = HotWaterCommandResult.from_dict(
        load("hot_water_target")
    )
    # 48.9 °C is shown as 120 °F, which is 48.89 °C.
    await updates.push(replace(state.hot_water[0], min_target_temp_c=48.9))
    assert _state(hass, TANK).attributes["min_temp"] == 120
    with pytest.raises(ServiceValidationError, match="between 120 and 158 °F"):
        await _call(hass, "set_temperature", TANK, temperature=110)
    await _call(hass, "set_temperature", TANK, temperature=120)
    client.set_hot_water_target.assert_awaited_once_with("dhw_main", 48.9)


async def test_hot_water_modes(
    hass: HomeAssistant, client: AsyncMock, updates: FakeUpdates
) -> None:
    """Boost starts, auto ends a vacation, and a vacation needs Aris."""
    client.boost_hot_water.return_value = HotWaterCommandResult.from_dict(
        load("hot_water_boost")
    )
    await _call(hass, "set_operation_mode", TANK, operation_mode="boost")
    assert _state(hass, TANK).state == "boost"
    assert _state(hass, "sensor.hot_water_boost_ends").state.startswith("20")
    assert _state(hass, TANK).attributes["operation_list"] == ["auto", "boost"]

    vacation = HotWaterCommandResult.from_dict(load("hot_water_vacation")).hot_water
    assert vacation.mode is HotWaterMode.VACATION
    await updates.push(vacation)
    assert _state(hass, TANK).state == "vacation"
    ready_by = _state(hass, "sensor.hot_water_hot_again_by").state
    assert ready_by == "2050-07-15T00:00:00+00:00"
    with pytest.raises(ServiceValidationError, match="Start a vacation in Aris"):
        await _call(hass, "set_operation_mode", TANK, operation_mode="vacation")
    with pytest.raises(ServiceValidationError, match="Start a vacation in Aris"):
        await _call(
            hass, "set_temperature", TANK, temperature=50, operation_mode="vacation"
        )
    client.set_hot_water_target.assert_not_called()

    client.set_hot_water_auto.return_value = HotWaterCommandResult.from_dict(
        load("hot_water_auto")
    )
    await _call(hass, "set_operation_mode", TANK, operation_mode="auto")
    assert _state(hass, TANK).state == "auto"


async def test_hot_water_that_aris_only_reads(
    hass: HomeAssistant, client: AsyncMock, updates: FakeUpdates, state: State
) -> None:
    """A tank without control has readings and offers nothing."""
    await updates.push(
        replace(
            state.hot_water[0],
            controllable=False,
            mode=None,
            target_temp_c=None,
            min_target_temp_c=None,
            max_target_temp_c=None,
        )
    )
    tank = _state(hass, TANK)
    assert tank.attributes["supported_features"] == 0
    assert tank.attributes["current_temperature"] == 52.3
    with pytest.raises(HomeAssistantError):
        await _call(hass, "set_temperature", TANK, temperature=50)
    client.set_hot_water_target.assert_not_called()
