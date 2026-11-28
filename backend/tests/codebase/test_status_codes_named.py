"""HTTP statuses are named, never written as numbers (Ali, 2026-11-24,
inventory-tng-88ff): http.HTTPStatus in Python, HTTP_STATUS
(frontend/src/shared/http-status.ts) in TypeScript.

Once inventory-tng-duhb turns them on, ruff's PLR2004 finds a number
compared with anything, and Biome's noMagicNumbers most numbers in frontend
source, but not in its tests. This finds a status where they do not look:
given to a `status` or `status_code` parameter, by keyword or by position,
as a route's `responses` key, or in a tuple compared with a `status_code`;
in TypeScript as a `status:` property, an object's key, a `case`, compared
with or expected of a `status`, or the last argument of a function whose
last parameter is `status`. Not found: lists of statuses in TypeScript
tests, and dicts of statuses outside `responses=`; reviews catch those."""

import ast
import re
from collections.abc import Iterable, Iterator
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
STATUS_PARAMETERS = {"status_code", "status"}
# Where Starlette's own calls take a status by position.
STARLETTE = {
    "HTTPException": {0},
    **{
        response: {1}
        for response in (
            "Response",
            "HTMLResponse",
            "JSONResponse",
            "PlainTextResponse",
            "RedirectResponse",
        )
    },
}

# TypeScript leaves out 1xx, which no page answers, so that ids such as
# `{ 101: "2" }` are not taken for statuses.
CODE = "|".join(str(status) for status in sorted(STATUSES) if status >= 200)
WORDS = re.compile(
    r"//[^\n]*|/\*.*?\*/|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`",
    re.DOTALL,
)
TYPESCRIPT_STATUS = re.compile(
    rf"\bstatus:\s*({CODE})\b"  # { status: 500 }
    rf"|(?:^|[{{,])\s*({CODE})\s*:"  # { 409: Reply }
    rf"|\bcase\s+({CODE})\s*:"
    rf"|\bstatus\b(?:\(\))?\)?\s*(?:[!=]==?\s*|\.toBe\()({CODE})\b",
    re.MULTILINE,
)
# `json = (body: unknown, status: number)`, `function scanPage(status = ...)`
TAKES_STATUS = re.compile(
    r"(?:function\s+(\w+)\s*|(\w+)\s*=\s*(?:async\s*)?)\([^()]*\bstatus\b[^,()]*\)"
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


def _name(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return call.func.id if isinstance(call.func, ast.Name) else None


def status_positions(trees: Iterable[ast.Module]) -> dict[str, set[int]]:
    """Where each function, by name, takes a status by position: Starlette's,
    and those in `trees` with a `status` or `status_code` parameter (a
    method's counted after its self)."""
    positions = {name: set(at) for name, at in STARLETTE.items()}
    for tree in trees:
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                names = [each.arg for each in node.args.posonlyargs + node.args.args]
                if names[:1] in (["self"], ["cls"]):
                    names = names[1:]
                for at, name in enumerate(names):
                    if name in STATUS_PARAMETERS:
                        positions.setdefault(node.name, set()).add(at)
    return positions


def _compared(node: ast.Compare) -> Iterator[int]:
    """A status in a tuple compared with one holding a `status_code`, or
    one a `status_code` is looked for in: PLR2004 looks only at a plain
    number."""
    for right in node.comparators:
        if isinstance(node.left, ast.Tuple) and isinstance(right, ast.Tuple):
            for left, value in zip(node.left.elts, right.elts, strict=False):
                if _has_status(left):
                    yield from _numbers(value)
        elif _has_status(node.left) and isinstance(right, ast.Tuple | ast.Set):
            yield from _numbers(right)


def python_numbers(tree: ast.Module, positions: dict[str, set[int]]) -> list[int]:
    """The lines where `tree` writes a status as a number, where PLR2004
    does not look."""
    found: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg in STATUS_PARAMETERS:
            found += _numbers(node.value)
        elif isinstance(node, ast.keyword) and node.arg == "responses":
            if isinstance(node.value, ast.Dict):
                found += (
                    line for key in node.value.keys if key for line in _numbers(key)
                )
        elif isinstance(node, ast.Call):
            for at in positions.get(_name(node) or "", ()):
                if at < len(node.args):
                    found += _numbers(node.args[at])
        elif isinstance(node, ast.Compare):
            found += _compared(node)
    return sorted(found)


def _code(text: str) -> str:
    """`text` without its strings' and comments' contents."""
    return WORDS.sub('""', text)


def status_takers(texts: Iterable[str]) -> re.Pattern[str]:
    """A status number given as the last argument to a function in `texts`
    whose last parameter is `status`."""
    takers = {
        name
        for text in texts
        for found in TAKES_STATUS.finditer(_code(text))
        if (name := found[1] or found[2])
    }
    names = "|".join(sorted(takers)) or "(?!)"
    return re.compile(rf"\b(?:{names})\((?:(?:[^()]|\([^()]*\))*?,)?\s*({CODE})\s*\)")


def typescript_numbers(text: str, takers: re.Pattern[str]) -> list[str]:
    """The statuses `text` writes as numbers, outside its strings and
    comments."""
    code = _code(text)
    return [
        next(group for group in found.groups() if group)
        for pattern in (TYPESCRIPT_STATUS, takers)
        for found in pattern.finditer(code)
    ]


def _files(folders: list[Path], *suffixes: str) -> Iterator[Path]:
    for folder in folders:
        for path in sorted(folder.rglob("*")):
            if path.suffix in suffixes and path not in NOT_CHECKED:
                yield path


def test_python_names_its_statuses() -> None:
    trees = {
        str(path.relative_to(CLONE)): ast.parse(path.read_text(), str(path))
        for path in _files(PYTHON, ".py")
    }
    positions = status_positions(trees.values())
    found = {
        path: lines
        for path, tree in trees.items()
        if (lines := python_numbers(tree, positions))
    }
    assert found == {}


def test_typescript_names_its_statuses() -> None:
    texts = {
        str(path.relative_to(CLONE)): path.read_text()
        for path in _files(TYPESCRIPT, ".ts", ".tsx")
    }
    takers = status_takers(texts.values())
    found = {
        path: matches
        for path, text in texts.items()
        if (matches := typescript_numbers(text, takers))
    }
    assert found == {}


def test_each_way_of_writing_a_python_number_is_found() -> None:
    written = ast.parse("""\
Response(status_code=409)
page(request, status=400 if problems else 200)
router.post(PATH, responses={409: {}, "default": {}})
HTTPException(404)
assert (answer.status_code, answer.text) == (500, "")
JSONResponse(body, 503)
self.answer(request, 429)
assert answer.status_code == HTTPStatus.OK
Response(status_code=HTTPStatus.CONFLICT, headers={"x": 1})
assert answer.status_code in {204, 200}
answer(request, 7, 400)
assert (answer.status_code, line) == (HTTPStatus.OK, 200)
""")
    taking = ast.parse("""\
class Pages:
    def answer(self, request, status): ...
""")
    positions = status_positions([taking])
    assert python_numbers(written, positions) == [1, 2, 2, 3, 4, 5, 6, 7, 10, 10]


def test_each_way_of_writing_a_typescript_number_is_found() -> None:
    written = """\
new Response(null, { status: 500 });
const m = { 409: Reply, 422: Refused };
check(call, {
  200: Saved,
});
switch (answer.status) { case 403: break; }
expect(response.status()).toBe(201);
if (answer.status === 502) {}
const json = (body: unknown, status: number): Response => body;
json({ reason: "x" }, 429);
json(made(1), 504);
function scanPage(status: number = HTTP_STATUS.OK) {}
scanPage(503);
"""
    unseen = """\
const json = (body: unknown, status: number): Response => body;
say('Box of 500: left', { amount: 500 });
// json(body, 409): a 409: refused
const said = `
500: counted`;
const ids = { 101: "2" };
json(body, HTTP_STATUS.OK);
setTimeout(done, 200);
"""
    takers = status_takers([written])
    assert typescript_numbers(written, takers) == [
        *["500", "409", "422", "200", "403", "201", "502"],
        *["429", "504", "503"],
    ]
    assert typescript_numbers(unseen, status_takers([unseen])) == []
