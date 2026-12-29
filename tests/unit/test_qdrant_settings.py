import pytest
from pydantic import ValidationError

from rag_retrieval.config import QdrantSettings


def test_the_url_is_required_and_a_local_server_needs_no_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("QDRANT_URL", raising=False)
    monkeypatch.delenv("QDRANT_API_KEY", raising=False)
    with pytest.raises(ValidationError):
        QdrantSettings()  # type: ignore[call-arg]

    monkeypatch.setenv("QDRANT_URL", "http://localhost:6333")

    assert QdrantSettings().qdrant_api_key is None  # type: ignore[call-arg]
