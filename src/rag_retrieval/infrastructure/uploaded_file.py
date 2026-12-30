"""The text of an uploaded file: UTF-8 text, or a PDF that holds text. ADR 0017.

A PDF is read in a process of its own, with a limit of time and memory: one made
for it can otherwise hold up or bring down the service. That process is given no
environment, so none of the service's secrets.
"""

import subprocess
import sys

from rag_retrieval.domain.errors import DocumentRefusal, DocumentRefused

_TIMEOUT_SECONDS = 20.0
_COMMAND = "from rag_retrieval.infrastructure.pdf_text import main; main()"


class UploadedFileReader:
    """A `DocumentReader` that goes by the content, never by the file's name."""

    def __init__(self, timeout: float = _TIMEOUT_SECONDS) -> None:
        """Take how long a PDF may take to be read."""
        self._timeout = timeout

    def read(self, content: bytes, enough: int) -> str:
        """Return the text, or raise `DocumentRefused`."""
        if content.startswith(b"%PDF-"):
            return self._read_pdf(content, enough)
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise DocumentRefused(DocumentRefusal.UNSUPPORTED) from None
        if "\0" in text:
            raise DocumentRefused(DocumentRefusal.UNSUPPORTED)
        return text

    def _read_pdf(self, content: bytes, enough: int) -> str:
        try:
            finished = subprocess.run(  # noqa: S603  # a fixed command
                [sys.executable, "-I", "-c", _COMMAND, str(enough)],
                input=content,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env={},
                timeout=self._timeout,
                check=True,
            )
        except subprocess.CalledProcessError, subprocess.TimeoutExpired:
            # Without the cause, which holds the document.
            raise DocumentRefused(DocumentRefusal.UNREADABLE) from None
        return finished.stdout.decode("utf-8")
