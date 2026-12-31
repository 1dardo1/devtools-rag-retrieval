"""`GET /allowance`: whether the day's free allowance is spent. No key. ADR 0014.

What the last question found out is used while it is recent. Otherwise the provider is
asked, with one short text: once in ten minutes at most, however often this is asked.
One request asks at a time, and the others get what was known before.
"""

import logging
import threading
from collections.abc import Callable
from datetime import datetime, timedelta

from fastapi import APIRouter
from pydantic import BaseModel

from rag_retrieval.api.limits import next_midnight
from rag_retrieval.domain.errors import AnswerUnavailable, UnavailableReason

_log = logging.getLogger("rag_retrieval.api")

_KEPT_FOR = timedelta(minutes=10)


class AllowanceResponse(BaseModel):
    """Whether it is spent and, if so, when the provider says it renews."""

    spent: bool
    renews_at: datetime | None


class Allowance:
    """Know whether the allowance is spent. Safe to share between threads."""

    def __init__(
        self, now: Callable[[], datetime], probe: Callable[[], object]
    ) -> None:
        """Take the clock and something cheap that a spent allowance refuses."""
        self._now = now
        self._probe = probe
        self._asking = threading.Lock()
        self._known: tuple[datetime, bool] | None = None

    def record(self, *, spent: bool) -> None:
        """Remember what a question has just found out."""
        self._known = (self._now(), spent)

    def is_spent(self) -> bool:
        """Say whether it is spent. If nobody knows, it is not said to be."""
        known = self._known
        if known is not None and self._now() - known[0] < _KEPT_FOR:
            return known[1]
        if self._asking.acquire(blocking=False):
            try:
                self.record(spent=self._ask())
            finally:
                self._asking.release()
        return self._known is not None and self._known[1]

    def _ask(self) -> bool:
        try:
            self._probe()
        except AnswerUnavailable as error:
            return error.reason is UnavailableReason.ALLOWANCE_SPENT
        except Exception as error:  # the page works without it
            _log.warning("allowance not read", extra={"error": type(error).__name__})
        return False


def allowance_router(allowance: Allowance, now: Callable[[], datetime]) -> APIRouter:
    """Build the route."""
    router = APIRouter()

    @router.get("/allowance", response_model=AllowanceResponse)
    def read() -> AllowanceResponse:
        spent = allowance.is_spent()
        renews_at = next_midnight(now()) if spent else None
        return AllowanceResponse(spent=spent, renews_at=renews_at)

    return router
