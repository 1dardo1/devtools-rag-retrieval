"""The page served at `/`: `page.html` and the headers it is served with.

It calls `POST /query` from the same origin. The content security policy lets
only its own script and style run, each named by its hash.
"""

import base64
import hashlib
import re
from pathlib import Path

PAGE = Path(__file__).with_name("page.html").read_text(encoding="utf-8")


def _source(tag: str) -> str:
    [inline] = re.findall(rf"<{tag}>(.*?)</{tag}>", PAGE, re.S)
    digest = base64.b64encode(hashlib.sha256(inline.encode()).digest()).decode()
    return f"{tag}-src 'sha256-{digest}'"


PAGE_HEADERS = {
    "Content-Security-Policy": "; ".join(
        (
            "default-src 'none'",
            _source("script"),
            _source("style"),
            "connect-src 'self'",
            "base-uri 'none'",
            "form-action 'none'",
            "frame-ancestors 'none'",
        )
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}
