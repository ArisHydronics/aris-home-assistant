"""The Aris integration."""

from aioaris import ArisClient

from homeassistant.const import CONF_API_TOKEN, CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .coordinator import ArisConfigEntry, ArisCoordinator

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.CLIMATE,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.WATER_HEATER,
]


async def async_setup_entry(hass: HomeAssistant, entry: ArisConfigEntry) -> None:
    """Connect to an Aris system."""
    client = ArisClient(
        async_get_clientsession(hass),
        entry.data[CONF_HOST],
        entry.data[CONF_API_TOKEN],
        port=entry.data[CONF_PORT],
    )
    coordinator = ArisCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_create_background_task(hass, coordinator.async_listen(), "aris updates")


async def async_unload_entry(hass: HomeAssistant, entry: ArisConfigEntry) -> None:
    """Disconnect from an Aris system."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)
