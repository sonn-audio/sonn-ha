"""Keeps the state of a Sonn server, pushed over its event stream."""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
import logging
from typing import Any, Self

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import SonnClient, SonnConnectionError, SonnError
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

RECONNECT_MIN = 2
RECONNECT_MAX = 60
# A position further off than this is a jump, not the clock.
POSITION_TOLERANCE = 2

type SonnConfigEntry = ConfigEntry[SonnCoordinator]


@dataclass
class SonnZone:
    """A room, and when its position was read."""

    data: dict[str, Any]
    position: int = 0
    position_at: datetime = field(default_factory=dt_util.utcnow)

    @classmethod
    def read(cls, data: dict[str, Any]) -> Self:
        """Take a zone as the server sent it."""
        return cls(data, data.get("position") or 0)

    def expected_position(self) -> float:
        """Return where the clock should be now."""
        if self.data.get("state") != "playing":
            return self.position
        return self.position + (dt_util.utcnow() - self.position_at).total_seconds()


class SonnCoordinator(DataUpdateCoordinator[dict[int, SonnZone]]):
    """Holds the zones of one server."""

    config_entry: SonnConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: SonnConfigEntry, client: SonnClient
    ) -> None:
        """Initialize."""
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN)
        self.client = client
        self.inputs: list[dict[str, Any]] = []

    async def _async_update_data(self) -> dict[int, SonnZone]:
        try:
            zones, _ = await asyncio.gather(
                self.client.get("zones"), self._read_inputs()
            )
        except SonnError as err:
            raise UpdateFailed(f"Sonn does not answer: {err}") from err
        return self._read_zones(zones["zones"])

    async def _read_inputs(self) -> None:
        self.inputs = (await self.client.get("inputs"))["inputs"]

    @staticmethod
    def _read_zones(zones: list[dict[str, Any]]) -> dict[int, SonnZone]:
        return {zone["id"]: SonnZone.read(zone) for zone in zones}

    async def async_listen(self) -> None:
        """Follow the event stream, and connect again when it ends."""
        delay = RECONNECT_MIN
        while True:
            try:
                async for event in self.client.events():
                    delay = RECONNECT_MIN
                    await self._handle_event(event)
                error = SonnConnectionError("The event stream ended")
            except SonnError as err:
                error = err
            self.async_set_update_error(error)
            await asyncio.sleep(delay)
            delay = min(delay * 2, RECONNECT_MAX)

    async def _handle_event(self, event: dict[str, Any]) -> None:
        kind = event.get("type")
        if kind == "server.snapshot":
            # Inputs can have changed while we were away, and no event says so.
            try:
                await self._read_inputs()
            except SonnError as err:
                _LOGGER.debug("Could not read the inputs: %s", err)
            self.async_set_updated_data(self._read_zones(event["zones"]))
        elif kind == "zone.changed":
            zone = SonnZone.read(event["zone"])
            self.async_set_updated_data({**self.data, event["zone"]["id"]: zone})
        elif kind == "zone.progress":
            zone = self.data.get(event["id"])
            # Home Assistant runs the clock itself; only a jump is news.
            if zone and (
                abs(event["position"] - zone.expected_position()) > POSITION_TOLERANCE
            ):
                zone.position = event["position"]
                zone.position_at = dt_util.utcnow()
                self.async_update_listeners()
