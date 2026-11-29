"""Tests share plain names through tests/helpers/, never conftest.py, which
pytest loads as a plugin, nor one another (inventory-tng-8i4.56)."""

import ast
from pathlib import Path
from typing import Final

import pytest

TESTS: Final = Path(__file__).parents[1]


def shared_from(source: str) -> set[str]:
    """The modules `source` imports that only pytest should load."""
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom):
            # `from . import test_x` and `from tests import conftest` too.
            names = [node.module or "", *(alias.name for alias in node.names)]
        elif isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        else:
            continue
        found |= {
            name
            for name in names
            if any(
                part == "conftest" or part.startswith("test_")
                for part in name.split(".")
            )
        }
    return found


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("from conftest import SentMail", {"conftest"}),
        ("from . import test_models", {"test_models"}),
        ("import tests.conftest", {"tests.conftest"}),
        ("from helpers.rows import add\nimport helpers.databases", set()),
    ],
)
def test_imports_of_what_only_pytest_loads_are_found(
    source: str, found: set[str]
) -> None:
    assert shared_from(source) == found


def test_no_test_imports_conftest_or_another_test() -> None:
    offending = {
        str(path.relative_to(TESTS)): shared
        for path in TESTS.rglob("*.py")
        if (shared := shared_from(path.read_text()))
    }
    assert offending == {}
