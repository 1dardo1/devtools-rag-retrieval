"""The workflow that evaluates shows what it got, and keeps no token."""

from pathlib import Path

_WORKFLOW = Path(__file__).parents[3] / ".github" / "workflows" / "evaluate.yml"


def test_the_report_is_shown_however_the_run_ended() -> None:
    assert "        if: ${{ always() }}\n" in _WORKFLOW.read_text(encoding="utf-8")


def test_the_checkout_leaves_no_token_behind() -> None:
    assert "persist-credentials: false" in _WORKFLOW.read_text(encoding="utf-8")
