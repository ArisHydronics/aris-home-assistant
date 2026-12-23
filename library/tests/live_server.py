"""Runs the real API server with its made-up house."""

import asyncio
import json
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass

SOURCE_DIR = os.environ.get("ARIS_SOURCE_DIR")


@dataclass(frozen=True)
class LiveServer:
    """Where the server is, and what it accepts."""

    host: str
    port: int
    control_token: str
    read_token: str

    @property
    def url(self) -> str:
        """The address without a path."""
        return f"http://{self.host}:{self.port}"


@asynccontextmanager
async def live_server(port: int = 0) -> AsyncGenerator[LiveServer]:
    """Start the server, and stop it again. It picks a free port by default."""
    process = await asyncio.create_subprocess_exec(
        "node_modules/.bin/tsx",
        "test/mocks/run-api-v1-server.ts",
        str(port),
        cwd=SOURCE_DIR,
        stdout=asyncio.subprocess.PIPE,
    )
    try:
        assert process.stdout
        async with asyncio.timeout(60):
            ready = json.loads(await process.stdout.readline())
        host, _, actual_port = ready["url"].removeprefix("http://").partition(":")
        yield LiveServer(
            host=host,
            port=int(actual_port),
            control_token=ready["tokens"]["control"],
            read_token=ready["tokens"]["read"],
        )
    finally:
        if process.returncode is None:
            process.terminate()
        await process.wait()
