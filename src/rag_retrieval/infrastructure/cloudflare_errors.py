"""Where Workers AI says why it refused: both Cloudflare adapters read it."""

import json

# A spent daily allowance, with status 429. From the errors page: never observed.
ALLOWANCE_SPENT = "3036"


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
