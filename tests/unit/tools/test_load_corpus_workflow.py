"""The workflow that loads the corpus fails when the loader does."""

from pathlib import Path

_WORKFLOW = Path(__file__).parents[3] / ".github" / "workflows" / "load-corpus.yml"


def _text() -> str:
    return _WORKFLOW.read_text(encoding="utf-8")


def test_piping_the_output_does_not_hide_a_failure() -> None:
    assert "set -euo pipefail\n" in _text()


def test_another_collection_name_can_be_given() -> None:
    text = _text()
    assert "      collection_name:\n" in text
    assert "COLLECTION_NAME: ${{ inputs.collection_name }}" in text
    assert 'args+=(--collection-name "$COLLECTION_NAME")' in text


def test_the_checkout_leaves_no_token_behind() -> None:
    assert "persist-credentials: false" in _text()
