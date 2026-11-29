"""Every module constant is annotated with Final (Ali, 2026-11-24,
inventory-tng-vuhv; CONTRIBUTING.md, Running the checks), so ty refuses
the module rebinding it.

A module constant is an assignment, in a module's own body (an `if
TYPE_CHECKING:` or a `try:` there included), to a name in CONSTANT_CASE:
capitals, digits and underscores, starting with a capital or one
underscore, such as `NAME_MAX` or `_TAKEN`. It is annotated bare
`Final`, which keeps its literal type, or `Final[...]` where a wider type
is meant; `typing.Final` counts too. Final fixes the name, not what it
holds, so a table filled in later, as `_TAKEN` is, is one as well.
Setting an item or attribute of one, as `PAGES["x"] = page`, binds no
name, so is not checked.

Not module constants, so not checked:

- dunders, such as `__all__` and `__version__`;
- type aliases, written with `type` (an alias in CONSTANT_CASE, as
  `JSON = dict[str, Any]`, is refused: write it `type JSON = ...`), and
  loggers, named in lower case;
- enums' members, and other names in a class or function body;
- a `TypeVar`, `ParamSpec`, `TypeVarTuple` or `NewType`, which names a
  type rather than a value;
- the migrations, whose literal snapshots are left as each was written.

Unpacking, as `POOL, OVERFLOW = 10, 5`, is refused: Python cannot
annotate a name being unpacked, so each such constant gets a line of its
own. That keeps one rule with no list of exceptions."""

import ast
import re
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Final

import devtools

from helpers.source import modules

FOLDERS: Final = (Path(devtools.__file__).parent, Path(__file__).parents[1])
CONSTANT: Final = re.compile(r"_?[A-Z][A-Z0-9_]*")
TYPE_MAKERS: Final = {"TypeVar", "ParamSpec", "TypeVarTuple", "NewType"}
# What has a scope of its own, and what holds statements: an `except` or
# a `case` holds them but is not one.
SCOPES: Final = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
BLOCKS: Final = (ast.stmt, ast.excepthandler, ast.match_case)


def _named(node: ast.expr) -> str | None:
    """The name `node` ends in: `Final` for both `Final` and `typing.Final`."""
    if isinstance(node, ast.Name):
        return node.id
    return node.attr if isinstance(node, ast.Attribute) else None


def _names(target: ast.expr) -> list[str]:
    """The names `target` binds: itself, or each one it unpacks into."""
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, ast.Starred):
        return _names(target.value)
    if isinstance(target, (ast.Tuple, ast.List)):
        return [name for each in target.elts for name in _names(each)]
    return []


def _module_level(nodes: Iterable[ast.AST]) -> Iterator[ast.AST]:
    """`nodes`, and the statements inside them, as in an `if`, `try` or
    `with`, but not those inside a function or class."""
    for node in nodes:
        yield node
        if not isinstance(node, SCOPES):
            yield from _module_level(
                child
                for child in ast.iter_child_nodes(node)
                if isinstance(child, BLOCKS)
            )


def _is_final(annotation: ast.expr) -> bool:
    if isinstance(annotation, ast.Subscript):
        annotation = annotation.value
    return _named(annotation) == "Final"


def _makes_a_type(value: ast.expr | None) -> bool:
    return isinstance(value, ast.Call) and _named(value.func) in TYPE_MAKERS


def not_final(tree: ast.Module) -> list[int]:
    """The lines of `tree`'s module constants not annotated Final."""
    found = []
    for node in _module_level(tree.body):
        if isinstance(node, ast.AnnAssign):
            targets, value = [node.target], node.value
            if _is_final(node.annotation):
                continue
        elif isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        else:
            continue
        names = [name for target in targets for name in _names(target)]
        if any(CONSTANT.fullmatch(name) for name in names) and not _makes_a_type(value):
            found.append(node.lineno)
    return found


def test_every_module_constant_is_final() -> None:
    paths = modules() + sorted(
        path for folder in FOLDERS for path in folder.rglob("*.py")
    )
    unannotated = {
        str(path): lines
        for path in paths
        if (lines := not_final(ast.parse(path.read_text(), str(path))))
    }
    assert unannotated == {}


def _lines(source: str) -> list[int]:
    return not_final(ast.parse(source))


def test_a_constant_without_final_is_found() -> None:
    assert _lines("NAME_MAX = 200") == [1]
    assert _lines("_TAKEN = {}") == [1]
    assert _lines("PER_PAGES: tuple[int, ...] = (10, 50)") == [1]
    assert _lines("POOL, OVERFLOW = 10, 5") == [1]
    assert _lines("(POOL, OVERFLOW) = 10, 5") == [1]
    assert _lines("FIRST = SECOND = 1") == [1]
    assert _lines("NAME_MAX: Final = 200\nLIMIT = 3") == [2]
    assert _lines("if TYPE_CHECKING:\n    LIMIT = 3") == [2]
    assert _lines("try:\n    LIMIT = 3\nexcept E:\n    LIMIT = 4") == [2, 4]
    assert _lines("match x:\n    case 1:\n        LIMIT = 3") == [3]


def test_a_final_constant_passes() -> None:
    assert _lines("NAME_MAX: Final = 200") == []
    assert _lines("NAME_MAX: typing.Final = 200") == []
    assert _lines("WORDS: Final[dict[str, str]] = {}") == []
    assert _lines("PER_PAGES: typing.Final[tuple[int, ...]] = (10, 50)") == []


def test_what_is_not_a_module_constant_passes() -> None:
    assert _lines("__all__ = ['a']") == []
    assert _lines("__version__ = '1'") == []
    assert _lines("type Check = int") == []
    assert _lines("log = structlog.get_logger()") == []
    assert _lines("Shown = int") == []
    assert _lines("T = TypeVar('T')") == []
    assert _lines("P = typing.ParamSpec('P')") == []
    assert _lines("Id = NewType('Id', int)") == []
    assert _lines("class Kind(Enum):\n    LENGTH = 'length'") == []
    assert _lines("def f():\n    LIMIT = 3") == []
    assert _lines("if x:\n    def f():\n        LIMIT = 3") == []
    assert _lines("PAGES['x'] = page") == []
    assert _lines("pages[LIMIT] = page") == []
    assert _lines("CONFIG.limit = 3") == []
