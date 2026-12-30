"""What text is found in an uploaded file, and which files are refused."""

import io
import resource
import sys
from types import SimpleNamespace

import pytest
from pdfs import pdf

from rag_retrieval.domain.errors import DocumentRefusal, DocumentRefused
from rag_retrieval.infrastructure import pdf_text
from rag_retrieval.infrastructure.uploaded_file import UploadedFileReader


def _refusal(content: bytes, reader: UploadedFileReader) -> DocumentRefusal:
    with pytest.raises(DocumentRefused) as refused:
        reader.read(content, 1000)
    return refused.value.reason


def test_text_is_read_as_utf_8_with_or_without_a_mark() -> None:
    reader = UploadedFileReader()

    assert reader.read("canción".encode(), 1000) == "canción"
    assert reader.read("canción".encode("utf-8-sig"), 1000) == "canción"


@pytest.mark.parametrize("content", ["canción".encode("latin-1"), b"PK\x00\x01"])
def test_what_is_neither_text_nor_pdf_is_refused(content: bytes) -> None:
    assert _refusal(content, UploadedFileReader()) is DocumentRefusal.UNSUPPORTED


def test_a_pdf_is_read_page_by_page_in_its_own_process() -> None:
    text = UploadedFileReader().read(pdf("Page one", "Page two"), 1000)

    assert text == "Page one\n\nPage two"


def test_a_pdf_that_is_damaged_or_takes_too_long_is_refused() -> None:
    damaged = b"%PDF-1.4\nnothing else"

    assert _refusal(damaged, UploadedFileReader()) is DocumentRefusal.UNREADABLE
    hurried = UploadedFileReader(timeout=0.001)
    assert _refusal(pdf("text"), hurried) is DocumentRefusal.UNREADABLE


def test_reading_stops_after_the_page_that_is_enough() -> None:
    held = io.BytesIO(pdf("one", "two", "three"))

    assert pdf_text.text_of(held, 7) == "one\n\ntwo"


def test_a_page_is_cut_once_there_is_enough() -> None:
    assert pdf_text.text_of(io.BytesIO(pdf("a long page")), 4) == "a lon"


def test_the_process_limits_its_memory_before_it_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    limits: list[tuple[int, tuple[int, int]]] = []
    written = io.BytesIO()
    monkeypatch.setattr(
        resource, "setrlimit", lambda what, value: limits.append((what, value))
    )
    monkeypatch.setattr(sys, "argv", ["pdf_text", "1000"])
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(pdf("text"))))
    monkeypatch.setattr(sys, "stdout", SimpleNamespace(buffer=written))

    pdf_text.main()

    assert [what for what, _ in limits] == [resource.RLIMIT_AS]
    assert written.getvalue() == b"text"
