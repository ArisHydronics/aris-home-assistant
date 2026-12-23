"""Record what the real API server answers, as `fixtures/`.

    ARIS_SOURCE_DIR=/path/to/checkout uv run python -m tests.record_fixtures

It starts the server's own test house, so nothing here is from a real home.
"""

import asyncio
import json
from pathlib import Path
from typing import Any

import aiohttp

from aioaris import ArisClient

from .live_server import live_server

# The checkout says exactly which commit it is. A released system does not.
VERSION = "v2026.12.0"

FIXTURES = Path(__file__).parent / "fixtures"

REQUESTS: list[tuple[str, str, str, dict[str, Any] | None]] = [
    ("state", "GET", "state", None),
    ("zone_applied", "PATCH", "zones/living", {"heatSetpointC": 21}),
    ("zone_ignored", "PATCH", "zones/living", {"coolSetpointC": 25}),
    ("zone_out_of_range", "PATCH", "zones/living", {"heatSetpointC": 40}),
    ("zone_off", "PATCH", "zones/bedroom", {"enabled": False}),
    ("hot_water_target", "PATCH", "hot-water/dhw_main", {"targetTempC": 52}),
    ("hot_water_boost", "PUT", "hot-water/dhw_main/mode", {"mode": "boost"}),
    (
        "hot_water_vacation",
        "PUT",
        "hot-water/dhw_main/mode",
        {"mode": "vacation", "readyBy": "2050-07-14T17:00:00-07:00"},
    ),
    ("hot_water_auto", "PUT", "hot-water/dhw_main/mode", {"mode": "auto"}),
    ("system_auto", "PATCH", "system", {"mode": "auto"}),
    (
        "zone_minimum_gap",
        "PATCH",
        "zones/bath",
        {"heatSetpointC": 25},
    ),
    ("error_invalid_request", "PATCH", "hot-water/dhw_main", {"targetTempC": 90}),
    ("error_issues", "PATCH", "zones/living", {"heatSetpointC": "warm"}),
    ("error_not_found", "PATCH", "zones/attic", {"enabled": True}),
]


async def _record() -> None:
    async with live_server() as server, aiohttp.ClientSession() as session:
        client = ArisClient(
            session, server.host, server.control_token, port=server.port
        )
        version = (await client.get_system()).version

        async def record(
            name: str, token: str, method: str, path: str, body: object
        ) -> None:
            async with session.request(
                method,
                f"{server.url}/api/v1/{path}",
                headers={"Authorization": f"Bearer {token}"},
                json=body,
            ) as response:
                data = await response.json()
            text = json.dumps({"status": response.status, "body": data}, indent=2)
            text = text.replace(json.dumps(version), json.dumps(VERSION))
            (FIXTURES / f"{name}.json").write_text(f"{text}\n")

        for name, method, path, body in REQUESTS:
            await record(name, server.control_token, method, path, body)
        mode = {"mode": "heat"}
        await record("error_unauthorized", "wrong", "GET", "state", None)
        await record("error_read_only", server.read_token, "PATCH", "system", mode)


if __name__ == "__main__":
    asyncio.run(_record())
