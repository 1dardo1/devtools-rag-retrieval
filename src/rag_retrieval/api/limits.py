"""How many questions are accepted, counted in memory (ADR 0014).

For the whole service, not per client. The counters restart with the process, so
the day's cap is soft.
"""

import math
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from http import HTTPStatus

_PER_MINUTE = 5
_PER_DAY = 100
# Of those, how many all guests together may ask.
_GUESTS_PER_DAY = 20
_IN_PROGRESS = 2
# Each upload can spend about 1% of the day's allowance (ADR 0017).
_UPLOADS_PER_DAY = 10
_GUEST_UPLOADS_PER_DAY = 5
# Refused ones included: reading a PDF costs time even if it is no use.
_UPLOAD_ATTEMPTS_PER_DAY = 50
_MINUTE = timedelta(minutes=1)


@dataclass(frozen=True, slots=True)
class Refusal:
    """Why a question is not accepted."""

    status: HTTPStatus
    code: str
    detail: str
    retry_after: int | None = None


def next_midnight(now: datetime) -> datetime:
    """Return the next 00:00 UTC, when the day's allowances renew."""
    today = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return today + timedelta(days=1)


def seconds_to_midnight(now: datetime) -> int:
    """Count the seconds to the next 00:00 UTC."""
    return math.ceil((next_midnight(now) - now).total_seconds())


class Limits:
    """Accept or refuse questions. Safe to share between threads."""

    def __init__(self, now: Callable[[], datetime]) -> None:
        """Take the clock."""
        self._now = now
        self._lock = threading.Lock()
        self._in_progress = 0
        self._last_minute: deque[datetime] = deque()
        self._day: date | None = None
        self._today = 0
        self._guests = 0

    def admit(self, *, guest: bool = False) -> Refusal | None:
        """Count a question in, or say why not. `release` follows each `None`."""
        with self._lock:
            now = self._now().astimezone(UTC)
            if now.date() != self._day:
                self._day, self._today, self._guests = now.date(), 0, 0
            while self._last_minute and now - self._last_minute[0] >= _MINUTE:
                self._last_minute.popleft()
            if self._in_progress >= _IN_PROGRESS:
                return Refusal(
                    HTTPStatus.SERVICE_UNAVAILABLE,
                    "busy",
                    "Too many questions are being answered. Try again shortly.",
                )
            if self._today >= _PER_DAY:
                return _too_many("Today's", seconds_to_midnight(now))
            if guest and self._guests >= _GUESTS_PER_DAY:
                return _too_many("Today's guest", seconds_to_midnight(now))
            if len(self._last_minute) >= _PER_MINUTE:
                wait = self._last_minute[0] + _MINUTE - now
                return _too_many("This minute's", math.ceil(wait.total_seconds()))
            self._in_progress += 1
            self._last_minute.append(now)
            self._today += 1
            self._guests += guest
            return None

    def release(self) -> None:
        """Count an accepted question as finished."""
        with self._lock:
            self._in_progress -= 1


class UploadLimits:
    """Accept or refuse uploads, one at a time. Safe to share between threads."""

    def __init__(self, now: Callable[[], datetime]) -> None:
        """Take the clock."""
        self._now = now
        self._lock = threading.Lock()
        self._busy = False
        self._day: date | None = None
        self._today = 0
        self._guests = 0
        self._attempts = 0

    def admit(self, *, guest: bool) -> Refusal | None:
        """Let an upload in, or say why not. `release` follows each `None`."""
        with self._lock:
            now = self._now().astimezone(UTC)
            if now.date() != self._day:
                self._day = now.date()
                self._today = self._guests = self._attempts = 0
            if self._busy:
                return Refusal(
                    HTTPStatus.SERVICE_UNAVAILABLE,
                    "busy",
                    "Another document is being read. Try again shortly.",
                )
            if (
                self._today >= _UPLOADS_PER_DAY
                or self._attempts >= _UPLOAD_ATTEMPTS_PER_DAY
                or (guest and self._guests >= _GUEST_UPLOADS_PER_DAY)
            ):
                return Refusal(
                    HTTPStatus.TOO_MANY_REQUESTS,
                    "too_many_uploads",
                    "Today's limit of uploaded documents is reached.",
                    seconds_to_midnight(now),
                )
            self._busy = True
            self._attempts += 1
            return None

    def release(self, *, guest: bool, counted: bool) -> None:
        """End an upload. One refused for what it is does not count."""
        with self._lock:
            self._busy = False
            self._today += counted
            self._guests += counted and guest


def _too_many(which: str, retry_after: int) -> Refusal:
    return Refusal(
        HTTPStatus.TOO_MANY_REQUESTS,
        "too_many_questions",
        f"{which} limit is reached.",
        retry_after,
    )
