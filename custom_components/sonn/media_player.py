"""A media player for every room of a Sonn server."""

from collections import OrderedDict
from datetime import datetime
from typing import Any

from homeassistant.components import media_source
from homeassistant.components.media_player import (
    ATTR_MEDIA_EXTRA,
    BrowseError,
    BrowseMedia,
    MediaPlayerDeviceClass,
    MediaPlayerEnqueue,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
    RepeatMode,
    SearchMedia,
    SearchMediaQuery,
    async_process_play_media_url,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import SonnError
from .browse import (
    FAVORITE_PREFIX,
    FAVORITES_ID,
    async_browse_favorites,
    async_browse_item,
    async_browse_root,
    async_search,
)
from .const import DOMAIN
from .coordinator import SonnConfigEntry, SonnCoordinator, SonnZone

PARALLEL_UPDATES = 0
MAX_COVERS = 2000

FEATURES = (
    MediaPlayerEntityFeature.PLAY
    | MediaPlayerEntityFeature.PAUSE
    | MediaPlayerEntityFeature.STOP
    | MediaPlayerEntityFeature.VOLUME_SET
    | MediaPlayerEntityFeature.VOLUME_STEP
    | MediaPlayerEntityFeature.VOLUME_MUTE
    | MediaPlayerEntityFeature.PLAY_MEDIA
    | MediaPlayerEntityFeature.MEDIA_ENQUEUE
    | MediaPlayerEntityFeature.MEDIA_ANNOUNCE
    | MediaPlayerEntityFeature.BROWSE_MEDIA
    | MediaPlayerEntityFeature.SEARCH_MEDIA
    | MediaPlayerEntityFeature.CLEAR_PLAYLIST
    | MediaPlayerEntityFeature.GROUPING
)
STATES = {
    "playing": MediaPlayerState.PLAYING,
    "paused": MediaPlayerState.PAUSED,
    "stopped": MediaPlayerState.IDLE,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SonnConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the rooms, and those that appear later."""
    coordinator = entry.runtime_data
    known: set[int] = set()

    @callback
    def add_new_zones() -> None:
        new = coordinator.data.keys() - known
        known.update(new)
        async_add_entities(SonnZonePlayer(coordinator, zone_id) for zone_id in new)

    add_new_zones()
    entry.async_on_unload(coordinator.async_add_listener(add_new_zones))


class SonnZonePlayer(CoordinatorEntity[SonnCoordinator], MediaPlayerEntity):
    """One room."""

    _attr_device_class = MediaPlayerDeviceClass.SPEAKER
    _attr_has_entity_name = True
    _attr_name = None

    def __init__(self, coordinator: SonnCoordinator, zone_id: int) -> None:
        """Initialize."""
        super().__init__(coordinator)
        self._zone_id = zone_id
        self._last = coordinator.data[zone_id]
        self._covers: OrderedDict[str, str] = OrderedDict()
        self._attr_unique_id = f"{coordinator.config_entry.unique_id}_{zone_id}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self._attr_unique_id)},
            manufacturer="Sonn",
            model="Room",
            name=self._last.data["name"],
            configuration_url=str(coordinator.client.origin / "ui/"),
        )

    # State

    @property
    def _zone(self) -> SonnZone:
        """Return the room, as it last was when the server no longer has it."""
        self._last = self.coordinator.data.get(self._zone_id, self._last)
        return self._last

    @property
    def _data(self) -> dict[str, Any]:
        return self._zone.data

    @property
    def _track(self) -> dict[str, Any]:
        return self._data.get("track") or {}

    @property
    def _source(self) -> dict[str, Any]:
        return self._data.get("source") or {}

    @property
    def _managed(self) -> bool:
        return bool((self._data.get("powerState") or {}).get("managed"))

    @property
    def available(self) -> bool:
        """Return whether the server answers and still has this room."""
        return super().available and self._zone_id in self.coordinator.data

    @property
    def supported_features(self) -> MediaPlayerEntityFeature:
        """Return what does something right now."""
        features = FEATURES
        transport = self._data.get("transport") or {}
        if transport.get("skip"):
            features |= (
                MediaPlayerEntityFeature.NEXT_TRACK
                | MediaPlayerEntityFeature.PREVIOUS_TRACK
            )
        if transport.get("shuffle"):
            features |= MediaPlayerEntityFeature.SHUFFLE_SET
        if transport.get("repeat"):
            features |= MediaPlayerEntityFeature.REPEAT_SET
        if self._source.get("seekable"):
            features |= MediaPlayerEntityFeature.SEEK
        if self.coordinator.inputs:
            features |= MediaPlayerEntityFeature.SELECT_SOURCE
        if self._managed:
            features |= (
                MediaPlayerEntityFeature.TURN_ON | MediaPlayerEntityFeature.TURN_OFF
            )
        return features

    @property
    def state(self) -> MediaPlayerState | None:
        """Return the state; off only where the server switches the power."""
        state = STATES.get(self._data["state"])
        if (
            state is MediaPlayerState.IDLE
            and self._managed
            and self._data["powerState"].get("power") == "off"
        ):
            return MediaPlayerState.OFF
        return state

    @property
    def volume_level(self) -> float:
        """Return the volume, the same number as in Sonn itself."""
        return self._data["volume"] / 100

    @property
    def volume_step(self) -> float:
        """Return the step the room is configured with."""
        return ((self._data.get("volumeLimits") or {}).get("step") or 1) / 100

    @property
    def is_volume_muted(self) -> bool:
        """Return whether the room is muted."""
        return bool(self._data.get("muted"))

    @property
    def shuffle(self) -> bool:
        """Return whether the queue is shuffled."""
        return bool(self._data.get("shuffle"))

    @property
    def repeat(self) -> RepeatMode:
        """Return the repeat mode; the names are the same."""
        return RepeatMode(self._data.get("repeat") or "off")

    @property
    def media_content_id(self) -> str | None:
        """Return the id that plays this again."""
        return self._source.get("id")

    @property
    def media_content_type(self) -> MediaType | None:
        """Return what kind of media plays."""
        if not self._source:
            return None
        return (
            MediaType.CHANNEL
            if self._source.get("kind") == "radio"
            else MediaType.MUSIC
        )

    @property
    def media_title(self) -> str | None:
        """Return the title."""
        return self._track.get("title")

    @property
    def media_artist(self) -> str | None:
        """Return the artist."""
        return self._track.get("artist")

    @property
    def media_album_name(self) -> str | None:
        """Return the album."""
        return self._track.get("album")

    @property
    def media_channel(self) -> str | None:
        """Return the station."""
        return (self._source.get("station") or {}).get("name")

    @property
    def media_image_url(self) -> str | None:
        """Return the cover; Home Assistant fetches it, so a local address works."""
        return self._track.get("coverUrl")

    @property
    def media_duration(self) -> int | None:
        """Return the length, None for a live stream."""
        return self._data.get("duration") or None

    @property
    def media_position(self) -> int | None:
        """Return the position when it was read."""
        return self._zone.position if self._track else None

    @property
    def media_position_updated_at(self) -> datetime | None:
        """Return when the position was read."""
        return self._zone.position_at if self._track else None

    @property
    def app_name(self) -> str | None:
        """Return the service or the input."""
        return self._source.get("name")

    @property
    def source_list(self) -> list[str]:
        """Return the inputs of the server."""
        return [source["name"] for source in self.coordinator.inputs]

    @property
    def source(self) -> str | None:
        """Return the input the room is on."""
        if self._source.get("kind") in ("linein", "external"):
            return self._source.get("name")
        return None

    @property
    def group_members(self) -> list[str]:
        """Return the rooms that play together, the room the music came from first."""
        group = self._data.get("group")
        if not group:
            return []
        members = sorted(group["members"], key=lambda zone: zone != group["origin"])
        return [
            entity_id
            for zone_id in members
            if (entity_id := self._entity_id_of(zone_id))
        ]

    def _entity_id_of(self, zone_id: int) -> str | None:
        return er.async_get(self.hass).async_get_entity_id(
            "media_player",
            DOMAIN,
            f"{self.coordinator.config_entry.unique_id}_{zone_id}",
        )

    # Commands

    async def _send(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> Any:
        """Send a command to the server; the new state comes back as an event."""
        try:
            return await self.coordinator.client.request(method, path, body)
        except SonnError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={"error": str(err)},
            ) from err

    async def _command(
        self, method: str, action: str, body: dict[str, Any] | None = None
    ) -> Any:
        return await self._send(method, f"zones/{self._zone_id}/{action}", body)

    async def async_turn_on(self) -> None:
        """Switch the room's power on."""
        await self._command("PUT", "power", {"power": "on"})

    async def async_turn_off(self) -> None:
        """Stop and switch the room's power off."""
        await self._command("PUT", "power", {"power": "off"})

    async def async_media_play(self) -> None:
        """Resume."""
        await self._command("POST", "play")

    async def async_media_pause(self) -> None:
        """Pause."""
        await self._command("POST", "pause")

    async def async_media_stop(self) -> None:
        """Stop."""
        await self._command("POST", "stop")

    async def async_media_next_track(self) -> None:
        """Go to the next track."""
        await self._command("POST", "next")

    async def async_media_previous_track(self) -> None:
        """Go to the previous track."""
        await self._command("POST", "previous")

    async def async_media_seek(self, position: float) -> None:
        """Go to a position."""
        await self._command("PUT", "position", {"position": int(position)})

    async def async_set_volume_level(self, volume: float) -> None:
        """Set the volume; the server keeps it under the room's maximum."""
        await self._command("PUT", "volume", {"volume": round(volume * 100)})

    async def async_volume_up(self) -> None:
        """Turn up one step, relative so that two presses never race."""
        await self._command("PUT", "volume", {"delta": round(self.volume_step * 100)})

    async def async_volume_down(self) -> None:
        """Turn down one step."""
        await self._command("PUT", "volume", {"delta": -round(self.volume_step * 100)})

    async def async_mute_volume(self, mute: bool) -> None:
        """Mute or unmute."""
        await self._command("PUT", "mute", {"muted": mute})

    async def async_set_shuffle(self, shuffle: bool) -> None:
        """Set shuffle."""
        await self._command("PUT", "shuffle", {"shuffle": shuffle})

    async def async_set_repeat(self, repeat: RepeatMode) -> None:
        """Set repeat."""
        await self._command("PUT", "repeat", {"repeat": repeat.value})

    async def async_clear_playlist(self) -> None:
        """Clear the queue."""
        await self._command("DELETE", "queue", {"all": True})

    async def async_select_source(self, source: str) -> None:
        """Put the room on an input."""
        for item in self.coordinator.inputs:
            if item["name"] == source:
                await self._command("PUT", "input", {"input": item["id"]})
                return
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="unknown_source",
            translation_placeholders={"source": source},
        )

    async def async_play_media(
        self,
        media_type: MediaType | str,
        media_id: str,
        enqueue: MediaPlayerEnqueue | None = None,
        announce: bool | None = None,
        **kwargs: Any,
    ) -> None:
        """Play something, add it to the queue, or announce it over the music."""
        if media_source.is_media_source_id(media_id):
            media = await media_source.async_resolve_media(
                self.hass, media_id, self.entity_id
            )
            media_id = media.url
        if media_id.startswith(("http://", "https://", "/")):
            media_id = async_process_play_media_url(self.hass, media_id)

        if announce:
            await self._announce(media_id, kwargs.get(ATTR_MEDIA_EXTRA) or {})
        elif media_id.startswith(FAVORITE_PREFIX):
            favorite = media_id.removeprefix(FAVORITE_PREFIX)
            if not favorite.isdecimal():
                raise ServiceValidationError(f"Not a favorite: {media_id}")
            await self._command("PATCH", "favorites", {"play": int(favorite)})
        elif enqueue is MediaPlayerEnqueue.ADD:
            await self._command("POST", "queue", {"uri": media_id})
        elif enqueue is MediaPlayerEnqueue.NEXT:
            await self._command("POST", "queue", {"uri": media_id, "next": True})
        elif enqueue is MediaPlayerEnqueue.PLAY and self._keeps_queue:
            await self._command("POST", "queue", {"uri": media_id, "next": True})
            await self._command("POST", "next")
        else:
            await self._command("POST", "play", {"uri": media_id})

    @property
    def _keeps_queue(self) -> bool:
        """Return whether a queue of the server's own is playing here."""
        return self._data["state"] != "stopped" and self._source.get("kind") == "track"

    async def _announce(self, url: str, extra: dict[str, Any]) -> None:
        if not url.startswith(("http://", "https://")):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="announce_needs_url"
            )
        body: dict[str, Any] = {"kind": "url", "url": url}
        if (volume := extra.get("announce_volume")) is not None:
            try:
                level = float(volume)
            except (TypeError, ValueError):
                level = -1
            if not 0 < level <= 1:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="announce_volume"
                )
            body["volume"] = round(level * 100)
        await self._command("POST", "alert", body)

    async def async_join_players(self, group_members: list[str]) -> None:
        """Let other rooms play what this one plays."""
        others = [
            zone_id
            for entity_id in group_members
            if (zone_id := self._zone_id_of(entity_id)) != self._zone_id
        ]
        if not others:
            return
        if self._data.get("group"):
            # Into the group that is there, which stays the same group.
            for zone_id in others:
                await self._send("POST", f"zones/{zone_id}/join/{self._zone_id}")
            return
        answer = await self._send(
            "POST",
            "groups",
            {"members": [self._zone_id, *others], "origin": self._zone_id},
        )
        if rejected := (answer or {}).get("rejected"):
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="join_rejected",
                translation_placeholders={"rejected": str(rejected)},
            )

    def _zone_id_of(self, entity_id: str) -> int:
        prefix = f"{self.coordinator.config_entry.unique_id}_"
        entry = er.async_get(self.hass).async_get(entity_id)
        if (
            entry is None
            or entry.platform != DOMAIN
            or not entry.unique_id.startswith(prefix)
        ):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="not_a_room",
                translation_placeholders={"entity_id": entity_id},
            )
        return int(entry.unique_id.removeprefix(prefix))

    async def async_unjoin_player(self) -> None:
        """Take the room out of its group."""
        await self._command("POST", "leave")

    # Browsing

    def _thumbnail(
        self, media_type: str, media_id: str, cover_url: str | None
    ) -> str | None:
        """Return a cover the browser can load, also when Home Assistant runs on https."""
        if not cover_url or cover_url.startswith("https://"):
            return cover_url
        self._covers[media_id] = cover_url
        self._covers.move_to_end(media_id)
        while len(self._covers) > MAX_COVERS:
            self._covers.popitem(last=False)
        return self.get_browse_image_url(media_type, media_id)

    async def async_get_browse_image(
        self,
        media_content_type: MediaType | str,
        media_content_id: str,
        media_image_id: str | None = None,
    ) -> tuple[bytes | None, str | None]:
        """Fetch a cover that was listed before."""
        if url := self._covers.get(media_content_id):
            return await self._async_fetch_image(url)
        return None, None

    async def async_browse_media(
        self,
        media_content_type: MediaType | str | None = None,
        media_content_id: str | None = None,
    ) -> BrowseMedia:
        """Browse the services of the server and the media of Home Assistant."""
        client = self.coordinator.client
        if not media_content_id:
            return await async_browse_root(
                client, self._thumbnail, await self._media_sources()
            )
        if media_source.is_media_source_id(media_content_id):
            return await media_source.async_browse_media(
                self.hass, media_content_id, content_filter=_is_audio
            )
        if media_content_id == FAVORITES_ID:
            return await async_browse_favorites(client, self._zone_id, self._thumbnail)
        return await async_browse_item(client, media_content_id, self._thumbnail)

    async def _media_sources(self) -> list[BrowseMedia]:
        try:
            root = await media_source.async_browse_media(
                self.hass, None, content_filter=_is_audio
            )
        except BrowseError:
            return []
        # Without a domain it is the list of sources itself, otherwise the only source.
        return list(root.children or []) if root.domain is None else [root]

    async def async_search_media(self, query: SearchMediaQuery) -> SearchMedia:
        """Search every service of the server."""
        return await async_search(self.coordinator.client, query, self._thumbnail)


def _is_audio(item: BrowseMedia) -> bool:
    return item.media_content_type.startswith("audio/")
