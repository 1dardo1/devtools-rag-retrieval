"""Refuse a body too big or too slow to read (ADR 0014).

Pure ASGI, so `async def`: middleware is not a port, a use case or an endpoint
(ADR 0003). The body is small, so it is read here and handed on whole. One path
may have a larger body, which is only kept in memory for a request that is
allowed it: for any other it is read and dropped (ADR 0017).
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from http import HTTPStatus

from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class _ClientGoneError(Exception):
    """The client left while sending."""


@dataclass(frozen=True, slots=True)
class LargerBody:
    """A path whose body may be larger, for the headers `allowed` accepts."""

    path: str
    max_bytes: int
    deadline_seconds: float
    allowed: Callable[[dict[bytes, bytes]], bool]


_LARGER_AT_ONCE = 2


class BodyLimit:
    """Answer `413` to a body over `max_bytes`, `408` to one that is too slow."""

    def __init__(
        self,
        app: ASGIApp,
        max_bytes: int,
        deadline_seconds: float = 10,
        larger: LargerBody | None = None,
    ) -> None:
        """Take the application, the cap and how long the whole body may take."""
        self._app = app
        self._max_bytes = max_bytes
        self._deadline_seconds = deadline_seconds
        self._larger = larger
        self._in_hand = 0

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Guard one HTTP request."""
        larger = self._larger
        if scope["type"] != "http" or larger is None or scope["path"] != larger.path:
            await self._guard(scope, receive, send)
        elif not larger.allowed(dict(scope["headers"])):
            await self._guard(scope, receive, send, larger, keep=False)
        elif self._in_hand >= _LARGER_AT_ONCE:
            await self._busy(scope, receive, send)
        else:
            self._in_hand += 1
            try:
                await self._guard(scope, receive, send, larger)
            finally:
                self._in_hand -= 1

    async def _guard(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
        larger: LargerBody | None = None,
        *,
        keep: bool = True,
    ) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        max_bytes, seconds = self._max_bytes, self._deadline_seconds
        if larger is not None:
            max_bytes, seconds = larger.max_bytes, larger.deadline_seconds
        length = dict(scope["headers"]).get(b"content-length", b"")
        if length.isdigit() and int(length) > max_bytes:
            await self._refuse(max_bytes, scope, receive, send)
            return
        try:
            async with asyncio.timeout(seconds):
                body = await self._read(receive, max_bytes, keep=keep)
        except TimeoutError:
            await self._give_up(scope, receive, send)
            return
        except _ClientGoneError:
            return
        if body is None:
            await self._refuse(max_bytes, scope, receive, send)
            return
        unread: list[Message] = [
            {"type": "http.request", "body": body, "more_body": False}
        ]

        async def replay() -> Message:
            return unread.pop() if unread else await receive()

        await self._app(scope, replay, send)

    async def _read(
        self, receive: Receive, max_bytes: int, *, keep: bool
    ) -> bytes | None:
        """Read the whole body, or `None` once it is over the cap."""
        # A length can be absent or untrue, so the bytes are counted too.
        body = bytearray()
        length = 0
        more = True
        while more:
            message = await receive()
            if message["type"] != "http.request":
                raise _ClientGoneError
            piece = message.get("body", b"")
            length += len(piece)
            if length > max_bytes:
                return None
            if keep:
                body += piece
            more = message.get("more_body", False)
        return bytes(body)

    async def _give_up(self, scope: Scope, receive: Receive, send: Send) -> None:
        response = JSONResponse(
            {
                "code": "request_timeout",
                "detail": "The request body did not arrive in time.",
            },
            status_code=HTTPStatus.REQUEST_TIMEOUT,
            # So the server drops the connection instead of waiting on it.
            headers={"Connection": "close"},
        )
        await response(scope, receive, send)

    async def _busy(self, scope: Scope, receive: Receive, send: Send) -> None:
        response = JSONResponse(
            {
                "code": "busy",
                "detail": "Other documents are being read. Try again shortly.",
            },
            status_code=HTTPStatus.SERVICE_UNAVAILABLE,
            headers={"Connection": "close"},
        )
        await response(scope, receive, send)

    async def _refuse(
        self, max_bytes: int, scope: Scope, receive: Receive, send: Send
    ) -> None:
        response = JSONResponse(
            {
                "code": "request_too_large",
                "detail": f"The request body is over {max_bytes} bytes.",
            },
            status_code=HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
        )
        await response(scope, receive, send)
