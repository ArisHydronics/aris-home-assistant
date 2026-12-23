"""Tests of the config flow."""

from dataclasses import replace
from ipaddress import ip_address
from unittest.mock import AsyncMock, patch

from aioaris import (
    ArisApiError,
    ArisAuthError,
    ArisConnectionError,
    ArisUnsupportedError,
    State,
)
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.aris.const import DOMAIN
from homeassistant.config_entries import SOURCE_USER, SOURCE_ZEROCONF, ConfigFlowResult
from homeassistant.const import CONF_API_TOKEN, CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .conftest import ADDRESS, DATA

NEW_TOKEN = {CONF_API_TOKEN: "test-new-token"}

DISCOVERY = ZeroconfServiceInfo(
    ip_address=ip_address("192.0.2.20"),
    ip_addresses=[ip_address("192.0.2.20")],
    hostname="aris.local.",
    name="aris-test123._aris._tcp.local.",
    type="_aris._tcp.local.",
    port=8080,
    properties={"version": "v2026.12.0", "system_id": "TEST123", "api_version": "1"},
)
DISCOVERED = {CONF_HOST: "192.0.2.20", CONF_PORT: 8080}

FAILURES = pytest.mark.parametrize(
    ("failure", "errors"),
    [
        (ArisAuthError(), {CONF_API_TOKEN: "invalid_auth"}),
        (ArisConnectionError(), {"base": "cannot_connect"}),
        (ArisApiError(429, "too_many_requests", "Slow"), {"base": "cannot_connect"}),
        (ArisUnsupportedError(), {"base": "needs_update"}),
        (RuntimeError(), {"base": "unknown"}),
    ],
)


@pytest.fixture(autouse=True)
def no_setup(client: AsyncMock) -> object:
    """Only test the flow."""
    with (
        patch("custom_components.aris.async_setup_entry", return_value=None) as setup,
        patch("custom_components.aris.async_unload_entry", return_value=None),
    ):
        yield setup


async def _start(hass: HomeAssistant, **kwargs: object) -> ConfigFlowResult:
    source = SOURCE_ZEROCONF if kwargs else SOURCE_USER
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": source}, data=kwargs.get("discovery")
    )


async def test_user(hass: HomeAssistant, client: AsyncMock) -> None:
    """An address and a token set up a system."""
    result = await _start(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert not result["errors"]

    result = await hass.config_entries.flow.async_configure(result["flow_id"], DATA)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Test House"
    assert result["data"] == DATA
    assert result["result"].unique_id == "TEST123"
    assert client.class_mock.call_args.args[1:] == ("192.0.2.10", "test-control-token")
    assert client.class_mock.call_args.kwargs == {"port": 80}


@FAILURES
async def test_user_can_try_again(
    hass: HomeAssistant,
    client: AsyncMock,
    failure: Exception,
    errors: dict[str, str],
) -> None:
    """Each failure is explained, and the form still works after it."""
    client.get_system.side_effect = failure
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], DATA)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == errors

    client.get_system.side_effect = None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], DATA)
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_address_that_cannot_be_one(
    hass: HomeAssistant, client: AsyncMock
) -> None:
    """A web address in the host field is explained at that field."""
    client.class_mock.side_effect = ValueError
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], DATA)
    assert result["errors"] == {CONF_HOST: "invalid_host"}

    client.class_mock.side_effect = None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], DATA)
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_system_without_a_name(
    hass: HomeAssistant, client: AsyncMock, state: State
) -> None:
    """A house nobody named is called Aris."""
    client.get_system.return_value = replace(state.system, name=None)
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], DATA)
    assert result["title"] == "Aris"


async def test_user_already_configured(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """The same system cannot be added twice, whatever its address."""
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**DATA, CONF_HOST: "aris.local"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data == DATA


async def test_zeroconf(hass: HomeAssistant, client: AsyncMock) -> None:
    """A system that is found needs only a token, and its port is used."""
    result = await _start(hass, discovery=DISCOVERY)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "zeroconf_confirm"
    assert not result["errors"]
    assert result["description_placeholders"] == {
        "system_id": "TEST123",
        "host": "192.0.2.20",
    }

    client.get_system.side_effect = ArisAuthError
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], NEW_TOKEN
    )
    assert result["errors"] == {CONF_API_TOKEN: "invalid_auth"}

    client.get_system.side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], NEW_TOKEN
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Test House"
    assert result["data"] == {**DISCOVERED, **NEW_TOKEN}
    assert result["result"].unique_id == "TEST123"


async def test_zeroconf_without_a_port(hass: HomeAssistant) -> None:
    """A record without a port means the usual one."""
    result = await _start(hass, discovery=replace(DISCOVERY, port=None))
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], NEW_TOKEN
    )
    assert result["data"][CONF_PORT] == 80


async def test_zeroconf_system_that_needs_an_update(
    hass: HomeAssistant, client: AsyncMock
) -> None:
    """A system without API v1 says so at once, and works after its update."""
    old = replace(
        DISCOVERY, properties={"version": "v2026.07.0", "system_id": "TEST123"}
    )
    result = await _start(hass, discovery=old)
    assert result["errors"] == {"base": "needs_update"}
    # A person opens the card of the system that was found.
    result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "needs_update"}

    client.get_system.side_effect = ArisUnsupportedError
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], NEW_TOKEN
    )
    assert result["errors"] == {"base": "needs_update"}

    client.get_system.side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], NEW_TOKEN
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_zeroconf_something_else(hass: HomeAssistant) -> None:
    """A record without a system id is not a system."""
    result = await _start(hass, discovery=replace(DISCOVERY, properties={}))
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_aris"


async def test_zeroconf_known_system_moved(
    hass: HomeAssistant, entry: MockConfigEntry
) -> None:
    """A new address of a known system is saved."""
    result = await _start(hass, discovery=DISCOVERY)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data == {**DATA, **DISCOVERED}


async def test_zeroconf_finished_by_hand(hass: HomeAssistant) -> None:
    """Adding a system by hand ends the discovery of the same one."""
    await _start(hass, discovery=DISCOVERY)
    result = await _start(hass)
    await hass.config_entries.flow.async_configure(result["flow_id"], DATA)
    await hass.async_block_till_done()
    assert not hass.config_entries.flow.async_progress()
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


@FAILURES
async def test_reauth(
    hass: HomeAssistant,
    client: AsyncMock,
    entry: MockConfigEntry,
    failure: Exception,
    errors: dict[str, str],
) -> None:
    """A new token replaces the old one, after any failure."""
    result = await entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"

    client.get_system.side_effect = failure
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], NEW_TOKEN
    )
    assert result["errors"] == errors

    client.get_system.side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], NEW_TOKEN
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data == {**ADDRESS, **NEW_TOKEN}


async def test_reauth_with_another_system(
    hass: HomeAssistant, client: AsyncMock, entry: MockConfigEntry, state: State
) -> None:
    """A token of another system at the same address changes nothing."""
    client.get_system.return_value = replace(state.system, id="OTHER")
    result = await entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], NEW_TOKEN
    )
    assert result["reason"] == "unique_id_mismatch"
    assert entry.data == DATA


@FAILURES
async def test_reconfigure(
    hass: HomeAssistant,
    client: AsyncMock,
    entry: MockConfigEntry,
    failure: Exception,
    errors: dict[str, str],
) -> None:
    """The address can change and keep the token, after any failure."""
    result = await entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"

    client.get_system.side_effect = failure
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], DISCOVERED
    )
    assert result["errors"] == errors

    client.get_system.side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], DISCOVERED
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {**DATA, **DISCOVERED}


async def test_reconfigure_token(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """A read token can be replaced by one that controls."""
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**ADDRESS, **NEW_TOKEN}
    )
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {**ADDRESS, **NEW_TOKEN}


async def test_reconfigure_with_another_system(
    hass: HomeAssistant, client: AsyncMock, entry: MockConfigEntry, state: State
) -> None:
    """The address of another system changes nothing."""
    client.get_system.return_value = replace(state.system, id="OTHER")
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], DISCOVERED
    )
    assert result["reason"] == "unique_id_mismatch"
    assert entry.data == DATA
