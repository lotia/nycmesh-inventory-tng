"""A server's limit is read where it is held, never written again
(docs/decisions/0024). Refused: a browser test setting a `*_MAX` or `*_MIN`
constant to a number, as it reads the box's data-most-characters instead
(frontend/browser-tests/most-characters.ts); a doc or template, other than a
decision record, giving the name limit as "200 characters". Not checked: a
Python test's `"x" * 201`, as such numbers are as often amounts as lengths;
Ruff's PLR2004 and review catch those."""

import re
from pathlib import Path
from typing import Final

import pytest

from inventory_tng.core.local_env import CLONE
from inventory_tng.models.names import NAME_MAX

from helpers.clone_files import holding
from helpers.source import TEMPLATES

pytestmark = pytest.mark.clone

BROWSER_TESTS: Final = CLONE / "frontend" / "browser-tests"
DECISIONS: Final = CLONE / "docs" / "decisions"
LIMIT_WRITTEN: Final = re.compile(
    r"\b(?:const|let|var)\s+[A-Z0-9_]*_(?:MAX|MIN)\s*(?::\s*\w+\s*)?=[\s(]*\d"
)
NAME_LIMIT_SAID: Final = re.compile(rf"\b{NAME_MAX}\s+characters\b")


def test_browser_tests_read_limits_from_the_page(
    clone_files: dict[Path, str],
) -> None:
    specs = {
        path: text
        for path, text in clone_files.items()
        if path.is_relative_to(BROWSER_TESTS) and path.suffix == ".ts"
    }
    assert specs
    assert holding(specs, LIMIT_WRITTEN) == []


def test_docs_name_the_limit_not_its_value(clone_files: dict[Path, str]) -> None:
    docs = {
        path: text
        for path, text in clone_files.items()
        if not path.is_relative_to(DECISIONS)
        and (path.suffix == ".md" or path.is_relative_to(TEMPLATES))
    }
    assert any(path.is_relative_to(TEMPLATES) for path in docs)
    assert holding(docs, NAME_LIMIT_SAID) == []


@pytest.mark.parametrize(
    "text",
    [
        "const NAME_MAX = 200;",
        "export const USERNAME_MAX = 64;",
        "const PASSWORD_MIN=12",
        "const ID_MAX = (2 ** 31) - 1;",
        "const NAME_MAX: number = 200;",
        "let NAME_MAX = 200;",
    ],
)
def test_a_limit_written_in_a_browser_test_is_found(text: str) -> None:
    assert LIMIT_WRITTEN.search(text)


@pytest.mark.parametrize(
    "text",
    [
        "const UNIQUE_LENGTH = 8;",
        "const most = await mostOf(box);",
        "const NAME_MAX = await mostOf(box);",
        "const NAME_MAX = (await mostOf(box)) - 1;",
        "const CAMERA_READ_MS = 15_000;",
    ],
)
def test_what_is_not_a_limit_written_is_left(text: str) -> None:
    assert not LIMIT_WRITTEN.search(text)


def test_the_name_limit_said_in_characters_is_found() -> None:
    assert NAME_LIMIT_SAID.search(f"a box for the words, up to {NAME_MAX} characters")
    assert not NAME_LIMIT_SAID.search(f"answers {NAME_MAX} when the app is up")
