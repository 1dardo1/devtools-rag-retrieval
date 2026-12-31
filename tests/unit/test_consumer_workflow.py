"""The consumer workflow gets what the command needs, and runs as approved."""

import re
from pathlib import Path

from pydantic_settings import BaseSettings

from rag_retrieval.config import CloudflareSettings, QdrantSettings, Settings

_WORKFLOW = Path(__file__).parents[2] / ".github" / "workflows" / "consumer.yml"


def _settings(*classes: type[BaseSettings]) -> set[str]:
    return {name.upper() for one in classes for name in one.model_fields}


def test_it_passes_every_setting_the_command_reads_from_a_secret() -> None:
    text = _WORKFLOW.read_text(encoding="utf-8")

    passed = dict(
        re.findall(r"^ +([A-Z_]+): \$\{\{ secrets\.([A-Z_]+) \}\}$", text, re.M)
    )

    assert set(passed) == _settings(Settings, CloudflareSettings, QdrantSettings)
    assert all(name == secret for name, secret in passed.items())


def test_runs_cannot_overlap_and_only_main_reaches_the_secrets() -> None:
    """The consumer's name is fixed, so two runs would share pending entries."""
    text = _WORKFLOW.read_text(encoding="utf-8")

    assert "concurrency:\n  group: consumer\n  cancel-in-progress: false\n" in text
    assert "    environment: consumer\n" in text
    assert "github.ref != 'refs/heads/main'" in text


def test_it_has_no_schedule_of_its_own() -> None:
    """A Cloudflare Worker starts it: GitHub drops most schedules (ADR 0011)."""
    text = _WORKFLOW.read_text(encoding="utf-8")

    assert "on:\n  workflow_dispatch:\n" in text
    assert "schedule:" not in text


def test_it_can_try_the_waiting_entries_now() -> None:
    text = _WORKFLOW.read_text(encoding="utf-8")

    assert "RETRY_WAITING: ${{ inputs.retry_waiting }}" in text
    assert "options+=(--retry-waiting)" in text
