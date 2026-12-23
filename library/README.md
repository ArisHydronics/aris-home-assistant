# aioaris

An async, typed Python client for the local API (`/api/v1`) of an Aris heating, cooling and hot water system. Aris builds and supports it, and the official [Home Assistant integration](https://github.com/ArisHydronics/aris-home-assistant) runs on it.

```bash
pip install aioaris
```

You need an Aris system with current software, and an API token. Create the token in Aris under **Settings** > **Works with Aris** > **API tokens**.

```python
import asyncio
from contextlib import aclosing

import aiohttp
from aioaris import ArisClient


async def main() -> None:
    async with aiohttp.ClientSession() as session:
        client = ArisClient(session, "aris.local", "YOUR_TOKEN")

        state = await client.get_state()
        for zone in state.zones:
            print(zone.name, zone.temp_c)

        result = await client.update_zone("living", heat_setpoint_c=21)
        for item in result.ignored:
            print(f"{item.field} was not used: {item.reason}")

        async with aclosing(client.updates()) as updates:
            async for update in updates:
                state = state.apply(update)


asyncio.run(main())
```

## Good to know

- Names follow the API: `tempC` becomes `temp_c`. Temperatures are in Celsius.
- `None` means the system does not have that reading. It is never a made-up zero.
- A command can succeed without doing what you asked. Read `ignored` and `adjusted` in the result.
- Enums have an `UNKNOWN` member, for values added to the API after this version.
- `updates()` covers one connection. It raises `ArisConnectionError` when that drops. Wait a little longer after each failure, then call it again. The first update is always the whole `State`.
- You pass in the `aiohttp` session, and you close it.

| Error | Meaning |
|---|---|
| `ArisConnectionError` | The system could not be reached, or the connection dropped |
| `ArisUnsupportedError` | No API v1 at this address. The system probably needs an update |
| `ArisAuthError` | The token is missing, wrong or deleted |
| `ArisReadOnlyTokenError` | The token can read and not control |
| `ArisControlUnavailableError` | Aris reads this equipment and does not control it |
| `ArisApiError` | Any other refusal, with a stable `code` |

All of them are an `ArisError`.

## Developing

```bash
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check . && uv run mypy
```

The tests in `tests/test_live.py` run against the real API server with a made-up house. They need a checkout of the Aris system software, and are skipped without one:

```bash
ARIS_SOURCE_DIR=/path/to/checkout uv run pytest
```

`uv run python -m tests.record_fixtures` records `tests/fixtures/` again from the same server. The integration is tested with them too, so run `uv run pytest --snapshot-update` in the root of the repository afterwards.

## License

Apache-2.0
