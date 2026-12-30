import pytest
from pydantic import ValidationError

from rag_retrieval.config import CloudflareSettings


def test_both_are_required_and_the_token_does_not_show(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CLOUDFLARE_ACCOUNT_ID", raising=False)
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    with pytest.raises(ValidationError):
        CloudflareSettings()  # type: ignore[call-arg]

    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "account")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "hunter2")

    assert "hunter2" not in repr(CloudflareSettings())  # type: ignore[call-arg]
