"""A Sonn server to test against, over real HTTP."""

import asyncio
import json

from aiohttp import web
from aiohttp.test_utils import TestServer
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sonn.const import DOMAIN

SERVER_ID = "001122AABBCC"


def make_zone(zone_id, name, **changes):
    """Build a zone as the server sends it."""
    return {
        "id": zone_id,
        "name": name,
        "state": "stopped",
        "powerState": {"power": "off", "target": "off", "managed": False},
        "position": 0,
        "duration": 0,
        "volume": 20,
        "volumeLimits": {"max": 70, "default": 20, "step": 2},
        "muted": False,
        "repeat": "off",
        "shuffle": False,
        "transport": {"skip": False, "shuffle": False, "repeat": False},
        "track": None,
        "source": None,
        "group": None,
        **changes,
    }


PLAYING = {
    "state": "playing",
    "position": 43,
    "duration": 210,
    "transport": {"skip": True, "shuffle": True, "repeat": True},
    "track": {
        "title": "Song",
        "artist": "Artist",
        "album": "Album",
        "coverUrl": "http://x/c.jpg",
    },
    "source": {
        "kind": "track",
        "name": "Library",
        "id": "library://track/9",
        "seekable": True,
    },
}


class FakeSonn:
    """Answers reads from its attributes and writes down every command."""

    def __init__(self):
        """Initialize."""
        self.zones = [make_zone(3, "Kitchen", **PLAYING), make_zone(7, "Bedroom")]
        self.inputs = [{"id": "linein-1", "name": "Turntable"}]
        self.commands = []
        self.reads = {}
        self.answers = {}
        self.streams = []
        self.server = None

    async def handle(self, request):
        """Answer a request."""
        path = request.raw_path.split("?")[0].removeprefix("/api/v1/")
        if path == "events":
            return await self._events(request)
        if request.method != "GET":
            body = json.loads(await request.text() or "null")
            self.commands.append((request.method, path, body))
            status, answer = self.answers.get(path, (204, None))
            return (
                web.Response(status=204)
                if status == 204
                else web.json_response(answer, status=status)
            )
        reads = {
            "zones": {"zones": self.zones},
            "inputs": {"inputs": self.inputs},
            "audio-servers": {
                "selfId": SERVER_ID,
                "servers": [{"id": SERVER_ID, "name": "House", "self": True}],
            },
            **self.reads,
        }
        if path not in reads:
            return web.json_response({"error": "not-found"}, status=404)
        return web.json_response(reads[path])

    async def _events(self, request):
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await response.prepare(request)
        queue = asyncio.Queue()
        self.streams.append(queue)
        queue.put_nowait({"type": "server.snapshot", "zones": self.zones})
        while (event := await queue.get()) is not None:
            await response.write(
                f": keep-alive\n\ndata: {json.dumps(event)}\n\n".encode()
            )
        return response

    def push(self, event):
        """Send an event to everyone who listens."""
        for queue in self.streams:
            queue.put_nowait(event)

    def drop(self):
        """End every event stream."""
        self.push(None)
        self.streams.clear()


@pytest.fixture(autouse=True)
def custom_integrations(enable_custom_integrations, mock_async_zeroconf):
    """Load the integration from this repository."""


@pytest.fixture
async def sonn(socket_enabled):
    """Run a server."""
    fake = FakeSonn()
    app = web.Application()
    app.router.add_route("*", "/{path:.*}", fake.handle)
    fake.server = TestServer(app, host="127.0.0.1")
    await fake.server.start_server()
    yield fake
    fake.drop()
    await fake.server.close()


async def until(check):
    """Wait until something is so, for what comes in over a socket."""
    async with asyncio.timeout(5):
        while not check():
            await asyncio.sleep(0.01)


@pytest.fixture
async def entry(hass, sonn):
    """Set the server up in Home Assistant."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=SERVER_ID,
        title="House",
        data={"host": "127.0.0.1", "port": sonn.server.port},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await until(lambda: sonn.streams)
    yield entry
    await hass.config_entries.async_unload(entry.entry_id)
