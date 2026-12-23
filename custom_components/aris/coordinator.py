"""Keeps the state of one Aris system up to date."""

import asyncio
from collections.abc import Iterator
from contextlib import aclosing
from datetime import timedelta
from random import uniform
from typing import Final, cast, override

from aioaris import (
    ArisAuthError,
    ArisClient,
    ArisError,
    ArisUnsupportedError,
    BufferTank,
    HeatPump,
    HeatPumpEnergy,
    HotWater,
    PumpStation,
    RoomUnit,
    State,
    Update,
    Zone,
)
from yarl import URL

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
    UpdateFailedUnreachable,
)

from .const import DOMAIN, LOGGER

type ArisConfigEntry = ConfigEntry[ArisCoordinator]
type Item = (
    Zone | HotWater | HeatPump | HeatPumpEnergy | RoomUnit | PumpStation | BufferTank
)

FIRST_RETRY: Final = timedelta(seconds=5)
LAST_RETRY: Final = timedelta(minutes=1)

# Nothing announces that a room or a piece of equipment was removed, or that the
# API token was deleted. Connecting again now and then finds out.
RECONNECT_INTERVAL: Final = timedelta(hours=1)

# What each item is in ids, which must never change, and what kind of device it is.
_KINDS: Final[dict[type[Item], tuple[str, str]]] = {
    Zone: ("zone", "Room"),
    HotWater: ("hot_water", "Hot water tank"),
    HeatPump: ("heat_pump", "Heat pump"),
    HeatPumpEnergy: ("heat_pump", "Heat pump"),
    RoomUnit: ("room_unit", "Room unit"),
    PumpStation: ("pump_station", "Pump station"),
    BufferTank: ("buffer_tank", "Buffer tank"),
}


def _items(state: State) -> Iterator[Item]:
    yield from state.zones
    yield from state.hot_water
    yield from state.equipment.heat_pumps
    yield from state.energy.heat_pumps
    yield from state.equipment.room_units
    yield from state.equipment.pump_stations
    yield from state.equipment.buffer_tanks


class ArisCoordinator(DataUpdateCoordinator[State]):
    """Reads the system once, then follows it over its WebSocket."""

    config_entry: ArisConfigEntry
    hub_id: str

    def __init__(
        self, hass: HomeAssistant, entry: ArisConfigEntry, client: ArisClient
    ) -> None:
        """Prepare to follow the system."""
        super().__init__(hass, LOGGER, config_entry=entry, name=entry.title)
        self.client = client
        self.system_id = cast("str", entry.unique_id)
        self.items: dict[tuple[type[Item], str], Item] = {}
        self._registered: object = None

    @override
    async def _async_update_data(self) -> State:
        """Read everything, which is done once at the start."""
        try:
            state = await self.client.get_state()
        except ArisAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except ArisUnsupportedError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="needs_update"
            ) from err
        except ArisError as err:
            raise UpdateFailedUnreachable(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
                translation_placeholders={"error": str(err)},
            ) from err
        self._async_take_in(state)
        return state

    async def async_listen(self) -> None:
        """Follow the system until the entry is unloaded or the token is refused."""
        retry = FIRST_RETRY
        was_steady = False
        while True:
            try:
                async with (
                    asyncio.timeout(RECONNECT_INTERVAL.total_seconds()),
                    aclosing(self.client.updates()) as updates,
                ):
                    async for update in updates:
                        # A system that has just started may not list everything
                        # yet, so only one that was up for a while is believed.
                        if was_steady and isinstance(update, State):
                            was_steady = False
                            if self._async_remove_missing(update):
                                return
                        retry = FIRST_RETRY
                        self._async_set_state(self.data.apply(update))
            except TimeoutError:
                was_steady = True
                continue
            except ArisAuthError as err:
                self._async_lost(err)
                self.config_entry.async_start_reauth(self.hass)
                return
            except ArisError as err:
                self._async_lost(err)
            was_steady = False
            await asyncio.sleep(retry.total_seconds() * uniform(0.5, 1))
            retry = min(retry * 2, LAST_RETRY)

    @callback
    def async_apply(self, update: Update) -> None:
        """Show what a command changed without waiting for the WebSocket."""
        # While that is down, one answer does not make the rest current.
        if self.last_update_success:
            self._async_set_state(self.data.apply(update))

    @callback
    def _async_set_state(self, state: State) -> None:
        if not self.last_update_success:
            LOGGER.info("Connected to %s again", self.name)
        self._async_take_in(state)
        self.async_set_updated_data(state)

    @callback
    def _async_lost(self, err: ArisError) -> None:
        """Make every entity unavailable, and log it once."""
        if not self.last_update_success:
            return
        LOGGER.info("Lost the connection to %s: %s", self.name, err)
        self.last_update_success = False
        self.async_update_listeners()

    @callback
    def _async_take_in(self, state: State) -> None:
        """Index the items by id, and register devices that are new or renamed."""
        self.items = {(type(item), item.id): item for item in _items(state)}
        described = (
            state.system.name,
            state.system.version,
            [(key, item.name) for key, item in self.items.items()],
        )
        if described == self._registered:
            return
        self._registered = described

        registry = dr.async_get(self.hass)
        data = self.config_entry.data
        self.hub_id = registry.async_get_or_create_from_info(
            config_entry_id=self.config_entry.entry_id,
            device_info=dr.DeviceInfo(
                identifiers={(DOMAIN, self.system_id)},
                name=state.system.name or "Aris",
                manufacturer="Aris",
                sw_version=state.system.version,
                configuration_url=str(
                    URL.build(scheme="http", host=data[CONF_HOST], port=data[CONF_PORT])
                ),
            ),
        ).id
        for item in self.items.values():
            registry.async_get_or_create_from_info(
                config_entry_id=self.config_entry.entry_id,
                device_info=self.device_info(item),
            )

    @callback
    def _async_remove_missing(self, state: State) -> bool:
        """Remove the devices of items that are gone, and start over if any were."""
        present = {
            (DOMAIN, self.system_id),
            *((DOMAIN, self.item_id(item)) for item in _items(state)),
        }
        registry = dr.async_get(self.hass)
        entry_id = self.config_entry.entry_id
        missing = [
            device
            for device in dr.async_entries_for_config_entry(registry, entry_id)
            if not device.identifiers & present
        ]
        for device in missing:
            registry.async_remove_device(device.id)
        if missing:
            self.hass.config_entries.async_schedule_reload(entry_id)
        return bool(missing)

    def item_id(self, item: Item) -> str:
        """Return what identifies an item, from ids that never change."""
        return f"{self.system_id}_{_KINDS[type(item)][0]}_{item.id}"

    def device_info(self, item: Item) -> dr.DeviceInfo:
        """Describe the device of an item."""
        return dr.DeviceInfo(
            identifiers={(DOMAIN, self.item_id(item))},
            name=item.name,
            model=_KINDS[type(item)][1],
            via_device_id=self.hub_id,
        )
