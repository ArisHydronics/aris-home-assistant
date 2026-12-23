"""Config flow for the Aris integration."""

from collections.abc import Mapping
from typing import Any, override

from aioaris import ArisAuthError, ArisClient, ArisError, ArisUnsupportedError, System
import probatio

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_API_TOKEN, CONF_HOST, CONF_PORT
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .const import DEFAULT_HOST, DEFAULT_PORT, DOMAIN, LOGGER

ADDRESS = {
    probatio.Required(CONF_HOST, default=DEFAULT_HOST): str,
    probatio.Required(CONF_PORT, default=DEFAULT_PORT): cv.port,
}
TOKEN = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))

USER_SCHEMA = probatio.Schema({**ADDRESS, probatio.Required(CONF_API_TOKEN): TOKEN})
TOKEN_SCHEMA = probatio.Schema({probatio.Required(CONF_API_TOKEN): TOKEN})
RECONFIGURE_SCHEMA = probatio.Schema(
    {**ADDRESS, probatio.Optional(CONF_API_TOKEN): TOKEN}
)


class ArisConfigFlow(ConfigFlow, domain=DOMAIN):
    """Connects to an Aris system with its address and an API token."""

    def __init__(self) -> None:
        """Start without a system that was found."""
        self._address: dict[str, Any] = {}
        self._found_errors: dict[str, str] = {}

    async def _async_try(
        self, data: Mapping[str, Any], errors: dict[str, str]
    ) -> System | None:
        """Read the system, or say in `errors` why that failed."""
        try:
            client = ArisClient(
                async_get_clientsession(self.hass),
                data[CONF_HOST],
                data[CONF_API_TOKEN],
                port=data[CONF_PORT],
            )
        except ValueError:
            errors[CONF_HOST] = "invalid_host"
            return None
        try:
            return await client.get_system()
        except ArisAuthError:
            errors[CONF_API_TOKEN] = "invalid_auth"
        except ArisUnsupportedError:
            errors["base"] = "needs_update"
        except ArisError:
            errors["base"] = "cannot_connect"
        except Exception:  # noqa: BLE001 - a surprise must not end the flow
            LOGGER.exception("Unexpected error")
            errors["base"] = "unknown"
        return None

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the address and the token."""
        errors: dict[str, str] = {}
        if user_input is not None and (
            system := await self._async_try(user_input, errors)
        ):
            await self.async_set_unique_id(system.id, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            return self.async_create_entry(title=system.name or "Aris", data=user_input)
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            errors=errors,
        )

    @override
    async def async_step_zeroconf(
        self, discovery_info: ZeroconfServiceInfo
    ) -> ConfigFlowResult:
        """Handle a system that announces itself."""
        if not (system_id := discovery_info.properties.get("system_id")):
            return self.async_abort(reason="not_aris")
        self._address = {
            CONF_HOST: discovery_info.host,
            CONF_PORT: discovery_info.port or DEFAULT_PORT,
        }
        await self.async_set_unique_id(system_id)
        self._abort_if_unique_id_configured(updates=self._address)
        self.context["title_placeholders"] = {"system_id": system_id}
        if not discovery_info.properties.get("api_version"):
            # Say so at once. The form works as soon as the system is updated.
            self._found_errors["base"] = "needs_update"
        return await self.async_step_zeroconf_confirm()

    async def async_step_zeroconf_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the token of a system that was found."""
        # Home Assistant asks for the form again when a person opens it.
        errors = self._found_errors if user_input is None else {}
        if user_input is not None:
            data = {**self._address, **user_input}
            if system := await self._async_try(data, errors):
                await self.async_set_unique_id(system.id, raise_on_progress=False)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title=system.name or "Aris", data=data)
        return self.async_show_form(
            step_id="zeroconf_confirm",
            data_schema=TOKEN_SCHEMA,
            errors=errors,
            description_placeholders={
                "system_id": str(self.unique_id),
                "host": self._address[CONF_HOST],
            },
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle a token that stopped working."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new token."""
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None and (
            system := await self._async_try({**entry.data, **user_input}, errors)
        ):
            await self.async_set_unique_id(system.id)
            self._abort_if_unique_id_mismatch()
            return self.async_update_reload_and_abort(entry, data_updates=user_input)
        return self.async_show_form(
            step_id="reauth_confirm", data_schema=TOKEN_SCHEMA, errors=errors
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the address, and the token if a new one is given."""
        errors: dict[str, str] = {}
        entry = self._get_reconfigure_entry()
        if user_input is not None and (
            system := await self._async_try({**entry.data, **user_input}, errors)
        ):
            await self.async_set_unique_id(system.id)
            self._abort_if_unique_id_mismatch()
            return self.async_update_reload_and_abort(entry, data_updates=user_input)
        address = user_input or {key: entry.data[key] for key in (CONF_HOST, CONF_PORT)}
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                RECONFIGURE_SCHEMA, address
            ),
            errors=errors,
        )
