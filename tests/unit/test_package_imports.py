"""The first tests in the repository, and they are not a formality.

Under a src layout the suite runs against the installed distribution, not the
source tree, so these prove that `uv sync` built and installed the package: the
distribution is installed under its published name, and the package it provides
imports and says what it is for. Retrieval ADR 0002.
"""

import importlib
import importlib.metadata


def test_the_distribution_is_installed_under_its_published_name() -> None:
    assert importlib.metadata.version("devtools-rag-retrieval")


def test_the_package_imports_and_documents_itself() -> None:
    module = importlib.import_module("rag_retrieval")

    assert module.__doc__, "rag_retrieval should say what the service is for"
