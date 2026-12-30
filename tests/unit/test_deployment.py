"""The deployment files give the query API every setting it reads."""

import re
from pathlib import Path

from pydantic_settings import BaseSettings

from rag_retrieval.config import CloudflareSettings, QdrantSettings, QuerySettings

_ROOT = Path(__file__).parents[2]
_SECRETS = {
    "QUERY_COLLECTION_ID",
    "QUERY_API_KEY",
    "QUERY_GUEST_KEY",
    "CLOUDFLARE_ACCOUNT_ID",
    "CLOUDFLARE_API_TOKEN",
    "QDRANT_URL",
    "QDRANT_API_KEY",
}


def _read(name: str) -> str:
    return (_ROOT / name).read_text(encoding="utf-8")


def _settings(*classes: type[BaseSettings]) -> set[str]:
    return {name.upper() for one in classes for name in one.model_fields}


_READ_BY_THE_API = _settings(QuerySettings, CloudflareSettings, QdrantSettings)


def test_render_declares_every_setting_and_holds_no_secret() -> None:
    declared = dict(
        re.findall(r"- key: (\w+)\n +(sync: false|value: \S+)", _read("render.yaml"))
    )

    assert set(declared) == _READ_BY_THE_API | {"PORT"}
    assert {name for name, how in declared.items() if how == "sync: false"} == _SECRETS
    assert declared["EMBEDDING_PROVIDER"] == "value: cloudflare"


def test_compose_gives_the_app_every_setting_from_outside_the_file() -> None:
    compose = _read("compose.yaml")

    given = dict(re.findall(r"^      ([A-Z_]+): (\S.*)$", compose, re.M))

    # A local Qdrant needs no key.
    assert set(given) == _READ_BY_THE_API - {"QDRANT_API_KEY"}
    for name in ("CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN"):
        assert given[name].startswith("${" + name + ":?")


def test_the_image_copies_every_file_the_manifest_points_at() -> None:
    """The build backend reads `pyproject.toml`, not the `Dockerfile`."""
    manifest = _read("pyproject.toml")
    named = re.findall(
        r'^readme = "(.+)"$|^license = \{ file = "(.+)" \}', manifest, re.M
    )
    copied = " ".join(re.findall(r"^COPY (.+)$", _read("Dockerfile"), re.M))

    assert len(named) == 2
    for readme, licence in named:
        assert (readme or licence) in copied
