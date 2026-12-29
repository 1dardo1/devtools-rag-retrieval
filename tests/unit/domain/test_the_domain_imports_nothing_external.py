"""The domain imports only the standard library and itself (principle 2).

Adapted from ingestion's guard of the same name. It parses the source, so a
`TYPE_CHECKING` import counts; a dynamic import by string is not seen.
"""

import ast
import sys
from pathlib import Path

_DOMAIN = Path(__file__).resolve().parents[3] / "src" / "rag_retrieval" / "domain"


def _external_imports(source: str) -> list[str]:
    names: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.append(node.module)
    return [
        name
        for name in names
        if name.partition(".")[0] not in sys.stdlib_module_names
        and not f"{name}.".startswith("rag_retrieval.domain.")
    ]


def test_the_domain_imports_nothing_external() -> None:
    modules = sorted(_DOMAIN.rglob("*.py"))
    violations = {
        module.name: found
        for module in modules
        if (found := _external_imports(module.read_text(encoding="utf-8")))
    }

    assert modules, f"found no modules under {_DOMAIN}, so this proves nothing"
    assert not violations


def test_the_guard_can_actually_see_an_external_import() -> None:
    source = """\
import os, pydantic
from rag_retrieval.domain.values import Query
from rag_retrieval.application import answer_query
from . import values
if TYPE_CHECKING:
    from rag_contracts.events import DocumentIngested
"""

    assert _external_imports(source) == [
        "pydantic",
        "rag_retrieval.application",
        "rag_contracts.events",
    ]
