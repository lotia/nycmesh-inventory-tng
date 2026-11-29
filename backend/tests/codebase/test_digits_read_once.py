"""Digits of any script are read as 0-9 in one place on each side
(inventory-tng-1sb9): core/typed_digits.py on the server and
frontend/src/shared/typed-digits.ts in the frontend. A copy written by
hand elsewhere would drift from them, so a box or code field would read
some script's digits differently from the rest.

Found: a call of unicodedata's decimal, digit or numeric in the backend's
Python, and a `\\p{Nd}` class (any spelling of that category) in the
frontend's TypeScript. `\\p{N}`, any number, is left: units.ts uses it to
find where a word ends. Not found: a table of one script's digits written
out, as the tests' helpers/other_digits.py has; reviews catch those.
Searches fold what was typed to ASCII (models/search_text.in_ascii), which
reads digits too, as every other character, so is no copy."""

import ast
import re
from pathlib import Path
from typing import Final

from inventory_tng.core.local_env import CLONE

from helpers.source import SOURCE, parsed_backend

PYTHON_HOME: Final = SOURCE / "core/typed_digits.py"
TYPESCRIPT_HOME: Final = CLONE / "frontend/src/shared/typed-digits.ts"
FRONTEND: Final = CLONE / "frontend/src"
DIGIT_READERS: Final = {"decimal", "digit", "numeric"}
DIGIT_CLASS: Final = re.compile(
    r"\\[pP]\{(?:(?:gc|General_Category)=)?(?:Nd|Decimal_Number)\}"
)


def python_readers(tree: ast.Module) -> list[int]:
    """The lines in `tree` that read a digit's value with unicodedata."""
    found: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "unicodedata":
            if any(alias.name in DIGIT_READERS for alias in node.names):
                found.append(node.lineno)
        elif (
            isinstance(node, ast.Attribute)
            and node.attr in DIGIT_READERS
            and isinstance(node.value, ast.Name)
            and node.value.id == "unicodedata"
        ):
            found.append(node.lineno)
    return found


def typescript_classes(text: str) -> list[int]:
    """The lines of `text` with a regular expression class of digits."""
    return [
        number
        for number, line in enumerate(text.splitlines(), 1)
        if DIGIT_CLASS.search(line)
    ]


def test_python_reads_digits_only_in_typed_digits() -> None:
    found = {
        str(path.relative_to(CLONE)): lines
        for path, tree in parsed_backend().items()
        if path != PYTHON_HOME and (lines := python_readers(tree))
    }
    assert found == {}


def test_typescript_reads_digits_only_in_typed_digits() -> None:
    paths: list[Path] = sorted(FRONTEND.rglob("*.ts")) + sorted(FRONTEND.rglob("*.tsx"))
    found = {
        str(path.relative_to(CLONE)): lines
        for path in paths
        if path != TYPESCRIPT_HOME and (lines := typescript_classes(path.read_text()))
    }
    assert found == {}


def test_the_homes_are_found() -> None:
    # Moved or renamed, the checks above would refuse nothing.
    assert python_readers(ast.parse(PYTHON_HOME.read_text())) != []
    assert typescript_classes(TYPESCRIPT_HOME.read_text()) != []


def test_each_way_of_writing_a_copy_is_found() -> None:
    written = ast.parse("""\
import unicodedata
from unicodedata import digit
value = unicodedata.decimal(char)
number = unicodedata.numeric(char, 0)
name = unicodedata.name(char)
""")
    assert python_readers(written) == [2, 3, 4]
    typescript = r"""const DIGIT = /\p{Nd}/u;
const ANY = /[\p{L}\p{N}]/u;
const LONG = /\p{General_Category=Decimal_Number}/u;
const LETTER = /\p{L}/u;
const NOT = /\P{gc=Nd}/u;
"""
    assert typescript_classes(typescript) == [1, 3, 5]
