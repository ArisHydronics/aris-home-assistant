"""What the entities of Aris have in common."""

from collections.abc import Awaitable, Callable, Iterable
from typing import cast, override

from aioaris import (
    ArisAuthError,
    ArisControlUnavailableError,
    ArisError,
    ArisReadOnlyTokenError,
)

from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import ArisConfigEntry, ArisCoordinator, Item


class ArisEntity(CoordinatorEntity[ArisCoordinator]):
    """An entity of the system as a whole."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: ArisCoordinator, key: str) -> None:
        """Identify the entity by the system and what it is about."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.system_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.system_id)}
        )

    async def _async_command[ResultT](self, command: Awaitable[ResultT]) -> ResultT:
        """Send a command, and explain a refusal."""
        try:
            return await command
        except ArisAuthError as err:
            self.coordinator.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except ArisReadOnlyTokenError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="read_only_token"
            ) from err
        except ArisControlUnavailableError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="control_unavailable"
            ) from err
        except ArisError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={"error": str(err)},
            ) from err


class ArisItemEntity[ItemT: Item](ArisEntity):
    """An entity of one room, tank or other piece of equipment."""

    def __init__(
        self, coordinator: ArisCoordinator, item: ItemT, key: str | None = None
    ) -> None:
        """Identify the entity by the item, and by what it is about if not all."""
        super().__init__(coordinator, "")
        item_id = coordinator.item_id(item)
        self._attr_unique_id = f"{item_id}_{key}" if key else item_id
        self._attr_device_info = coordinator.device_info(item)
        self._key = (cast("type[Item]", type(item)), item.id)
        self._last_item = item

    @property
    @override
    def available(self) -> bool:
        """Return whether the system is connected and still has the item."""
        return super().available and self._key in self.coordinator.items

    @property
    def item(self) -> ItemT:
        """Return the item as it is now, or as it last was once it is gone.

        Home Assistant reads what an entity can do before it asks whether the
        entity is available, so there has to be an answer either way.
        """
        if (item := self.coordinator.items.get(self._key)) is not None:
            self._last_item = cast("ItemT", item)
        return self._last_item


@callback
def async_add_as_found[EntityT: ArisEntity](
    entry: ArisConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    find: Callable[[], Iterable[EntityT]],
) -> None:
    """Add what `find` returns, now and whenever it returns something new."""
    known: set[str | None] = set()

    @callback
    def add_new() -> None:
        new = [entity for entity in find() if entity.unique_id not in known]
        if new:
            known.update(entity.unique_id for entity in new)
            async_add_entities(new)

    add_new()
    entry.async_on_unload(entry.runtime_data.async_add_listener(add_new))
