"""Where Workers AI says why it refused: both Cloudflare adapters read it."""

import json
import logging

# A spent daily allowance, with status 429. From the errors page: never observed.
ALLOWANCE_SPENT = "3036"

_log = logging.getLogger(__name__)


def log_refusal(model: str, status: int, codes: set[str]) -> None:
    """Record what Cloudflare refused with: numbers only, never its text."""
    numbers = sorted(code for code in codes if code.isascii() and code.isdigit())
    _log.warning(
        "Cloudflare refused",
        extra={"model": model, "http_status": status, "codes": numbers},
    )


def log_unreachable(model: str, error: Exception) -> None:
    """Record that no answer came: only the error's class."""
    _log.warning(
        "Cloudflare did not answer",
        extra={"model": model, "error": type(error).__name__},
    )


def internal_codes(body: bytes) -> set[str]:
    """Read Cloudflare's codes from `errors[].code` or `error.code`."""
    try:
        answer = json.loads(body)
    except ValueError:
        return set()
    if not isinstance(answer, dict):
        return set()
    errors = answer.get("errors")
    found = errors if isinstance(errors, list) else []
    return {
        str(error.get("code"))
        for error in [*found, answer.get("error")]
        if isinstance(error, dict)
    }
