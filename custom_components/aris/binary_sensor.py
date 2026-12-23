"""Faults, and whether each piece of equipment is reporting."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, override

from aioaris import HeatPumpEnergy, HotWater

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import ArisConfigEntry, ArisCoordinator, Item
from .entity import ArisEntity, ArisItemEntity, async_add_as_found

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class ArisBinarySensorDescription[ItemT: Item](BinarySensorEntityDescription):
    """Describes something that is on or off about an item."""

    is_on: Callable[[ItemT], bool | None]


# A room is online while it has a sensor that reports. Without one, its
# temperature is an estimate.
ONLINE = ArisBinarySensorDescription[Any](
    key="online",
    device_class=BinarySensorDeviceClass.CONNECTIVITY,
    entity_category=EntityCategory.DIAGNOSTIC,
    is_on=lambda item: item.online,
)

HOT_WATER = (
    ArisBinarySensorDescription[HotWater](
        key="heating",
        translation_key="heating",
        device_class=BinarySensorDeviceClass.RUNNING,
        is_on=lambda tank: tank.heating,
    ),
    ArisBinarySensorDescription[HotWater](
        key="sanitizing",
        translation_key="sanitizing",
        device_class=BinarySensorDeviceClass.RUNNING,
        is_on=lambda tank: tank.sanitizing,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ArisConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the binary sensors of the system and of everything in it."""
    coordinator = entry.runtime_data
    async_add_entities([ArisFaultSensor(coordinator)])

    def find() -> Iterator[ArisBinarySensor[Any]]:
        for item in coordinator.items.values():
            # Energy is about a heat pump that is already in the list.
            if not isinstance(item, HeatPumpEnergy):
                yield ArisBinarySensor(coordinator, item, ONLINE)
        for tank in coordinator.data.hot_water:
            for description in HOT_WATER:
                yield ArisBinarySensor(coordinator, tank, description)

    async_add_as_found(entry, async_add_entities, find)


class ArisFaultSensor(ArisEntity, BinarySensorEntity):
    """On while anything has a fault, with the faults as an attribute."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_translation_key = "faults"

    def __init__(self, coordinator: ArisCoordinator) -> None:
        """Set the id."""
        super().__init__(coordinator, "faults")

    @property
    @override
    def is_on(self) -> bool:
        """Return whether there is a fault."""
        return bool(self.coordinator.data.faults)

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return what each fault is and where."""
        return {
            "faults": [
                {
                    "code": fault.code,
                    "message": fault.message,
                    "severity": fault.severity,
                    "device_type": fault.device_type,
                    "device_id": fault.device_id,
                    "since": fault.since.isoformat(),
                }
                for fault in self.coordinator.data.faults
            ]
        }


class ArisBinarySensor[ItemT: Item](ArisItemEntity[ItemT], BinarySensorEntity):
    """Something that is on or off about an item."""

    entity_description: ArisBinarySensorDescription[ItemT]

    def __init__(
        self,
        coordinator: ArisCoordinator,
        item: ItemT,
        description: ArisBinarySensorDescription[ItemT],
    ) -> None:
        """Set what to read."""
        super().__init__(coordinator, item, description.key)
        self.entity_description = description

    @property
    @override
    def is_on(self) -> bool | None:
        """Return the reading."""
        return self.entity_description.is_on(self.item)
