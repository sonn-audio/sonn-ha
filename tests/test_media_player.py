"""Tests for the rooms."""

from unittest.mock import patch

import pytest

from homeassistant.components.media_player import MediaPlayerEntityFeature as Feature
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.setup import async_setup_component

from .conftest import PLAYING, make_zone, until

KITCHEN = "media_player.kitchen"
BEDROOM = "media_player.bedroom"


async def call(hass, service, entity_id=KITCHEN, **data):
    """Call a media player action."""
    await hass.services.async_call(
        "media_player", service, {"entity_id": entity_id, **data}, blocking=True
    )


async def test_state(hass, entry):
    """A room shows what the server says."""
    state = hass.states.get(KITCHEN)
    assert state.state == "playing"
    assert state.attributes["media_title"] == "Song"
    assert state.attributes["media_position"] == 43
    assert state.attributes["volume_level"] == 0.2
    assert state.attributes["source_list"] == ["Turntable"]
    features = state.attributes["supported_features"]
    assert features & Feature.SEEK and features & Feature.NEXT_TRACK
    assert not features & Feature.TURN_OFF
    assert hass.states.get(BEDROOM).state == "idle"


async def test_events(hass, sonn, entry):
    """Changes arrive by themselves, also a room that is new."""
    off = {"power": "off", "target": "off", "managed": True}
    sonn.push({"type": "zone.changed", "zone": make_zone(3, "Kitchen", powerState=off)})
    await until(lambda: hass.states.get(KITCHEN).state == "off")
    sonn.push({"type": "something.new"})
    sonn.push({"type": "zone.changed", "zone": make_zone(9, "Attic")})
    await until(lambda: hass.states.get("media_player.attic"))


async def test_progress(hass, sonn, entry):
    """The clock is no state change, a jump is."""
    before = hass.states.get(KITCHEN)
    sonn.push({"type": "zone.progress", "id": 3, "position": 44})
    sonn.push({"type": "zone.progress", "id": 3, "position": 120})
    await until(lambda: hass.states.get(KITCHEN).attributes["media_position"] != 43)
    after = hass.states.get(KITCHEN)
    assert after.attributes["media_position"] == 120
    assert (
        after.attributes["media_position_updated_at"]
        > before.attributes["media_position_updated_at"]
    )


async def test_reconnect(hass, sonn, entry):
    """A lost server makes the rooms unavailable until it is back."""
    with patch("custom_components.sonn.coordinator.RECONNECT_MIN", 0.3):
        sonn.zones = [make_zone(3, "Kitchen", state="paused")]
        # The first wait can still have the old length.
        sonn.drop()
        await until(lambda: hass.states.get(KITCHEN).state == "unavailable")
        await until(lambda: hass.states.get(KITCHEN).state == "paused")
    assert hass.states.get(BEDROOM).state == "unavailable"


@pytest.mark.parametrize(
    ("service", "data", "command"),
    [
        ("media_play", {}, ("POST", "zones/3/play", None)),
        ("media_pause", {}, ("POST", "zones/3/pause", None)),
        ("media_stop", {}, ("POST", "zones/3/stop", None)),
        ("media_next_track", {}, ("POST", "zones/3/next", None)),
        (
            "media_seek",
            {"seek_position": 90},
            ("PUT", "zones/3/position", {"position": 90}),
        ),
        (
            "volume_set",
            {"volume_level": 0.29},
            ("PUT", "zones/3/volume", {"volume": 29}),
        ),
        ("volume_down", {}, ("PUT", "zones/3/volume", {"delta": -2})),
        (
            "volume_mute",
            {"is_volume_muted": True},
            ("PUT", "zones/3/mute", {"muted": True}),
        ),
        (
            "shuffle_set",
            {"shuffle": True},
            ("PUT", "zones/3/shuffle", {"shuffle": True}),
        ),
        ("repeat_set", {"repeat": "one"}, ("PUT", "zones/3/repeat", {"repeat": "one"})),
        ("clear_playlist", {}, ("DELETE", "zones/3/queue", {"all": True})),
        (
            "select_source",
            {"source": "Turntable"},
            ("PUT", "zones/3/input", {"input": "linein-1"}),
        ),
        ("unjoin", {}, ("POST", "zones/3/leave", None)),
    ],
)
async def test_commands(hass, sonn, entry, service, data, command):
    """Every action is the matching command."""
    await call(hass, service, **data)
    assert sonn.commands == [command]


@pytest.mark.parametrize(
    ("extra", "commands"),
    [
        ({}, [("POST", "zones/3/play", {"uri": "b1.x"})]),
        ({"enqueue": "replace"}, [("POST", "zones/3/play", {"uri": "b1.x"})]),
        ({"enqueue": "add"}, [("POST", "zones/3/queue", {"uri": "b1.x"})]),
        (
            {"enqueue": "next"},
            [("POST", "zones/3/queue", {"uri": "b1.x", "next": True})],
        ),
        (
            {"enqueue": "play"},
            [
                ("POST", "zones/3/queue", {"uri": "b1.x", "next": True}),
                ("POST", "zones/3/next", None),
            ],
        ),
    ],
)
async def test_play_media(hass, sonn, entry, extra, commands):
    """Playing and queueing."""
    await call(
        hass, "play_media", media_content_id="b1.x", media_content_type="music", **extra
    )
    assert sonn.commands == commands


async def test_play_favorite(hass, sonn, entry):
    """A favourite is started by its own id."""
    await call(
        hass,
        "play_media",
        media_content_id="sonn:favorite:4",
        media_content_type="music",
    )
    assert sonn.commands == [("PATCH", "zones/3/favorites", {"play": 4})]


async def test_announce(hass, sonn, entry):
    """What Home Assistant says goes over the music, from an address Sonn can reach."""
    hass.config.internal_url = "http://192.168.1.5:8123"
    await call(
        hass,
        "play_media",
        media_content_id="/api/tts_proxy/abc.mp3",
        media_content_type="music",
        announce=True,
        extra={"announce_volume": 0.4},
    )
    assert sonn.commands == [
        (
            "POST",
            "zones/3/alert",
            {
                "kind": "url",
                "url": "http://192.168.1.5:8123/api/tts_proxy/abc.mp3",
                "volume": 40,
            },
        )
    ]


async def test_refused(hass, sonn, entry):
    """A refusal reaches the user with its reason."""
    sonn.answers["zones/3/play"] = (409, {"error": "nothing-playing"})
    with pytest.raises(HomeAssistantError, match="nothing-playing"):
        await call(hass, "media_play")


async def test_join(hass, sonn, entry):
    """Rooms alone become a group; into a group that is there a room joins."""
    sonn.answers["groups"] = (200, {"group": {}, "rejected": []})
    await call(hass, "join", group_members=[BEDROOM, KITCHEN])
    assert sonn.commands == [("POST", "groups", {"members": [3, 7], "origin": 3})]

    sonn.commands.clear()
    group = {"id": "g", "kind": "sonn", "members": [3, 9], "origin": 9, "volume": 20}
    attic = make_zone(9, "Attic", group=group)
    sonn.push({"type": "zone.changed", "zone": attic})
    await until(lambda: hass.states.get("media_player.attic"))
    zone = make_zone(3, "Kitchen", **{**PLAYING, "group": group})
    sonn.push({"type": "zone.changed", "zone": zone})
    await until(lambda: hass.states.get(KITCHEN).attributes["group_members"])
    assert hass.states.get(KITCHEN).attributes["group_members"] == [
        "media_player.attic",
        KITCHEN,
    ]
    await call(hass, "join", group_members=[BEDROOM])
    assert sonn.commands == [("POST", "zones/7/join/3", None)]


async def test_join_foreign(hass, entry):
    """A player that is no room of this server is refused."""
    with pytest.raises(ServiceValidationError):
        await call(hass, "join", group_members=["media_player.other"])


async def test_browse(hass, sonn, entry, hass_ws_client):
    """The services, a container with a local cover, and the favourites."""
    assert await async_setup_component(hass, "media_source", {})
    item = {"kind": "category", "name": "Radio", "browsable": True, "playable": False}
    sonn.reads["browse"] = {"items": [{**item, "id": "b1.c/x"}]}
    sonn.reads["browse/b1.c%2Fx"] = {
        "container": {**item, "id": "b1.c/x"},
        "items": [
            {
                "id": "b1.p",
                "name": "Two",
                "kind": "radio",
                "playable": True,
                "browsable": False,
                "coverUrl": "http://127.0.0.1/c.png",
            },
            {
                "id": "b1.q",
                "name": "Odd",
                "kind": "unheard-of",
                "playable": True,
                "browsable": True,
                "coverUrl": "https://x/c.png",
            },
        ],
        "total": 12,
    }
    sonn.reads["zones/3/favorites"] = {"items": [{"id": 4, "name": "Morning"}]}
    ws = await hass_ws_client(hass)

    async def browse(**where):
        await ws.send_json_auto_id(
            {"type": "media_player/browse_media", "entity_id": KITCHEN, **where}
        )
        answer = await ws.receive_json()
        assert answer["success"], answer
        return answer["result"]

    root = await browse()
    assert [c["title"] for c in root["children"]][:2] == ["Favorites", "Radio"]
    radio = await browse(media_content_id="b1.c/x", media_content_type="music")
    assert radio["title"] == "Radio"
    assert radio["not_shown"] == 10
    assert radio["children"][0]["thumbnail"].startswith("/api/media_player_proxy/")
    assert radio["children"][1]["thumbnail"] == "https://x/c.png"
    favorites = await browse(
        media_content_id="sonn:favorites", media_content_type="music"
    )
    assert favorites["children"][0]["media_content_id"] == "sonn:favorite:4"


async def test_search(hass, sonn, entry):
    """Search returns what every service found."""
    row = {"playable": True, "browsable": True, "artist": "ABBA"}
    sonn.reads["search"] = {
        "items": {
            "album": [{**row, "id": "a", "name": "Gold", "kind": "album"}],
            "track": [{**row, "id": "t", "name": "Waterloo", "kind": "track"}],
        }
    }
    answer = await hass.services.async_call(
        "media_player",
        "search_media",
        {"entity_id": KITCHEN, "search_query": "abba"},
        blocking=True,
        return_response=True,
    )
    assert [r.title for r in answer[KITCHEN].result] == [
        "Waterloo - ABBA",
        "Gold - ABBA",
    ]
