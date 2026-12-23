"""Diagnostics to download and attach to a report."""

import json
from typing import Any

from homeassistant.components.diagnostics import REDACTED, async_redact_data
from homeassistant.const import CONF_API_TOKEN, CONF_HOST
from homeassistant.core import HomeAssistant

from .coordinator import ArisConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ArisConfigEntry
) -> dict[str, Any]:
    """Return the state of the house without what identifies it."""
    coordinator = entry.runtime_data
    state = coordinator.data.to_dict()
    state["system"]["name"] = REDACTED
    # The system id is also part of the ids of faults.
    text = json.dumps(state).replace(coordinator.system_id, REDACTED)
    return {
        "entry": async_redact_data(dict(entry.data), {CONF_API_TOKEN, CONF_HOST}),
        "connected": coordinator.last_update_success,
        "state": json.loads(text),
    }
