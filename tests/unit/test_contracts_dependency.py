"""The contracts package resolves, installs and is typed.

Retrieval consumes `DocumentIngested` and never restates it (principle 6). These
prove the pinned Git dependency reached the environment, and that `mypy --strict`
accepts the import, which it only does when `py.typed` is in the wheel: `v0.2.0`
has none. Retrieval ADR 0002.
"""

import importlib.metadata
import importlib.resources

from rag_contracts.events import DocumentIngested


def test_the_contracts_distribution_is_installed_under_its_published_name() -> None:
    assert importlib.metadata.version("devtools-rag-contracts")


def test_the_event_this_service_consumes_comes_from_the_contracts_package() -> None:
    assert DocumentIngested.__module__.startswith("rag_contracts.")


def test_the_contracts_package_ships_py_typed() -> None:
    assert importlib.resources.files("rag_contracts").joinpath("py.typed").is_file()
