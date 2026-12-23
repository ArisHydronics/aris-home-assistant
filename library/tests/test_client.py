"""Tests of the client against recorded answers."""

import json
from contextlib import aclosing
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import aiohttp
import pytest

from aioaris import (
    Adjustment,
    ArisApiError,
    ArisAuthError,
    ArisClient,
    ArisConnectionError,
    ArisControlUnavailableError,
    ArisReadOnlyTokenError,
    ArisUnsupportedError,
    HotWaterMode,
    Ignored,
    State,
    SystemMode,
    Zone,
)

from .conftest import FakeSystem, load


async def test_get_state(client: ArisClient, system: FakeSystem) -> None:
    """The token travels in the header and never in the address."""
    system.answer("state")
    state = await client.get_state()
    assert state.system.id == "TEST123"
    assert system.requests == [("GET", "/api/v1/state", None)]
    assert system.authorization == "Bearer secret"


async def test_get_system(client: ArisClient, system: FakeSystem) -> None:
    """The system can be read on its own."""
    system.answer_json(200, load("state")[1]["system"])
    assert (await client.get_system()).name == "Test House"


async def test_set_mode(client: ArisClient, system: FakeSystem) -> None:
    """The mode is sent by its API name."""
    system.answer("system_auto")
    result = await client.set_mode(SystemMode.AUTO)
    assert result.system.mode is SystemMode.AUTO
    assert result.affected_zone_ids == ("living", "bedroom", "bath")
    assert system.requests == [("PATCH", "/api/v1/system", {"mode": "auto"})]


async def test_update_zone(client: ArisClient, system: FakeSystem) -> None:
    """Only what changes is sent, including turning off."""
    system.answer("zone_applied")
    result = await client.update_zone("living", heat_setpoint_c=21)
    assert result.zone.heat_setpoint_c == 21
    assert result.adjusted == ()
    assert result.ignored == ()

    system.answer("zone_off")
    assert not (await client.update_zone("a/b?", enabled=False)).zone.enabled
    assert system.requests == [
        ("PATCH", "/api/v1/zones/living", {"heatSetpointC": 21}),
        ("PATCH", "/api/v1/zones/a%2Fb%3F", {"enabled": False}),
    ]


async def test_ignored_and_adjusted(client: ArisClient, system: FakeSystem) -> None:
    """A command that did something else says so."""
    system.answer("zone_ignored")
    result = await client.update_zone("living", cool_setpoint_c=25)
    assert result.ignored == (
        Ignored(field="coolSetpointC", reason="inactive_direction"),
    )

    system.answer("zone_out_of_range")
    result = await client.update_zone("living", heat_setpoint_c=40)
    assert result.adjusted == (
        Adjustment(
            field="heatSetpointC", requested=40, applied=32.22, reason="out_of_range"
        ),
    )

    system.answer("zone_minimum_gap")
    result = await client.update_zone("bath", heat_setpoint_c=25)
    assert result.adjusted[0].requested is None


async def test_hot_water(client: ArisClient, system: FakeSystem) -> None:
    """Every hot water command has the structure the API wants."""
    system.answer("hot_water_target")
    result = await client.set_hot_water_target("dhw_main", 52)
    assert result.hot_water.target_temp_c == 52

    system.answer("hot_water_boost")
    result = await client.boost_hot_water("dhw_main")
    assert result.hot_water.mode is HotWaterMode.BOOST
    assert result.hot_water.boost_ends_at
    await client.boost_hot_water("dhw_main", timedelta(minutes=90))

    system.answer("hot_water_vacation")
    ready_by = datetime(2050, 7, 15, tzinfo=UTC)
    result = await client.set_hot_water_vacation("dhw_main", ready_by)
    assert result.hot_water.vacation_ready_by == ready_by

    system.answer("hot_water_auto")
    result = await client.set_hot_water_auto("dhw_main")
    assert result.hot_water.mode is HotWaterMode.AUTO

    mode = "/api/v1/hot-water/dhw_main/mode"
    assert system.requests == [
        ("PATCH", "/api/v1/hot-water/dhw_main", {"targetTempC": 52}),
        ("PUT", mode, {"mode": "boost"}),
        ("PUT", mode, {"mode": "boost", "durationHours": 1.5}),
        ("PUT", mode, {"mode": "vacation", "readyBy": "2050-07-15T00:00:00+00:00"}),
        ("PUT", mode, {"mode": "auto"}),
    ]


async def test_vacation_needs_a_time_zone(client: ArisClient) -> None:
    """A time that could mean several moments is not sent."""
    with pytest.raises(ValueError, match="time zone"):
        await client.set_hot_water_vacation(
            "dhw_main",
            datetime(2050, 7, 15),  # noqa: DTZ001
        )


@pytest.mark.parametrize(
    ("name", "error", "text"),
    [
        ("error_unauthorized", ArisAuthError, "Invalid or expired token"),
        ("error_read_only", ArisReadOnlyTokenError, "can only read"),
        ("error_invalid_request", ArisApiError, "between 25°C and 70°C"),
        ("error_issues", ArisApiError, "not valid: heatSetpointC: Invalid input"),
        ("error_not_found", ArisApiError, 'no zone "attic"'),
    ],
)
async def test_refusals(
    client: ArisClient,
    system: FakeSystem,
    name: str,
    error: type[Exception],
    text: str,
) -> None:
    """Recorded refusals become errors with the sentence from the system."""
    system.answer(name)
    with pytest.raises(error, match=text):
        await client.get_state()


async def test_control_unavailable(client: ArisClient, system: FakeSystem) -> None:
    """Equipment that Aris only reads has its own error."""
    system.answer_json(
        409, {"error": {"code": "control_unavailable", "message": "Read only here"}}
    )
    with pytest.raises(ArisControlUnavailableError) as caught:
        await client.set_hot_water_auto("dhw_main")
    assert (caught.value.status, caught.value.code) == (409, "control_unavailable")


@pytest.mark.parametrize(
    ("response", "error"),
    [
        # How a system without API v1 refuses a token and an unknown path.
        ({"status": 401, "text": '{"error": "Invalid token"}'}, ArisUnsupportedError),
        ({"status": 404, "text": "<html></html>"}, ArisUnsupportedError),
        ({"status": 302, "headers": {"Location": "/x"}}, ArisUnsupportedError),
        ({"status": 200, "text": "<html></html>"}, ArisUnsupportedError),
        ({"status": 200, "text": '{"zones": []}'}, ArisUnsupportedError),
        ({"status": 200, "body": b"\xff\xfe\x00"}, ArisUnsupportedError),
        ({"status": 502, "text": "Bad gateway"}, ArisConnectionError),
    ],
)
async def test_something_else_answers(
    client: ArisClient,
    system: FakeSystem,
    response: dict[str, Any],
    error: type[Exception],
) -> None:
    """An answer that is not API v1 is told apart from a refusal."""
    system.response = response
    with pytest.raises(error):
        await client.get_state()
    assert len(system.requests) == 1


async def test_unreachable(
    session: aiohttp.ClientSession, unused_tcp_port: int
) -> None:
    """Nothing listening is a connection error for reads and for updates."""
    client = ArisClient(session, "127.0.0.1", "secret", port=unused_tcp_port)
    with pytest.raises(ArisConnectionError):
        await client.get_state()
    with pytest.raises(ArisConnectionError):
        await anext(client.updates())


async def test_timeout_has_a_message(client: ArisClient) -> None:
    """A timeout, which has no text of its own, is still named."""
    with (
        patch.object(aiohttp.ClientSession, "request", side_effect=TimeoutError),
        pytest.raises(ArisConnectionError, match="TimeoutError"),
    ):
        await client.get_state()


async def test_updates(client: ArisClient, system: FakeSystem) -> None:
    """The snapshot comes first, unknown events are skipped, and a close raises."""
    state = load("state")[1]
    system.response = {"status": 200}
    system.events = [
        json.dumps({"type": "snapshot", "data": state}),
        json.dumps({"type": "weather.updated", "data": {}}),
        json.dumps({"type": "zone.updated", "data": state["zones"][0]}),
        json.dumps({"type": "faults.updated", "data": []}),
    ]
    updates = client.updates()
    house, zone, faults = [await anext(updates) for _ in range(3)]
    with pytest.raises(ArisConnectionError, match="1001"):
        await anext(updates)
    assert isinstance(house, State)
    assert isinstance(zone, Zone)
    assert house.apply(faults).faults == ()
    assert system.requests == [("GET", "/api/v1/events", None)]
    assert system.authorization == "Bearer secret"


@pytest.mark.parametrize(
    "event",
    [
        "not json",
        "[]",
        '{"type": "snapshot"}',
        '{"type": "snapshot", "data": {}}',
        '{"type": "faults.updated", "data": []}',
    ],
)
async def test_updates_that_are_not_v1(
    client: ArisClient, system: FakeSystem, event: str
) -> None:
    """A stream that does not start with a valid snapshot is refused."""
    system.response = {"status": 200}
    system.events = [event]
    with pytest.raises(ArisUnsupportedError):
        await anext(client.updates())


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, ArisAuthError),
        (404, ArisUnsupportedError),
        (503, ArisConnectionError),
    ],
)
async def test_updates_refused(
    client: ArisClient, system: FakeSystem, status: int, error: type[Exception]
) -> None:
    """A refused connection says why."""
    system.response = {"status": status}
    with pytest.raises(error):
        await anext(client.updates())


async def test_updates_without_a_snapshot(
    client: ArisClient, system: FakeSystem
) -> None:
    """A connection that opens and stays silent is given up on."""
    system.response = {"status": 200}
    with (
        patch.object(
            aiohttp.ClientWebSocketResponse, "receive", side_effect=TimeoutError
        ),
        pytest.raises(ArisConnectionError, match="TimeoutError"),
    ):
        await anext(client.updates())


async def test_updates_can_stop(client: ArisClient, system: FakeSystem) -> None:
    """Leaving the loop closes the connection and not the session."""
    system.response = {"status": 200}
    system.events = [json.dumps({"type": "snapshot", "data": load("state")[1]})]
    async with aclosing(client.updates()) as updates:
        async for _ in updates:
            break
    system.answer("state")
    assert await client.get_state()
