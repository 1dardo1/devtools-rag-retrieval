"""The contracts package is installed at its pinned tag, and typed.

This service consumes `DocumentIngested` and must never restate its fields
(`docs/ARCHITECTURE.md`, principle 6), so the test only imports it. That is
enough to prove what this pull request is about: the Git pin resolves, the
package installs, and `mypy --strict` accepts the import, which needs the
`py.typed` that `v0.2.0` lacked.
"""

import importlib.metadata

from rag_contracts.events import DocumentIngested


def test_the_event_this_service_consumes_is_importable() -> None:
    assert isinstance(DocumentIngested, type)


def test_the_installed_contracts_package_is_not_the_untyped_release() -> None:
    assert importlib.metadata.version("devtools-rag-contracts") != "0.2.0"
