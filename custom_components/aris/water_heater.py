"""Hot water."""

from typing import Any, override

from aioaris import HotWater, HotWaterMode

from homeassistant.components.water_heater import (
    ATTR_OPERATION_MODE,
    WaterHeaterEntity,
    WaterHeaterEntityFeature,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.temperature import display_temp

from .const import DOMAIN
from .coordinator import ArisConfigEntry
from .entity import ArisItemEntity, async_add_as_found

PARALLEL_UPDATES = 1

# A limit is shown rounded, in Fahrenheit to a whole degree. Choosing the shown
# limit has to work.
ROUNDING_C = 0.3


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ArisConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add every hot water tank."""
    coordinator = entry.runtime_data
    async_add_as_found(
        entry,
        async_add_entities,
        lambda: (
            ArisHotWater(coordinator, tank) for tank in coordinator.data.hot_water
        ),
    )


class ArisHotWater(ArisItemEntity[HotWater], WaterHeaterEntity):
    """A hot water tank."""

    _attr_name = None
    _attr_translation_key = "hot_water"
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS

    @property
    @override
    def supported_features(self) -> WaterHeaterEntityFeature:
        """Return nothing for a tank that Aris only reads."""
        if not self.item.controllable:
            return WaterHeaterEntityFeature(0)
        return (
            WaterHeaterEntityFeature.TARGET_TEMPERATURE
            | WaterHeaterEntityFeature.OPERATION_MODE
        )

    @property
    @override
    def native_current_temperature(self) -> float | None:
        """Return the temperature of the water that comes out first."""
        return self.item.top_temp_c

    @property
    @override
    def native_target_temperature(self) -> float | None:
        """Return the normal temperature, which is the one that can be set."""
        return self.item.target_temp_c

    @property
    @override
    def min_temp(self) -> float:
        """Return the lowest target."""
        low = self.item.min_target_temp_c
        return super().min_temp if low is None else low

    @property
    @override
    def max_temp(self) -> float:
        """Return the highest target."""
        high = self.item.max_target_temp_c
        return super().max_temp if high is None else high

    @property
    @override
    def current_operation(self) -> str | None:
        """Return the mode, or None for one this version does not know."""
        mode = self.item.mode
        return None if mode is HotWaterMode.UNKNOWN else mode

    @property
    @override
    def operation_list(self) -> list[str]:
        """Return the modes, with vacation only while the tank is in it.

        Starting a vacation takes the time to be ready by, and Home Assistant has
        no place to enter one.
        """
        modes: list[str] = [HotWaterMode.AUTO, HotWaterMode.BOOST]
        if self.item.mode is HotWaterMode.VACATION:
            modes.append(HotWaterMode.VACATION)
        return modes

    @override
    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set the normal temperature, and the mode if asked to as well."""
        operation_mode: str | None = kwargs.get(ATTR_OPERATION_MODE)
        if operation_mode is not None:
            self._check_operation_mode(operation_mode)
        target: float = kwargs[ATTR_TEMPERATURE]
        low, high = self.min_temp, self.max_temp
        if not low - ROUNDING_C <= target <= high + ROUNDING_C:
            unit = UnitOfTemperature.CELSIUS
            shown = [
                display_temp(self.hass, limit, unit, self.precision)
                for limit in (low, high)
            ]
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="target_out_of_range",
                translation_placeholders={
                    "min": str(shown[0]),
                    "max": str(shown[1]),
                    "unit": self.hass.config.units.temperature_unit,
                },
            )
        result = await self._async_command(
            self.coordinator.client.set_hot_water_target(
                self.item.id, min(max(target, low), high)
            )
        )
        self.coordinator.async_apply(result.hot_water)
        if operation_mode is not None:
            await self.async_set_operation_mode(operation_mode)

    @override
    async def async_set_operation_mode(self, operation_mode: str) -> None:
        """Start a boost, or end a boost or a vacation."""
        self._check_operation_mode(operation_mode)
        client = self.coordinator.client
        result = await self._async_command(
            client.boost_hot_water(self.item.id)
            if operation_mode == HotWaterMode.BOOST
            else client.set_hot_water_auto(self.item.id)
        )
        self.coordinator.async_apply(result.hot_water)

    @staticmethod
    def _check_operation_mode(operation_mode: str) -> None:
        if operation_mode not in (HotWaterMode.AUTO, HotWaterMode.BOOST):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="hot_water_mode_unavailable"
            )
