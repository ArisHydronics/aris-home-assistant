"""The objects of `/api/v1`, with the names and structure the API gives them.

Temperatures are in Celsius. A reading the system does not have is `None`. A
value that was added to the API after this version of the library is `UNKNOWN`.
"""

from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum
from typing import Any, Protocol, Self

from mashumaro.config import BaseConfig
from mashumaro.mixins.dict import DataClassDictMixin


class _OpenEnum(StrEnum):
    """An enum the API may add values to."""

    @classmethod
    def _missing_(cls, value: object) -> Self:  # noqa: ARG003
        return cls("unknown")


class SystemMode(_OpenEnum):
    """What the whole house is set to do."""

    OFF = "off"
    HEAT = "heat"
    COOL = "cool"
    AUTO = "auto"
    UNKNOWN = "unknown"


class ZoneActivity(_OpenEnum):
    """What a room is calling for."""

    HEATING = "heating"
    COOLING = "cooling"
    IDLE = "idle"
    UNKNOWN = "unknown"


class HotWaterMode(_OpenEnum):
    """What someone chose for the hot water."""

    AUTO = "auto"
    BOOST = "boost"
    VACATION = "vacation"
    UNKNOWN = "unknown"


class HeatPumpActivity(_OpenEnum):
    """What a heat pump is doing."""

    HEATING = "heating"
    COOLING = "cooling"
    HOT_WATER = "hot_water"
    DEFROST = "defrost"
    IDLE = "idle"
    UNKNOWN = "unknown"


class HeatPumpStatus(_OpenEnum):
    """What state a heat pump is in."""

    RUNNING = "running"
    STANDBY = "standby"
    FAULT = "fault"
    UNKNOWN = "unknown"


class RoomUnitActivity(_OpenEnum):
    """What a room unit is doing."""

    HEATING = "heating"
    COOLING = "cooling"
    CIRCULATING = "circulating"
    IDLE = "idle"
    OFF = "off"
    INHIBITED = "inhibited"
    UNKNOWN = "unknown"


class FaultSeverity(_OpenEnum):
    """How bad a fault is."""

    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"
    UNKNOWN = "unknown"


def _named(name: str) -> Any:  # noqa: ANN401 - dataclasses.field returns Any too
    """Declare a field that has another name in the API."""
    return field(metadata={"alias": name})


@dataclass(frozen=True, slots=True, kw_only=True)
class _Model(DataClassDictMixin):
    class Config(BaseConfig):
        serialize_by_alias = True


@dataclass(frozen=True, slots=True, kw_only=True)
class Capabilities(_Model):
    """What a system can do."""

    modes: tuple[SystemMode, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class System(_Model):
    """The system as a whole. `id` never changes, and `name` can be unset."""

    id: str
    name: str | None
    version: str
    mode: SystemMode
    capabilities: Capabilities


@dataclass(frozen=True, slots=True, kw_only=True)
class Zone(_Model):
    """A room, or a few rooms that share a temperature.

    When `online` is false no sensor in the room is reporting, and `temp_c` is an
    estimate or `None`. The room can still be controlled.
    """

    id: str
    name: str
    temp_c: float | None = _named("tempC")
    humidity_percent: float | None = _named("humidityPercent")
    co2_ppm: float | None = _named("co2Ppm")
    enabled: bool
    activity: ZoneActivity
    heat_setpoint_c: float | None = _named("heatSetpointC")
    cool_setpoint_c: float | None = _named("coolSetpointC")
    supports_heat: bool = _named("supportsHeat")
    supports_cool: bool = _named("supportsCool")
    min_setpoint_c: float = _named("minSetpointC")
    max_setpoint_c: float = _named("maxSetpointC")
    online: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class HotWater(_Model):
    """A hot water tank.

    `target_temp_c` is the normal temperature. `active_target_temp_c` is what the
    tank is heated to now, which a boost, a vacation or sanitizing can change.
    Commands are refused when `controllable` is false.
    """

    id: str
    name: str
    online: bool
    controllable: bool
    top_temp_c: float | None = _named("topTempC")
    middle_temp_c: float | None = _named("middleTempC")
    bottom_temp_c: float | None = _named("bottomTempC")
    charge_percent: float | None = _named("chargePercent")
    volume_liters: float = _named("volumeLiters")
    heating: bool | None
    mode: HotWaterMode | None
    target_temp_c: float | None = _named("targetTempC")
    active_target_temp_c: float | None = _named("activeTargetTempC")
    min_target_temp_c: float | None = _named("minTargetTempC")
    max_target_temp_c: float | None = _named("maxTargetTempC")
    boost_ends_at: datetime | None = _named("boostEndsAt")
    vacation_ready_by: datetime | None = _named("vacationReadyBy")
    sanitizing: bool | None


@dataclass(frozen=True, slots=True, kw_only=True)
class HeatPump(_Model):
    """A heat pump. Supply is water leaving it, and return is water coming back."""

    id: str
    name: str
    online: bool
    activity: HeatPumpActivity | None
    status: HeatPumpStatus | None
    supply_temp_c: float | None = _named("supplyTempC")
    return_temp_c: float | None = _named("returnTempC")
    outdoor_temp_c: float | None = _named("outdoorTempC")
    flow_lpm: float | None = _named("flowLpm")
    compressor_percent: float | None = _named("compressorPercent")


@dataclass(frozen=True, slots=True, kw_only=True)
class RoomUnit(_Model):
    """A fan coil or other unit that heats or cools the air of a room."""

    id: str
    name: str
    zone_id: str | None = _named("zoneId")
    online: bool
    activity: RoomUnitActivity | None
    fan_percent: float | None = _named("fanPercent")
    return_air_temp_c: float | None = _named("returnAirTempC")
    supply_temp_c: float | None = _named("supplyTempC")
    return_temp_c: float | None = _named("returnTempC")


@dataclass(frozen=True, slots=True, kw_only=True)
class PumpStation(_Model):
    """A pump station."""

    id: str
    name: str
    online: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class BufferTank(_Model):
    """A tank that stores heating or cooling."""

    id: str
    name: str
    online: bool
    top_temp_c: float | None = _named("topTempC")
    middle_temp_c: float | None = _named("middleTempC")
    bottom_temp_c: float | None = _named("bottomTempC")
    target_temp_c: float | None = _named("targetTempC")
    charge_percent: float | None = _named("chargePercent")
    volume_liters: float = _named("volumeLiters")


@dataclass(frozen=True, slots=True, kw_only=True)
class Equipment(_Model):
    """The equipment of a system."""

    heat_pumps: tuple[HeatPump, ...] = _named("heatPumps")
    room_units: tuple[RoomUnit, ...] = _named("roomUnits")
    pump_stations: tuple[PumpStation, ...] = _named("pumpStations")
    buffer_tanks: tuple[BufferTank, ...] = _named("bufferTanks")


@dataclass(frozen=True, slots=True, kw_only=True)
class HeatPumpEnergy(_Model):
    """Power now and energy so far. Many heat pumps do not measure either."""

    id: str
    name: str
    electrical_power_kw: float | None = _named("electricalPowerKw")
    thermal_power_kw: float | None = _named("thermalPowerKw")
    cop: float | None
    lifetime_electrical_kwh: float | None = _named("lifetimeElectricalKwh")
    lifetime_thermal_kwh: float | None = _named("lifetimeThermalKwh")


@dataclass(frozen=True, slots=True, kw_only=True)
class Energy(_Model):
    """The energy of every heat pump."""

    heat_pumps: tuple[HeatPumpEnergy, ...] = _named("heatPumps")


@dataclass(frozen=True, slots=True, kw_only=True)
class Fault(_Model):
    """An active fault. `message` is `None` for codes without a description."""

    id: str
    code: str
    message: str | None
    severity: FaultSeverity
    device_type: str = _named("deviceType")
    device_id: str = _named("deviceId")
    since: datetime


@dataclass(frozen=True, slots=True, kw_only=True)
class FaultList(_Model):
    """Every active fault."""

    faults: tuple[Fault, ...]


class _HasId(Protocol):
    @property
    def id(self) -> str: ...


def _put[T: _HasId](items: tuple[T, ...], item: T) -> tuple[T, ...]:
    """Replace the item with the same id, or add it."""
    if any(other.id == item.id for other in items):
        return tuple(item if other.id == item.id else other for other in items)
    return (*items, item)


@dataclass(frozen=True, slots=True, kw_only=True)
class State(_Model):
    """Everything about a house."""

    system: System
    zones: tuple[Zone, ...]
    hot_water: tuple[HotWater, ...] = _named("hotWater")
    equipment: Equipment
    energy: Energy
    faults: tuple[Fault, ...]

    def apply(self, update: "Update") -> "State":  # noqa: PLR0911
        """Return the house after an update, which carries a whole object."""
        match update:
            case State():
                return update
            case System():
                return replace(self, system=update)
            case Zone():
                return replace(self, zones=_put(self.zones, update))
            case HotWater():
                return replace(self, hot_water=_put(self.hot_water, update))
            case Equipment():
                return replace(self, equipment=update)
            case Energy():
                return replace(self, energy=update)
        return replace(self, faults=update.faults)


type Update = State | System | Zone | HotWater | Equipment | Energy | FaultList


@dataclass(frozen=True, slots=True, kw_only=True)
class Adjustment(_Model):
    """A value that ended up different from what was asked for.

    `requested` is `None` for a value nobody asked to change. It moved to keep
    its distance from one that was. `field` is a name from the API, such as
    `heatSetpointC`, and `reason` is `out_of_range`, `minimum_gap` or one that was
    added later.
    """

    field: str
    requested: float | None
    applied: float
    reason: str


@dataclass(frozen=True, slots=True, kw_only=True)
class Ignored(_Model):
    """A value that had no effect and was not saved.

    `reason` is `inactive_direction`, `system_off`, `zone_off` or one that was
    added later.
    """

    field: str
    reason: str


@dataclass(frozen=True, slots=True, kw_only=True)
class _CommandResult(_Model):
    """What a command did. Check `ignored`: it can be all of it."""

    adjusted: tuple[Adjustment, ...]
    ignored: tuple[Ignored, ...]
    affected_zone_ids: tuple[str, ...] = _named("affectedZoneIds")


@dataclass(frozen=True, slots=True, kw_only=True)
class SystemCommandResult(_CommandResult):
    """What a system command did, and the system after it."""

    system: System


@dataclass(frozen=True, slots=True, kw_only=True)
class ZoneCommandResult(_CommandResult):
    """What a room command did, and the room after it."""

    zone: Zone


@dataclass(frozen=True, slots=True, kw_only=True)
class HotWaterCommandResult(_CommandResult):
    """What a hot water command did, and the tank after it."""

    hot_water: HotWater = _named("hotWater")
