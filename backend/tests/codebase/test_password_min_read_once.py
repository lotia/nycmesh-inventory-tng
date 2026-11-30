"""The shortest new password is one sign-in setting,
SignInSettings.password_min_characters, with its range and default in
models/site_settings.py (Ali, 2026-11-29, New York time,
inventory-tng-0iix). A length written anywhere else would drift from it:
a box that refuses what the server takes, or a check the setting no
longer moves.

Found: in the app's and the developer's tools' Python, a constant named
for a password's least length outside models/site_settings.py, and a
password's len() compared with a number written out; in the templates, a
password box whose minlength is a number."""

import ast
import re
from pathlib import Path
from typing import Final

from helpers.source import SOURCE, found_in_templates, parsed_backend

HOME: Final = SOURCE / "models" / "site_settings.py"
TESTS: Final = Path(__file__).parents[1]
CONSTANT: Final = re.compile(r"PASSWORD_?MIN|MIN_?PASSWORD")
# Exact markup on purpose: the rule is about how templates write the boxes.
WRITTEN_MINLENGTH: Final = re.compile(
    r"""<input\b(?=[^>]*type=["']?password)(?=[^>]*minlength=["']?\d)[^>]*>"""
)


def _password_len(node: ast.expr) -> bool:
    """`node` is len() of something named for a password."""
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "len"
        and len(node.args) == 1
        and "password" in ast.unparse(node.args[0]).lower()
    )


def _number(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and type(node.value) is int


def written_lengths(tree: ast.Module, path: Path) -> list[int]:
    """The lines in `tree` that write a password's least length: a constant
    so named, outside HOME, or a password's len() compared with a
    number."""
    found: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            sides = [node.left, *node.comparators]
            if any(map(_password_len, sides)) and any(map(_number, sides)):
                found.append(node.lineno)
        elif isinstance(node, ast.Assign | ast.AnnAssign) and path != HOME:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(isinstance(t, ast.Name) and CONSTANT.search(t.id) for t in targets):
                found.append(node.lineno)
    return found


def test_python_writes_no_password_length_of_its_own() -> None:
    """In the app and the developer's tools, such as the seed's --password;
    the tests may write any length they test."""
    found = {
        str(path): lines
        for path, tree in parsed_backend().items()
        if not path.is_relative_to(TESTS)
        if (lines := written_lengths(tree, path))
    }
    assert found == {}


def test_no_password_box_writes_its_minlength() -> None:
    assert found_in_templates(WRITTEN_MINLENGTH) == []


def test_a_length_written_by_hand_is_found() -> None:
    """The check catches each way a copy by hand was written."""
    for copy in [
        "PASSWORD_MIN = 15",
        "MIN_PASSWORD: Final = 12",
        "if len(password) < 15: pass",
        "ok = 8 <= len(new_password)",
    ]:
        assert written_lengths(ast.parse(copy), SOURCE / "x.py"), copy
    assert not written_lengths(
        ast.parse("ok = len(password) >= settings.password_min_characters"),
        SOURCE / "x.py",
    )
    # Exact markup on purpose: a copy as a template would write it.
    assert WRITTEN_MINLENGTH.search('<input type="password" minlength="15">')
    assert not WRITTEN_MINLENGTH.search(
        '<input type="password" minlength="{{ password_min }}">'
    )
