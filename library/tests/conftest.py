"""Shared fixtures."""

import json
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest
from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer

from aioaris import ArisClient

from .live_server import LiveServer, live_server


def load(name: str) -> tuple[int, Any]:
    """Return a recorded status and body."""
    path = Path(__file__).parent / "fixtures" / f"{name}.json"
    recorded = json.loads(path.read_text())
    return recorded["status"], recorded["body"]


class FakeSystem:
    """Answers every request with one chosen response and keeps what it was asked."""

    def __init__(self) -> None:
        """Start with nothing to say."""
        self.response: dict[str, Any] = {"status": 404}
        self.events: list[str] = []
        self.requests: list[tuple[str, str, Any]] = []
        self.authorization: str | None = None

    def answer(self, name: str) -> None:
        """Use a recorded response."""
        self.answer_json(*load(name))

    def answer_json(self, status: int, body: object) -> None:
        """Use a response of this test's own."""
        self.response = {"status": status, "text": json.dumps(body)}

    async def handle(self, request: web.Request) -> web.StreamResponse:
        """Answer one request."""
        self.authorization = request.headers.get("Authorization")
        body = await request.json() if request.can_read_body else None
        self.requests.append((request.method, request.raw_path, body))
        if request.headers.get("Upgrade") and self.response["status"] == 200:
            socket = web.WebSocketResponse()
            await socket.prepare(request)
            for event in self.events:
                await socket.send_str(event)
            await socket.close(code=1001)
            return socket
        return web.Response(**self.response)


@pytest.fixture
async def session() -> AsyncGenerator[ClientSession]:
    """Return a session, as an application would own one."""
    async with ClientSession() as client_session:
        yield client_session


@pytest.fixture
def system() -> FakeSystem:
    """Return the system behind `client`."""
    return FakeSystem()


@pytest.fixture
async def client(
    system: FakeSystem, session: ClientSession
) -> AsyncGenerator[ArisClient]:
    """Return a client for the fake system."""
    app = web.Application()
    app.router.add_route("*", "/{path:.*}", system.handle)
    async with TestServer(app) as server:
        assert server.port
        yield ArisClient(session, "127.0.0.1", "secret", port=server.port)


@pytest.fixture
async def live() -> AsyncGenerator[LiveServer]:
    """Return the real API server."""
    async with live_server() as server:
        yield server
