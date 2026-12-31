"""Config flow for Sonn."""

import asyncio
from typing import Any

import probatio
from zeroconf import ServiceStateChange, Zeroconf
from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo

from homeassistant.components import zeroconf
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigFlow,
    ConfigFlowResult,
)
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .api import SonnClient, SonnConnectionError, SonnError
from .const import DEFAULT_PORT, DOMAIN

SERVICE_TYPE = "_sonncore._tcp.local."
SEARCH_SECONDS = 3


class SonnConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a Sonn server, found on the network or typed in."""

    VERSION = 1

    _host: str
    _port: int
    _name: str

    async def _identify(self, host: str, port: int) -> tuple[str, str]:
        client = SonnClient(async_get_clientsession(self.hass), host, port)
        server_id = await client.server_id()
        return server_id, await client.server_name() or "Sonn"

    async def _search(self) -> dict[str, Any] | None:
        """Look for a server that was not added yet, to fill in its address."""
        aiozc = await zeroconf.async_get_async_instance(self.hass)
        names: asyncio.Queue[str] = asyncio.Queue()

        def found(
            zeroconf: Zeroconf,
            service_type: str,
            name: str,
            state_change: ServiceStateChange,
        ) -> None:
            if state_change is not ServiceStateChange.Removed:
                names.put_nowait(name)

        known = {entry.unique_id for entry in self._async_current_entries()}
        browser = AsyncServiceBrowser(aiozc.zeroconf, SERVICE_TYPE, handlers=[found])
        try:
            async with asyncio.timeout(SEARCH_SECONDS):
                while True:
                    info = AsyncServiceInfo(SERVICE_TYPE, await names.get())
                    if (
                        await info.async_request(aiozc.zeroconf, SEARCH_SECONDS * 1000)
                        and info.decoded_properties.get("id") not in known
                        and (addresses := info.parsed_scoped_addresses())
                    ):
                        return {
                            CONF_HOST: addresses[0],
                            CONF_PORT: info.port or DEFAULT_PORT,
                        }
        except TimeoutError:
            return None
        finally:
            await browser.async_cancel()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the address."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {
                CONF_HOST: user_input[CONF_HOST].strip(),
                CONF_PORT: user_input[CONF_PORT],
            }
            try:
                server_id, name = await self._identify(data[CONF_HOST], data[CONF_PORT])
            except SonnConnectionError:
                errors["base"] = "cannot_connect"
            except (SonnError, ValueError):
                errors["base"] = "invalid_response"
            else:
                await self.async_set_unique_id(server_id, raise_on_progress=False)
                if self.source == SOURCE_RECONFIGURE:
                    self._abort_if_unique_id_mismatch()
                    return self.async_update_reload_and_abort(
                        self._get_reconfigure_entry(), data_updates=data
                    )
                self._abort_if_unique_id_configured(updates=data)
                return self.async_create_entry(title=name, data=data)

        if user_input is not None:
            known = user_input
        elif self.source == SOURCE_RECONFIGURE:
            known = dict(self._get_reconfigure_entry().data)
        else:
            known = await self._search() or {CONF_PORT: DEFAULT_PORT}
        schema = probatio.Schema(
            {
                probatio.Required(CONF_HOST): str,
                probatio.Required(CONF_PORT): int,
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, known),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the address of a server."""
        return await self.async_step_user(user_input)

    async def async_step_zeroconf(
        self, discovery_info: ZeroconfServiceInfo
    ) -> ConfigFlowResult:
        """Handle a server found on the network."""
        self._host = discovery_info.host
        self._port = discovery_info.port or DEFAULT_PORT
        try:
            # Ask the server itself, so that a stale record cannot move an entry.
            server_id, self._name = await self._identify(self._host, self._port)
        except SonnConnectionError:
            return self.async_abort(reason="cannot_connect")
        except SonnError:
            return self.async_abort(reason="invalid_response")
        await self.async_set_unique_id(server_id)
        self._abort_if_unique_id_configured(
            updates={CONF_HOST: self._host, CONF_PORT: self._port}
        )
        self.context["title_placeholders"] = {"name": self._name}
        return await self.async_step_confirm()

    async def async_step_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm the server that was found."""
        if user_input is not None:
            return self.async_create_entry(
                title=self._name, data={CONF_HOST: self._host, CONF_PORT: self._port}
            )
        self._set_confirm_only()
        return self.async_show_form(
            step_id="confirm",
            description_placeholders={"name": self._name, "host": self._host},
        )
