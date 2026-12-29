"""Refuse a body too big or too slow to read (ADR 0014).

Pure ASGI, so `async def`: middleware is not a port, a use case or an endpoint
(ADR 0003). The body is small, so it is read here and handed on whole.
"""

import asyncio
from http import HTTPStatus

from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class _ClientGoneError(Exception):
    """The client left while sending."""


class BodyLimit:
    """Answer `413` to a body over `max_bytes`, `408` to one that is too slow."""

    def __init__(
        self, app: ASGIApp, max_bytes: int, deadline_seconds: float = 10
    ) -> None:
        """Take the application, the cap and how long the whole body may take."""
        self._app = app
        self._max_bytes = max_bytes
        self._deadline_seconds = deadline_seconds

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Guard one HTTP request."""
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        if self._declares_too_much(scope):
            await self._refuse(scope, receive, send)
            return
        try:
            async with asyncio.timeout(self._deadline_seconds):
                body = await self._read(receive)
        except TimeoutError:
            await self._give_up(scope, receive, send)
            return
        except _ClientGoneError:
            return
        if body is None:
            await self._refuse(scope, receive, send)
            return
        unread: list[Message] = [
            {"type": "http.request", "body": body, "more_body": False}
        ]

        async def replay() -> Message:
            return unread.pop() if unread else await receive()

        await self._app(scope, replay, send)

    async def _read(self, receive: Receive) -> bytes | None:
        """Read the whole body, or `None` once it is over the cap."""
        # A length can be absent or untrue, so the bytes are counted too.
        body = bytearray()
        more = True
        while more:
            message = await receive()
            if message["type"] != "http.request":
                raise _ClientGoneError
            body += message.get("body", b"")
            if len(body) > self._max_bytes:
                return None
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

    def _declares_too_much(self, scope: Scope) -> bool:
        length = dict(scope["headers"]).get(b"content-length", b"")
        return length.isdigit() and int(length) > self._max_bytes

    async def _refuse(self, scope: Scope, receive: Receive, send: Send) -> None:
        response = JSONResponse(
            {
                "code": "request_too_large",
                "detail": f"The request body is over {self._max_bytes} bytes.",
            },
            status_code=HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
        )
        await response(scope, receive, send)
