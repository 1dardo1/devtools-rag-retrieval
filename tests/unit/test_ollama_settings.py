import pytest
from pydantic import ValidationError

from rag_retrieval.config import OllamaSettings


def test_the_ollama_url_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OLLAMA_URL", raising=False)
    with pytest.raises(ValidationError):
        OllamaSettings()  # type: ignore[call-arg]

    monkeypatch.setenv("OLLAMA_URL", "http://localhost:11434")

    assert OllamaSettings().ollama_url == "http://localhost:11434"  # type: ignore[call-arg]
