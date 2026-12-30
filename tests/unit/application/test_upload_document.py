"""An uploaded document becomes answerable, or is refused before it costs."""

import uuid
from datetime import UTC, datetime

import pytest
from fakes import KeepingStore, LengthEmbeddings, ParagraphChunker

from rag_retrieval.application import upload_document
from rag_retrieval.application.upload_document import UploadDocument
from rag_retrieval.domain.errors import DocumentRefusal, DocumentRefused

_UNTIL = datetime(2027, 1, 2, tzinfo=UTC)


class _Reader:
    def read(self, content: bytes, enough: int) -> str:
        assert enough == upload_document.MAX_CHARACTERS
        return content.decode()


def _upload(store: KeepingStore) -> UploadDocument:
    return UploadDocument(_Reader(), ParagraphChunker(), LengthEmbeddings(), store)


def test_each_document_has_a_random_id_and_a_collection_of_its_own() -> None:
    store = KeepingStore()

    first, second = (_upload(store).execute(b"one\n\nthree", _UNTIL) for _ in range(2))

    assert store.until == _UNTIL
    assert first.document_id != second.document_id
    assert first.document_id.value.version == 4
    assert first.collection_id.value == first.document_id.value
    assert first.chunk_count == 2
    assert [chunk.text for chunk, _ in store.entries[first.document_id]] == [
        "one",
        "three",
    ]


def test_a_long_code_block_is_whole_unless_no_model_would_read_it() -> None:
    store = KeepingStore()
    code = "```" + "x" * 9_000

    whole = _upload(store).execute(code.encode(), _UNTIL)
    cut = _upload(store).execute((code * 3).encode(), _UNTIL)

    assert (whole.chunk_count, cut.chunk_count) == (1, 2)


def test_a_line_without_an_end_is_cut() -> None:
    store = KeepingStore()

    document = _upload(store).execute(b"x" * 9_000, _UNTIL)

    held = store.entries[document.document_id]
    assert [len(chunk.text) for chunk, _ in held] == [4_000, 4_000, 1_000]


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (b" \n\n ", DocumentRefusal.NO_TEXT),
        (b"x" * 200_001, DocumentRefusal.TOO_LONG),
        (b"x\n\n" * 401, DocumentRefusal.TOO_LONG),
    ],
)
def test_a_document_without_text_or_with_too_much_is_not_stored(
    content: bytes, reason: DocumentRefusal
) -> None:
    store = KeepingStore()

    with pytest.raises(DocumentRefused) as refused:
        _upload(store).execute(content, _UNTIL)

    assert refused.value.reason is reason
    assert not store.documents


def test_the_id_is_not_made_from_the_content() -> None:
    document = _upload(KeepingStore()).execute(b"text", _UNTIL)

    assert uuid.UUID(document.content_hash.value[:32]) != document.document_id.value
