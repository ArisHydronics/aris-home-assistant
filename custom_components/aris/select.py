"""The mode of the whole house."""

from typing import override

from aioaris import SystemMode

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import ArisConfigEntry, ArisCoordinator
from .entity import ArisEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ArisConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the house mode."""
    async_add_entities([ArisModeSelect(entry.runtime_data)])


class ArisModeSelect(ArisEntity, SelectEntity):
    """Heats, cools, switches automatically or turns off, for every room."""

    _attr_translation_key = "mode"

    def __init__(self, coordinator: ArisCoordinator) -> None:
        """Set the id."""
        super().__init__(coordinator, "mode")

    @property
    @override
    def options(self) -> list[str]:
        """Return the modes this house can be in."""
        modes = self.coordinator.data.system.capabilities.modes
        return [mode for mode in modes if mode is not SystemMode.UNKNOWN]

    @property
    @override
    def current_option(self) -> str | None:
        """Return the mode, or None for one this version does not know."""
        mode = self.coordinator.data.system.mode
        return None if mode is SystemMode.UNKNOWN else mode

    @override
    async def async_select_option(self, option: str) -> None:
        """Change the mode."""
        result = await self._async_command(
            self.coordinator.client.set_mode(SystemMode(option))
        )
        self.coordinator.async_apply(result.system)
