"""Logs as one JSON object per line on stdout, as ingestion's ADR 0016.

Never the text of an exception: it can carry a URL with its password.
"""

import json
import logging
import sys
from datetime import UTC, datetime

_RESERVED = frozenset(
    vars(logging.LogRecord("", 0, "", 0, "", (), None)),
) | {"message", "asctime"}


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
