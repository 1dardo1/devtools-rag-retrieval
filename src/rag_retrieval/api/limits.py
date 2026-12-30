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
_MINUTE = timedelta(minutes=1)


@dataclass(frozen=True, slots=True)
class Refusal:
    """Why a question is not accepted."""

    status: HTTPStatus
    code: str
    detail: str
    retry_after: int | None = None


def seconds_to_midnight(now: datetime) -> int:
    """Count the seconds to 00:00 UTC, when the day's allowances renew."""
    today = now.astimezone(UTC)
    midnight = today.replace(hour=0, minute=0, second=0, microsecond=0)
    return math.ceil((midnight + timedelta(days=1) - today).total_seconds())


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


def _too_many(which: str, retry_after: int) -> Refusal:
    return Refusal(
        HTTPStatus.TOO_MANY_REQUESTS,
        "too_many_questions",
        f"{which} limit is reached.",
        retry_after,
    )
