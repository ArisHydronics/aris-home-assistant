"""Tests of diagnostics."""

import json

from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.diagnostics import get_diagnostics_for_config_entry
from pytest_homeassistant.typing import ClientSessionGenerator
from syrupy.assertion import SnapshotAssertion

from homeassistant.core import HomeAssistant


async def test_diagnostics(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    setup: MockConfigEntry,
    snapshot: SnapshotAssertion,
) -> None:
    """The state is there, and what identifies or opens the house is not."""
    diagnostics = await get_diagnostics_for_config_entry(hass, hass_client, setup)
    assert diagnostics == snapshot
    text = json.dumps(diagnostics)
    for secret in ("test-control-token", "192.0.2.10", "TEST123", "Test House"):
        assert secret not in text
