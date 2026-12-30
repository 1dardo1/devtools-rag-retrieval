"""Print the text of the PDF on standard input. ADR 0017.

`main` is only ever run by `uploaded_file`, in a process of its own whose one
argument is `enough`. It stops after the page that passes `ENOUGH` characters, and
fails, with a traceback, on a PDF it cannot read.
"""

import io
import resource
import sys
from typing import BinaryIO

from pypdf import PdfReader

_MAX_MEMORY_BYTES = 300 * 1024 * 1024


def text_of(pdf: BinaryIO, enough: int) -> str:
    """Return the pages' text, a blank line between them."""
    pages: list[str] = []
    length = 0
    for page in PdfReader(pdf).pages:
        pages.append(page.extract_text())
        length += len(pages[-1])
        if length > enough:
            break
    # One page alone can hold far more.
    return "\n\n".join(pages)[: enough + 1]


def main() -> None:
    """Limit this process, then read."""
    resource.setrlimit(resource.RLIMIT_AS, (_MAX_MEMORY_BYTES, _MAX_MEMORY_BYTES))
    text = text_of(io.BytesIO(sys.stdin.buffer.read()), int(sys.argv[1]))
    # A PDF can name characters that do not exist; they are not worth failing for.
    sys.stdout.buffer.write(text.encode("utf-8", errors="replace"))
