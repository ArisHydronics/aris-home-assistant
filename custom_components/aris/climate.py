"""Rooms."""

from typing import Any, override

from aioaris import SystemMode, Zone, ZoneActivity

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    ATTR_TARGET_TEMP_HIGH,
    ATTR_TARGET_TEMP_LOW,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import ArisConfigEntry
from .entity import ArisItemEntity, async_add_as_found

PARALLEL_UPDATES = 1

ACTIONS = {
    ZoneActivity.HEATING: HVACAction.HEATING,
    ZoneActivity.COOLING: HVACAction.COOLING,
    ZoneActivity.IDLE: HVACAction.IDLE,
}

# Reasons may be added to the API. Those have a message of their own.
IGNORED_REASONS = {"inactive_direction", "system_off", "zone_off"}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ArisConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add every room."""
    coordinator = entry.runtime_data
    async_add_as_found(
        entry,
        async_add_entities,
        lambda: (ArisRoom(coordinator, zone) for zone in coordinator.data.zones),
    )


class ArisRoom(ArisItemEntity[Zone], ClimateEntity):
    """A room, which is off or does what the house does.

    Heating and cooling are for the whole house, so a room cannot choose. That is
    what the mode select is for.
    """

    _attr_name = None
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS

    @property
    def _house_mode(self) -> HVACMode | None:
        """Return what the house offers this room, if anything."""
        room = self.item
        match self.coordinator.data.system.mode:
            case SystemMode.AUTO if room.supports_heat and room.supports_cool:
                return HVACMode.HEAT_COOL
            case SystemMode.HEAT | SystemMode.AUTO if room.supports_heat:
                return HVACMode.HEAT
            case SystemMode.COOL | SystemMode.AUTO if room.supports_cool:
                return HVACMode.COOL
        return None

    @property
    @override
    def hvac_modes(self) -> list[HVACMode]:
        """Return off, and what the house is doing."""
        mode = self._house_mode
        return [HVACMode.OFF, mode] if mode else [HVACMode.OFF]

    @property
    @override
    def hvac_mode(self) -> HVACMode | None:
        """Return off for a room that is off or that the house does not serve."""
        if not self.item.enabled:
            return HVACMode.OFF
        if self.coordinator.data.system.mode is SystemMode.UNKNOWN:
            return None
        return self._house_mode or HVACMode.OFF

    @property
    @override
    def hvac_action(self) -> HVACAction | None:
        """Return what the room is calling for."""
        if self.hvac_mode is HVACMode.OFF:
            return HVACAction.OFF
        return ACTIONS.get(self.item.activity)

    @property
    @override
    def supported_features(self) -> ClimateEntityFeature:
        """Return one target, a range, or none while the house is off."""
        features = ClimateEntityFeature.TURN_ON | ClimateEntityFeature.TURN_OFF
        match self._house_mode:
            case None:
                return features
            case HVACMode.HEAT_COOL:
                return features | ClimateEntityFeature.TARGET_TEMPERATURE_RANGE
            case _:
                return features | ClimateEntityFeature.TARGET_TEMPERATURE

    @property
    @override
    def native_current_temperature(self) -> float | None:
        """Return the temperature, which is an estimate without a room sensor."""
        return self.item.temp_c

    @property
    @override
    def current_humidity(self) -> float | None:
        """Return the humidity."""
        return self.item.humidity_percent

    @property
    @override
    def native_target_temperature(self) -> float | None:
        """Return the setpoint that counts now."""
        if self._house_mode is HVACMode.COOL:
            return self.item.cool_setpoint_c
        return self.item.heat_setpoint_c

    @property
    @override
    def native_target_temperature_low(self) -> float | None:
        """Return the temperature below which the room is heated."""
        return self.item.heat_setpoint_c

    @property
    @override
    def native_target_temperature_high(self) -> float | None:
        """Return the temperature above which the room is cooled."""
        return self.item.cool_setpoint_c

    @property
    @override
    def min_temp(self) -> float:
        """Return the lowest setpoint."""
        return self.item.min_setpoint_c

    @property
    @override
    def max_temp(self) -> float:
        """Return the highest setpoint."""
        return self.item.max_setpoint_c

    @override
    async def async_turn_on(self) -> None:
        """Turn the room on, if the house is doing something."""
        if (mode := self._house_mode) is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="nothing_to_turn_on"
            )
        await self.async_set_hvac_mode(mode)

    @override
    async def async_turn_off(self) -> None:
        """Turn the room off."""
        await self.async_set_hvac_mode(HVACMode.OFF)

    @override
    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Turn the room on or off."""
        await self._async_update(enabled=hvac_mode is not HVACMode.OFF)

    @override
    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Change setpoints, and turn the room on or off if asked to as well."""
        enabled: bool | None = None
        if (hvac_mode := kwargs.get(ATTR_HVAC_MODE)) is not None:
            if hvac_mode not in self.hvac_modes:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="mode_is_house_wide"
                )
            enabled = hvac_mode is not HVACMode.OFF
        is_cooling = self._house_mode is HVACMode.COOL
        target = kwargs.get(ATTR_TEMPERATURE)
        await self._async_update(
            enabled=enabled,
            heat_setpoint_c=kwargs.get(
                ATTR_TARGET_TEMP_LOW, None if is_cooling else target
            ),
            cool_setpoint_c=kwargs.get(
                ATTR_TARGET_TEMP_HIGH, target if is_cooling else None
            ),
        )

    async def _async_update(
        self,
        *,
        enabled: bool | None = None,
        heat_setpoint_c: float | None = None,
        cool_setpoint_c: float | None = None,
    ) -> None:
        """Change the room, show what it became, and say if part had no effect."""
        result = await self._async_command(
            self.coordinator.client.update_zone(
                self.item.id,
                enabled=enabled,
                heat_setpoint_c=heat_setpoint_c,
                cool_setpoint_c=cool_setpoint_c,
            )
        )
        self.coordinator.async_apply(result.zone)
        if result.ignored:
            reason = result.ignored[0].reason
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key=(
                    f"ignored_{reason}" if reason in IGNORED_REASONS else "ignored"
                ),
                translation_placeholders={"reason": reason},
            )
