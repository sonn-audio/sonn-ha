"""Rooms of a Sonn audio server in Home Assistant."""

from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceEntry

from .api import SonnClient
from .const import DOMAIN
from .coordinator import SonnConfigEntry, SonnCoordinator

PLATFORMS = [Platform.MEDIA_PLAYER]


async def async_setup_entry(hass: HomeAssistant, entry: SonnConfigEntry) -> bool:
    """Set up a server."""
    client = SonnClient(
        async_get_clientsession(hass), entry.data[CONF_HOST], entry.data[CONF_PORT]
    )
    coordinator = SonnCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_create_background_task(
        hass, coordinator.async_listen(), f"sonn events {entry.title}"
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SonnConfigEntry) -> bool:
    """Unload a server."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: SonnConfigEntry, device: DeviceEntry
) -> bool:
    """Allow a room to be removed once the server no longer has it."""
    return not any(
        (DOMAIN, f"{entry.unique_id}_{zone_id}") in device.identifiers
        for zone_id in entry.runtime_data.data
    )
