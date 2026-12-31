"""Client for the public HTTP API of a Sonn server (/api/v1)."""

from collections.abc import AsyncIterator
import json
from typing import Any
from urllib.parse import quote

from aiohttp import ClientError, ClientSession, ClientTimeout
from yarl import URL

from .const import CLIENT_NAME

COMMAND_TIMEOUT = ClientTimeout(total=20)
# The server sends a keep-alive every 25 seconds, so a longer silence is a dead connection.
EVENTS_TIMEOUT = ClientTimeout(total=None, sock_connect=10, sock_read=60)
# A snapshot of a whole house is one line, longer than aiohttp's default line limit.
CHUNK_SIZE = 65536


class SonnError(Exception):
    """The server refused a request."""

    def __init__(self, code: str, message: str | None = None) -> None:
        """Keep the server's error code beside the readable text."""
        super().__init__(message or code)
        self.code = code


class SonnConnectionError(SonnError):
    """The server did not answer."""

    def __init__(self, message: str) -> None:
        """Initialize."""
        super().__init__("unreachable", message)


def encode_id(item_id: str) -> str:
    """Encode an opaque id for use as one path segment."""
    return quote(item_id, safe="")


class SonnClient:
    """Talks to one Sonn server."""

    def __init__(self, session: ClientSession, host: str, port: int) -> None:
        """Initialize."""
        self._session = session
        self.origin = URL.build(scheme="http", host=host, port=port)

    def _url(self, path: str) -> URL:
        return URL(f"{str(self.origin).rstrip('/')}/api/v1/{path}", encoded=True)

    async def request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        params: dict[str, str | int] | None = None,
    ) -> Any:
        """Send a request and return the decoded answer, None when it has no body."""
        url = self._url(path)
        if params:
            url = url.with_query(params)
        try:
            async with self._session.request(
                method, url, json=body, timeout=COMMAND_TIMEOUT
            ) as response:
                text = await response.text()
                status = response.status
        except (ClientError, TimeoutError) as err:
            raise SonnConnectionError(str(err) or type(err).__name__) from err

        try:
            data = json.loads(text) if text else None
        except ValueError as err:
            raise SonnError("invalid-response", f"HTTP {status}") from err
        if status >= 400:
            answer = data if isinstance(data, dict) else {}
            raise SonnError(
                str(answer.get("error") or f"http-{status}"), answer.get("message")
            )
        return data

    async def get(self, path: str, **params: str | int) -> Any:
        """Read something."""
        return await self.request("GET", path, params=params or None)

    async def server_id(self) -> str:
        """Return the stable identity of the server."""
        data = await self.get("audio-servers")
        server_id = data.get("selfId") if isinstance(data, dict) else None
        if not server_id:
            raise SonnError("invalid-response", "The server did not say who it is")
        return str(server_id)

    async def server_name(self) -> str | None:
        """Return the configured name of the server."""
        for server in (await self.get("audio-servers")).get("servers", []):
            if server.get("self"):
                return server.get("name")
        return None

    async def events(self) -> AsyncIterator[dict[str, Any]]:
        """Yield events until the connection ends."""
        url = self._url("events").with_query(client=CLIENT_NAME)
        try:
            async with self._session.get(url, timeout=EVENTS_TIMEOUT) as response:
                if response.status != 200:
                    raise SonnConnectionError(f"HTTP {response.status}")
                buffer = bytearray()
                async for chunk in response.content.iter_chunked(CHUNK_SIZE):
                    buffer += chunk
                    *lines, rest = buffer.split(b"\n")
                    buffer = bytearray(rest)
                    for line in lines:
                        if not line.startswith(b"data:"):
                            continue
                        try:
                            event = json.loads(line[5:])
                        except ValueError:
                            continue
                        if isinstance(event, dict):
                            yield event
        except (ClientError, TimeoutError) as err:
            raise SonnConnectionError(str(err) or type(err).__name__) from err
