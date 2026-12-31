"""Turns what a Sonn server lists into Home Assistant's media browser."""

from collections.abc import Callable
from typing import Any

from homeassistant.components.media_player import (
    BrowseError,
    BrowseMedia,
    MediaClass,
    MediaType,
    SearchError,
    SearchMedia,
    SearchMediaQuery,
)

from .api import SonnClient, SonnError, encode_id

PAGE = 500
SEARCH_LIMIT = 25
FAVORITES_ID = "sonn:favorites"
FAVORITE_PREFIX = "sonn:favorite:"

KINDS: dict[str, tuple[MediaClass, MediaType]] = {
    "track": (MediaClass.TRACK, MediaType.TRACK),
    "album": (MediaClass.ALBUM, MediaType.ALBUM),
    "artist": (MediaClass.ARTIST, MediaType.ARTIST),
    "playlist": (MediaClass.PLAYLIST, MediaType.PLAYLIST),
    "radio": (MediaClass.CHANNEL, MediaType.CHANNEL),
    "show": (MediaClass.PODCAST, MediaType.PODCAST),
    "episode": (MediaClass.EPISODE, MediaType.EPISODE),
}
# Every other kind, also one we do not know yet, is something to open.
FOLDER = (MediaClass.DIRECTORY, MediaType.MUSIC)

type Thumbnail = Callable[[str, str, str | None], str | None]


def _item(item: dict[str, Any], thumbnail: Thumbnail) -> BrowseMedia:
    media_class, media_type = KINDS.get(item.get("kind", ""), FOLDER)
    title = item.get("name") or ""
    if item.get("artist") and item.get("kind") in ("track", "album"):
        title = f"{title} - {item['artist']}"
    return BrowseMedia(
        media_class=media_class,
        media_content_id=item["id"],
        media_content_type=media_type,
        title=title,
        can_play=bool(item.get("playable")),
        can_expand=bool(item.get("browsable")),
        thumbnail=thumbnail(media_type, item["id"], item.get("coverUrl")),
    )


async def async_browse_root(
    client: SonnClient, thumbnail: Thumbnail, extra: list[BrowseMedia]
) -> BrowseMedia:
    """List the services, with the room's favourites before them."""
    try:
        data = await client.get("browse")
    except SonnError as err:
        raise BrowseError(str(err)) from err
    favorites = BrowseMedia(
        media_class=MediaClass.DIRECTORY,
        media_content_id=FAVORITES_ID,
        media_content_type=MediaType.MUSIC,
        title="Favorites",
        can_play=False,
        can_expand=True,
    )
    return BrowseMedia(
        media_class=MediaClass.DIRECTORY,
        media_content_id="",
        media_content_type="",
        title="Sonn",
        can_play=False,
        can_expand=True,
        can_search=True,
        children=[favorites, *(_item(i, thumbnail) for i in data["items"]), *extra],
    )


async def async_browse_favorites(
    client: SonnClient, zone_id: int, thumbnail: Thumbnail
) -> BrowseMedia:
    """List the favourites of a room."""
    try:
        data = await client.get(f"zones/{zone_id}/favorites", limit=PAGE)
    except SonnError as err:
        raise BrowseError(str(err)) from err
    children = [
        BrowseMedia(
            media_class=MediaClass.MUSIC,
            media_content_id=f"{FAVORITE_PREFIX}{item['id']}",
            media_content_type=MediaType.MUSIC,
            title=item.get("name") or "",
            can_play=True,
            can_expand=False,
            thumbnail=thumbnail(
                MediaType.MUSIC, f"{FAVORITE_PREFIX}{item['id']}", item.get("coverUrl")
            ),
        )
        for item in data["items"]
    ]
    return BrowseMedia(
        media_class=MediaClass.DIRECTORY,
        media_content_id=FAVORITES_ID,
        media_content_type=MediaType.MUSIC,
        title="Favorites",
        can_play=False,
        can_expand=True,
        children=children,
    )


async def async_browse_item(
    client: SonnClient, item_id: str, thumbnail: Thumbnail
) -> BrowseMedia:
    """Open one container."""
    try:
        data = await client.get(f"browse/{encode_id(item_id)}", limit=PAGE)
    except SonnError as err:
        raise BrowseError(str(err)) from err
    container = data.get("container") or {}
    result = _item(
        {"browsable": True, "kind": "folder", **container, "id": item_id}, thumbnail
    )
    result.children = [_item(item, thumbnail) for item in data["items"]]
    result.not_shown = max(0, (data.get("total") or 0) - len(result.children))
    return result


async def async_search(
    client: SonnClient, query: SearchMediaQuery, thumbnail: Thumbnail
) -> SearchMedia:
    """Search every service."""
    wanted = [
        kind
        for kind, (media_class, media_type) in KINDS.items()
        if media_class in (query.media_filter_classes or ())
        or (not query.media_filter_classes and query.media_content_type == media_type)
    ]
    params: dict[str, str | int] = {"q": query.search_query, "limit": SEARCH_LIMIT}
    if len(wanted) == 1:
        params["kind"] = wanted[0]
    try:
        found = (await client.get("search", **params))["items"]
    except SonnError as err:
        raise SearchError(str(err)) from err
    kinds = wanted or [*KINDS, *(kind for kind in found if kind not in KINDS)]
    return SearchMedia(
        result=[_item(i, thumbnail) for kind in kinds for i in found.get(kind, [])]
    )
