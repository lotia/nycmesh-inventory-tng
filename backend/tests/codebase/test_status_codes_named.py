"""HTTP statuses are named, never written as numbers (Ali, 2026-11-24,
inventory-tng-88ff): http.HTTPStatus in Python, HTTP_STATUS
(frontend/src/shared/http-status.ts) in TypeScript.

Ruff's PLR2004 and Biome's noMagicNumbers find most numbers compared or
passed to a function. This finds a status compared with a response's
`status_code`, and where those rules do not look: a status given by
keyword, a route's `responses` keys, HTTPException's status, a status in a
tuple compared, and in TypeScript a `status:` property or a status as an
object's key."""

import ast
import re
from collections.abc import Iterator
from http import HTTPStatus
from pathlib import Path

from inventory_tng.core.local_env import CLONE

PYTHON = [CLONE / "backend" / folder for folder in ("src", "tests", "devtools")]
TYPESCRIPT = [CLONE / "frontend" / folder for folder in ("src", "browser-tests")]
# Written by a tool, or where the names are given.
NOT_CHECKED = {
    CLONE / "frontend/src/api/schema.d.ts",
    CLONE / "frontend/src/shared/http-status.ts",
}
STATUSES = {int(status) for status in HTTPStatus}
STATUS_KEYWORDS = {"status_code", "status"}
CODE = "|".join(str(status) for status in sorted(STATUSES))
# `status: 409`, or 409 as an object's key, as `{ 409: Reply }`.
TYPESCRIPT_STATUS = re.compile(
    rf"\bstatus:\s*({CODE})\b|(?:^|[{{,])\s*({CODE})\s*:", re.MULTILINE
)


def _numbers(node: ast.AST) -> Iterator[int]:
    """The lines of the status numbers in `node`, through `a if b else c`,
    `a or b` and tuples, sets and lists of them."""
    if isinstance(node, ast.Constant) and type(node.value) is int:
        if node.value in STATUSES:
            yield node.lineno
    elif isinstance(node, ast.IfExp):
        yield from _numbers(node.body)
        yield from _numbers(node.orelse)
    elif isinstance(node, ast.BoolOp):
        for value in node.values:
            yield from _numbers(value)
    elif isinstance(node, ast.Tuple | ast.Set | ast.List):
        for element in node.elts:
            yield from _numbers(element)


def _has_status(node: ast.AST) -> bool:
    return any(
        isinstance(each, ast.Attribute) and each.attr == "status_code"
        for each in ast.walk(node)
    )


def python_numbers(tree: ast.Module) -> list[int]:
    """The lines where `tree` writes a status as a number, where PLR2004
    does not look."""
    found: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg in STATUS_KEYWORDS:
            found += _numbers(node.value)
        elif isinstance(node, ast.keyword) and node.arg == "responses":
            if isinstance(node.value, ast.Dict):
                found += (
                    line for key in node.value.keys if key for line in _numbers(key)
                )
        elif isinstance(node, ast.Call) and node.args:
            if ast.unparse(node.func).endswith("HTTPException"):
                found += _numbers(node.args[0])
        elif isinstance(node, ast.Compare) and _has_status(node.left):
            for right in node.comparators:
                found += _numbers(right)
    return sorted(found)


def typescript_numbers(text: str) -> list[str]:
    """The statuses `text` writes as numbers where noMagicNumbers does not
    look."""
    return [found[1] or found[2] for found in TYPESCRIPT_STATUS.finditer(text)]


def _files(folders: list[Path], *suffixes: str) -> Iterator[Path]:
    for folder in folders:
        for path in sorted(folder.rglob("*")):
            if path.suffix in suffixes and path not in NOT_CHECKED:
                yield path


def test_python_names_its_statuses() -> None:
    found = {
        str(path.relative_to(CLONE)): lines
        for path in _files(PYTHON, ".py")
        if (lines := python_numbers(ast.parse(path.read_text(), str(path))))
    }
    assert found == {}


def test_typescript_names_its_statuses() -> None:
    found = {
        str(path.relative_to(CLONE)): matches
        for path in _files(TYPESCRIPT, ".ts", ".tsx")
        if (matches := typescript_numbers(path.read_text()))
    }
    assert found == {}


def test_each_way_of_writing_a_number_is_found() -> None:
    written = """\
Response(status_code=409)
page(request, status=400 if problems else 200)
router.post(PATH, responses={409: {}, "default": {}})
HTTPException(404)
assert (answer.status_code, answer.text) == (500, "")
assert answer.status_code == HTTPStatus.OK
Response(status_code=HTTPStatus.CONFLICT, headers={"x": 1})
"""
    assert python_numbers(ast.parse(written)) == [1, 2, 2, 3, 4, 5]
    assert typescript_numbers(
        "new Response(null, { status: 500 });\nconst m = { 409: Reply, 422: Refused };\n"
        "check(call, {\n  200: Saved,\n});\nsay('Box of 500: left', { amount: 500 });"
    ) == ["500", "409", "422", "200"]
