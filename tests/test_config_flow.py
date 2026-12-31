"""Tests for adding a server."""

from ipaddress import ip_address
from unittest.mock import AsyncMock, patch

import pytest

from homeassistant.config_entries import SOURCE_USER, SOURCE_ZEROCONF
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .conftest import SERVER_ID


@pytest.fixture(autouse=True)
def search():
    """Find nothing on the network, unless a test says otherwise."""
    with patch(
        "custom_components.sonn.config_flow.SonnConfigFlow._search",
        AsyncMock(return_value=None),
    ) as mock:
        yield mock


def found(port, address="127.0.0.1"):
    """Build what zeroconf reports."""
    return ZeroconfServiceInfo(
        ip_address=ip_address(address),
        ip_addresses=[ip_address(address)],
        port=port,
        hostname="sonn.local.",
        type="_sonncore._tcp.local.",
        name="House._sonncore._tcp.local.",
        properties={"id": SERVER_ID, "api": "/api/v1"},
    )


async def test_user(hass, sonn):
    """A typed address becomes an entry under the server's own id and name."""
    flow = await hass.config_entries.flow.async_init(
        "sonn", context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"host": "127.0.0.1", "port": sonn.server.port}
    )
    assert result["type"] == "create_entry"
    assert result["title"] == "House"
    assert result["result"].unique_id == SERVER_ID
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(result["result"].entry_id)


async def test_user_cannot_connect(hass, socket_enabled):
    """An address where nothing listens gives the form back."""
    flow = await hass.config_entries.flow.async_init(
        "sonn", context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"host": "127.0.0.1", "port": 1}
    )
    assert result["errors"] == {"base": "cannot_connect"}


async def test_zeroconf(hass, sonn):
    """A server that was found only needs a confirmation."""
    result = await hass.config_entries.flow.async_init(
        "sonn", context={"source": SOURCE_ZEROCONF}, data=found(sonn.server.port)
    )
    assert result["step_id"] == "confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(result["result"].entry_id)


async def test_zeroconf_known(hass, sonn, entry):
    """A server that is already there is not offered again."""
    result = await hass.config_entries.flow.async_init(
        "sonn", context={"source": SOURCE_ZEROCONF}, data=found(sonn.server.port)
    )
    assert result["reason"] == "already_configured"


async def test_reconfigure_other_server(hass, sonn, entry):
    """An entry cannot be pointed at a different server."""
    hass.config_entries.async_update_entry(entry, unique_id="OTHER")
    flow = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"host": "127.0.0.1", "port": sonn.server.port}
    )
    assert result["reason"] == "unique_id_mismatch"


async def test_user_fills_in_what_is_found(hass, search):
    """The address of a server on the network stands in the form already."""
    search.return_value = {"host": "192.168.1.5", "port": 7091}
    flow = await hass.config_entries.flow.async_init(
        "sonn", context={"source": SOURCE_USER}
    )
    suggested = {
        str(key): key.description["suggested_value"]
        for key in flow["data_schema"].schema
    }
    assert suggested == {"host": "192.168.1.5", "port": 7091}
