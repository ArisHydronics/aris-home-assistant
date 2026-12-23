# Contributing

Bug reports, fixes and ideas are welcome. For a larger change, open an issue first, so we can agree on it before you do the work.

| Path | What it is |
|---|---|
| `custom_components/aris/` | The integration |
| `tests/` | Its tests |
| `library/` | [`aioaris`](library/README.md), the client for the API. It has its own project, tests and lockfile, and does not import Home Assistant |

## Set up

You need [uv](https://docs.astral.sh/uv/). It installs the right Python and Home Assistant.

```bash
uv sync
uv run pytest --cov
uv run ruff check . && uv run ruff format --check . && uv run mypy
```

Run the same commands from `library/` after a change to the library.

You do not need an Aris system. The tests use answers that were recorded from a made-up house.

## Make a change

- Keep a pull request to one change, with a test that fails without it.
- After a change to an entity, run `uv run pytest --snapshot-update` and look at what changed in `tests/snapshots/`.
- Never change how a unique ID is made. People would lose their history and automations.
- Text that people read goes in `custom_components/aris/translations/en.json`.

## Tests against the real API

`test_live.py`, here and in the library, starts the real API server with the made-up house. That needs a checkout of the Aris system software, so these tests are skipped without one:

```bash
ARIS_SOURCE_DIR=/path/to/checkout uv run pytest
```

## Release

If the library changed, release it first. Home Assistant installs it from PyPI.

1. Set its version in `library/pyproject.toml`, in `dependencies` of `pyproject.toml` and in `requirements` of `custom_components/aris/manifest.json`. Run `uv lock` here and in `library/`.
2. When that is on `main` and the checks pass, push a tag such as `aioaris-v1.0.0`. [`publish-library.yml`](.github/workflows/publish-library.yml) tests it and publishes it to PyPI.

Then the integration:

1. Set its version in `pyproject.toml` and in `custom_components/aris/manifest.json`, and run `uv lock`.
2. When that is on `main` and the checks pass, publish a GitHub release with the same version as its tag, such as `1.0.0`. Say what changed: Home Assistant shows these notes to people before they update.

Contributions are licensed under [Apache-2.0](LICENSE), like the rest of the project.
