"""The client for `/api/v1`."""

import asyncio
import json
from collections.abc import AsyncGenerator, Callable
from datetime import datetime, timedelta
from http import HTTPStatus
from typing import Any, Final
from urllib.parse import quote

from aiohttp import (
    ClientError,
    ClientSession,
    ClientTimeout,
    ClientWebSocketResponse,
    WSMsgType,
    WSServerHandshakeError,
)
from yarl import URL

from .errors import (
    ArisApiError,
    ArisAuthError,
    ArisConnectionError,
    ArisControlUnavailableError,
    ArisReadOnlyTokenError,
    ArisUnsupportedError,
)
from .models import (
    Energy,
    Equipment,
    FaultList,
    HotWater,
    HotWaterCommandResult,
    State,
    System,
    SystemCommandResult,
    SystemMode,
    Update,
    Zone,
    ZoneCommandResult,
)

_TIMEOUT_SECONDS: Final = 10
# The system pings too, but only this notices that the system itself has gone.
_HEARTBEAT_SECONDS: Final = 30

_UPDATES: Final[dict[str, Callable[[Any], Update]]] = {
    "snapshot": State.from_dict,
    "system.updated": System.from_dict,
    "zone.updated": Zone.from_dict,
    "hotWater.updated": HotWater.from_dict,
    "equipment.updated": Equipment.from_dict,
    "energy.updated": Energy.from_dict,
    "faults.updated": lambda faults: FaultList.from_dict({"faults": faults}),
}


class ArisClient:
    """Reads and controls one Aris system over the local network.

    It uses the session it is given and never closes it.
    """

    def __init__(
        self, session: ClientSession, host: str, token: str, *, port: int = 80
    ) -> None:
        """Set the address. Raises ValueError if it cannot be one."""
        self._session = session
        self._base = URL.build(scheme="http", host=host, port=port, path="/api/v1")
        self._headers = {"Authorization": f"Bearer {token}"}

    async def get_state(self) -> State:
        """Read everything."""
        return await self._request("GET", "state", State.from_dict)

    async def get_system(self) -> System:
        """Read the system: its id, name, version and mode."""
        return await self._request("GET", "system", System.from_dict)

    async def set_mode(self, mode: SystemMode) -> SystemCommandResult:
        """Heat, cool, switch automatically or turn off. It is for every room."""
        return await self._request(
            "PATCH", "system", SystemCommandResult.from_dict, {"mode": mode}
        )

    async def update_zone(
        self,
        zone_id: str,
        *,
        enabled: bool | None = None,
        heat_setpoint_c: float | None = None,
        cool_setpoint_c: float | None = None,
    ) -> ZoneCommandResult:
        """Turn a room on or off, or change its setpoints.

        Which setpoints count depends on the mode of the house. Read `ignored` and
        `adjusted` in the result before telling anyone that it worked.
        """
        changes = {
            "enabled": enabled,
            "heatSetpointC": heat_setpoint_c,
            "coolSetpointC": cool_setpoint_c,
        }
        return await self._request(
            "PATCH",
            f"zones/{quote(zone_id, safe='')}",
            ZoneCommandResult.from_dict,
            {name: value for name, value in changes.items() if value is not None},
        )

    async def set_hot_water_target(
        self, tank_id: str, target_temp_c: float
    ) -> HotWaterCommandResult:
        """Set the normal temperature of a tank."""
        return await self._request(
            "PATCH",
            f"hot-water/{quote(tank_id, safe='')}",
            HotWaterCommandResult.from_dict,
            {"targetTempC": target_temp_c},
        )

    async def set_hot_water_auto(self, tank_id: str) -> HotWaterCommandResult:
        """End a boost or a vacation."""
        return await self._put_hot_water_mode(tank_id, {"mode": "auto"})

    async def boost_hot_water(
        self, tank_id: str, duration: timedelta | None = None
    ) -> HotWaterCommandResult:
        """Heat a tank more for a while. The system knows how long by default."""
        boost: dict[str, Any] = {"mode": "boost"}
        if duration is not None:
            boost["durationHours"] = duration / timedelta(hours=1)
        return await self._put_hot_water_mode(tank_id, boost)

    async def set_hot_water_vacation(
        self, tank_id: str, ready_by: datetime
    ) -> HotWaterCommandResult:
        """Let a tank cool, and have it hot again by a time with a time zone."""
        if ready_by.utcoffset() is None:
            msg = "ready_by needs a time zone"
            raise ValueError(msg)
        return await self._put_hot_water_mode(
            tank_id, {"mode": "vacation", "readyBy": ready_by.isoformat()}
        )

    async def _put_hot_water_mode(
        self, tank_id: str, body: dict[str, Any]
    ) -> HotWaterCommandResult:
        return await self._request(
            "PUT",
            f"hot-water/{quote(tank_id, safe='')}/mode",
            HotWaterCommandResult.from_dict,
            body,
        )

    async def updates(self) -> AsyncGenerator[Update]:
        """Follow the house over one WebSocket connection.

        The first update is the whole `State`. Each one after it is an object that
        changed: pass it to `State.apply`. This never ends quietly. It raises
        `ArisConnectionError` when the connection drops, and then it is up to the
        caller to wait a little and call it again.
        """
        async with await self._connect() as socket:
            update = await self._receive(socket, _TIMEOUT_SECONDS)
            if not isinstance(update, State):
                msg = "The first message was not a snapshot"
                raise ArisUnsupportedError(msg)
            yield update
            while True:
                if (update := await self._receive(socket)) is not None:
                    yield update

    async def _connect(self) -> ClientWebSocketResponse:
        try:
            async with asyncio.timeout(_TIMEOUT_SECONDS):
                return await self._session.ws_connect(
                    self._base / "events",
                    headers=self._headers,
                    heartbeat=_HEARTBEAT_SECONDS,
                )
        except WSServerHandshakeError as err:
            if err.status == HTTPStatus.UNAUTHORIZED:
                msg = "The API token was refused"
                raise ArisAuthError(msg) from err
            if err.status == HTTPStatus.NOT_FOUND:
                msg = "There is no API v1 here"
                raise ArisUnsupportedError(msg) from err
            raise _unreachable(err) from err
        except (ClientError, TimeoutError, OSError) as err:
            raise _unreachable(err) from err

    @staticmethod
    async def _receive(
        socket: ClientWebSocketResponse, timeout_seconds: float | None = None
    ) -> Update | None:
        """Return the next update, or None for a message this version ignores."""
        try:
            message = await socket.receive(timeout_seconds)
        except TimeoutError as err:
            raise _unreachable(err) from err
        if message.type is not WSMsgType.TEXT:
            msg = f"The connection closed ({socket.close_code})"
            raise ArisConnectionError(msg)
        try:
            event = json.loads(message.data)
            parse = _UPDATES.get(event["type"])
            return parse(event["data"]) if parse else None
        except (LookupError, TypeError, ValueError) as err:
            msg = "The system sent a message that does not follow API v1"
            raise ArisUnsupportedError(msg) from err

    async def _request[T](
        self,
        method: str,
        path: str,
        parse: Callable[[Any], T],
        body: dict[str, Any] | None = None,
    ) -> T:
        try:
            async with self._session.request(
                method,
                URL(f"{self._base}/{path}", encoded=True),
                headers=self._headers,
                json=body,
                timeout=ClientTimeout(total=_TIMEOUT_SECONDS),
                # A redirect would take the token somewhere else.
                allow_redirects=False,
            ) as response:
                status = response.status
                content = await response.read()
        except (ClientError, TimeoutError, OSError) as err:
            raise _unreachable(err) from err

        try:
            data = json.loads(content)
        except ValueError:
            data = None
        if status != HTTPStatus.OK:
            raise _refusal(status, data)
        try:
            return parse(data)
        except (LookupError, TypeError, ValueError) as err:
            msg = "The answer does not follow API v1"
            raise ArisUnsupportedError(msg) from err


def _unreachable(err: Exception) -> ArisConnectionError:
    return ArisConnectionError(str(err) or type(err).__name__)


def _refusal(status: int, data: object) -> Exception:
    """Turn an answer other than 200 into an error.

    A system without API v1 also answers 401 and 404, but its errors look
    different. That is how a bad token and an old system are told apart.
    """
    match data:
        case {"error": {"code": str(code), "message": str(message)} as error}:
            pass
        case _ if status >= HTTPStatus.INTERNAL_SERVER_ERROR:
            return ArisConnectionError(f"The system answered {status}")
        case _:
            return ArisUnsupportedError(f"There is no API v1 here ({status})")
    if status == HTTPStatus.UNAUTHORIZED:
        return ArisAuthError(message)
    kind = {
        "read_only_token": ArisReadOnlyTokenError,
        "control_unavailable": ArisControlUnavailableError,
    }.get(code, ArisApiError)
    return kind(status, code, message, tuple(map(str, error.get("issues") or ())))
