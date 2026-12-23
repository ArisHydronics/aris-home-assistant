"""Readings."""

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, override

from aioaris import (
    BufferTank,
    HeatPump,
    HeatPumpActivity,
    HeatPumpEnergy,
    HeatPumpStatus,
    HotWater,
    RoomUnit,
    RoomUnitActivity,
    Zone,
)

from homeassistant.components.sensor import (
    DOMAIN as SENSOR_DOMAIN,
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    UnitOfEnergy,
    UnitOfPower,
    UnitOfRatio,
    UnitOfTemperature,
    UnitOfVolumeFlowRate,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import ArisConfigEntry, ArisCoordinator, Item
from .entity import ArisItemEntity, async_add_as_found

PARALLEL_UPDATES = 0

type Reading = float | datetime | StrEnum | None


@dataclass(frozen=True, kw_only=True)
class ArisSensorDescription[ItemT: Item](SensorEntityDescription):
    """Describes a reading of an item.

    Houses differ in what they measure, so a reading appears once there is one.
    With `is_always_there` it does not wait, for what is mostly empty.
    """

    value: Callable[[ItemT], Reading]
    is_always_there: bool = False


def _temperature[ItemT: Item](
    key: str,
    value: Callable[[ItemT], float | None],
    *,
    is_enabled: bool = True,
) -> ArisSensorDescription[ItemT]:
    return ArisSensorDescription(
        key=key,
        # The room temperature has no name of its own: the device class names it.
        translation_key=None if key == "temperature" else key,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        entity_registry_enabled_default=is_enabled,
        value=value,
    )


def _percent[ItemT: Item](
    key: str, value: Callable[[ItemT], float | None]
) -> ArisSensorDescription[ItemT]:
    return ArisSensorDescription(
        key=key,
        translation_key=key,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfRatio.PERCENTAGE,
        value=value,
    )


def _choice[ItemT: Item](
    key: str,
    translation_key: str,
    choices: type[StrEnum],
    value: Callable[[ItemT], StrEnum | None],
) -> ArisSensorDescription[ItemT]:
    return ArisSensorDescription(
        key=key,
        translation_key=translation_key,
        device_class=SensorDeviceClass.ENUM,
        options=[choice for choice in choices if choice != "unknown"],
        is_always_there=True,
        value=value,
    )


ZONE: tuple[ArisSensorDescription[Zone], ...] = (
    _temperature("temperature", lambda zone: zone.temp_c),
    ArisSensorDescription(
        key="humidity",
        device_class=SensorDeviceClass.HUMIDITY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfRatio.PERCENTAGE,
        value=lambda zone: zone.humidity_percent,
    ),
    ArisSensorDescription(
        key="co2",
        device_class=SensorDeviceClass.CO2,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfRatio.PARTS_PER_MILLION,
        value=lambda zone: zone.co2_ppm,
    ),
)

HOT_WATER: tuple[ArisSensorDescription[HotWater], ...] = (
    _temperature("top_temperature", lambda tank: tank.top_temp_c),
    _temperature(
        "middle_temperature", lambda tank: tank.middle_temp_c, is_enabled=False
    ),
    _temperature(
        "bottom_temperature", lambda tank: tank.bottom_temp_c, is_enabled=False
    ),
    _temperature("active_target_temperature", lambda tank: tank.active_target_temp_c),
    _percent("charge", lambda tank: tank.charge_percent),
    ArisSensorDescription(
        key="boost_ends",
        translation_key="boost_ends",
        device_class=SensorDeviceClass.TIMESTAMP,
        is_always_there=True,
        value=lambda tank: tank.boost_ends_at,
    ),
    ArisSensorDescription(
        key="vacation_ready_by",
        translation_key="vacation_ready_by",
        device_class=SensorDeviceClass.TIMESTAMP,
        is_always_there=True,
        value=lambda tank: tank.vacation_ready_by,
    ),
)

HEAT_PUMP: tuple[ArisSensorDescription[HeatPump], ...] = (
    _choice(
        "activity", "heat_pump_activity", HeatPumpActivity, lambda pump: pump.activity
    ),
    _choice("status", "heat_pump_status", HeatPumpStatus, lambda pump: pump.status),
    _temperature("supply_temperature", lambda pump: pump.supply_temp_c),
    _temperature("return_temperature", lambda pump: pump.return_temp_c),
    _temperature("outdoor_temperature", lambda pump: pump.outdoor_temp_c),
    ArisSensorDescription(
        key="flow",
        translation_key="flow",
        device_class=SensorDeviceClass.VOLUME_FLOW_RATE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfVolumeFlowRate.LITERS_PER_MINUTE,
        suggested_display_precision=1,
        value=lambda pump: pump.flow_lpm,
    ),
    _percent("compressor", lambda pump: pump.compressor_percent),
)


def _power(
    key: str, value: Callable[[HeatPumpEnergy], float | None]
) -> ArisSensorDescription[HeatPumpEnergy]:
    return ArisSensorDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.KILO_WATT,
        suggested_display_precision=2,
        value=value,
    )


def _energy(
    key: str, value: Callable[[HeatPumpEnergy], float | None]
) -> ArisSensorDescription[HeatPumpEnergy]:
    return ArisSensorDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.ENERGY,
        # It starts over when a heat pump is replaced.
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value=value,
    )


ENERGY: tuple[ArisSensorDescription[HeatPumpEnergy], ...] = (
    _power("electrical_power", lambda energy: energy.electrical_power_kw),
    _power("thermal_power", lambda energy: energy.thermal_power_kw),
    ArisSensorDescription(
        key="cop",
        translation_key="cop",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value=lambda energy: energy.cop,
    ),
    _energy("electrical_energy", lambda energy: energy.lifetime_electrical_kwh),
    _energy("thermal_energy", lambda energy: energy.lifetime_thermal_kwh),
)

ROOM_UNIT: tuple[ArisSensorDescription[RoomUnit], ...] = (
    _choice(
        "activity", "room_unit_activity", RoomUnitActivity, lambda unit: unit.activity
    ),
    _percent("fan", lambda unit: unit.fan_percent),
    _temperature("return_air_temperature", lambda unit: unit.return_air_temp_c),
    _temperature(
        "supply_temperature", lambda unit: unit.supply_temp_c, is_enabled=False
    ),
    _temperature(
        "return_temperature", lambda unit: unit.return_temp_c, is_enabled=False
    ),
)

BUFFER_TANK: tuple[ArisSensorDescription[BufferTank], ...] = (
    _temperature("top_temperature", lambda tank: tank.top_temp_c),
    _temperature(
        "middle_temperature", lambda tank: tank.middle_temp_c, is_enabled=False
    ),
    _temperature(
        "bottom_temperature", lambda tank: tank.bottom_temp_c, is_enabled=False
    ),
    _temperature("target_temperature", lambda tank: tank.target_temp_c),
    _percent("charge", lambda tank: tank.charge_percent),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ArisConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the readings of everything in the house."""
    coordinator = entry.runtime_data
    registry = er.async_get(hass)

    def sensors[ItemT: Item](
        items: Iterable[ItemT], descriptions: tuple[ArisSensorDescription[ItemT], ...]
    ) -> Iterator[ArisSensor[ItemT]]:
        for item in items:
            for description in descriptions:
                sensor = ArisSensor(coordinator, item, description)
                if (
                    description.is_always_there
                    or description.value(item) is not None
                    # It was there before, and is only missing right now.
                    or registry.async_get_entity_id(
                        SENSOR_DOMAIN, DOMAIN, str(sensor.unique_id)
                    )
                ):
                    yield sensor

    def find() -> Iterator[ArisSensor[Any]]:
        state = coordinator.data
        yield from sensors(state.zones, ZONE)
        yield from sensors(state.hot_water, HOT_WATER)
        yield from sensors(state.equipment.heat_pumps, HEAT_PUMP)
        yield from sensors(state.energy.heat_pumps, ENERGY)
        yield from sensors(state.equipment.room_units, ROOM_UNIT)
        yield from sensors(state.equipment.buffer_tanks, BUFFER_TANK)

    async_add_as_found(entry, async_add_entities, find)


class ArisSensor[ItemT: Item](ArisItemEntity[ItemT], SensorEntity):
    """A reading of an item."""

    entity_description: ArisSensorDescription[ItemT]

    def __init__(
        self,
        coordinator: ArisCoordinator,
        item: ItemT,
        description: ArisSensorDescription[ItemT],
    ) -> None:
        """Set what to read."""
        super().__init__(coordinator, item, description.key)
        self.entity_description = description

    @property
    @override
    def available(self) -> bool:
        """Return whether the equipment is reporting.

        A room without a working sensor still has an estimated temperature.
        """
        if not super().available:
            return False
        return isinstance(self.item, Zone | HeatPumpEnergy) or self.item.online

    @property
    @override
    def native_value(self) -> Reading:
        """Return the reading, or None for a value this version does not know."""
        value = self.entity_description.value(self.item)
        return None if value == "unknown" else value
