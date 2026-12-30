"""Logs as one JSON object per line on stdout, as ingestion's ADR 0016.

Never the text of an exception: it can carry a URL with its password.
"""

import json
import logging
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime

_RESERVED = frozenset(
    vars(logging.LogRecord("", 0, "", 0, "", (), None)),
) | {"message", "asctime", "color_message"}

# What an adapter learned that belongs in the caller's log line.
_fields: ContextVar[dict[str, object] | None] = ContextVar("fields", default=None)


@contextmanager
def collected_fields() -> Iterator[dict[str, object]]:
    """Gather what is recorded in this context, for one log line."""
    fields: dict[str, object] = {}
    token = _fields.set(fields)
    try:
        yield fields
    finally:
        _fields.reset(token)


def record_fields(**fields: object) -> None:
    """Add to the line being gathered, if one is."""
    gathered = _fields.get()
    if gathered is not None:
        gathered.update(fields)


class JsonFormatter(logging.Formatter):
    """One JSON object per line, what was passed in `extra` under `context`."""

    def format(self, record: logging.LogRecord) -> str:
        """Render one record."""
        line: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        context = {
            key: value for key, value in vars(record).items() if key not in _RESERVED
        }
        if context:
            line["context"] = context
        return json.dumps(line, default=repr)


def configure() -> None:
    """Send every record to stdout as JSON. Safe to call twice."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    # `httpx`, under the Qdrant client, logs every request with the cluster's URL.
    logging.getLogger("httpx").setLevel(logging.WARNING)
