"""The app's own source, read with Python's ast module by tests that check
how it is written, and its templates' folder and inputs. Nothing of it runs
in the app."""

import ast
import re
from collections.abc import Callable, Collection, Mapping
from functools import cache
from html.parser import HTMLParser
from pathlib import Path
from typing import Final, Literal, NamedTuple

import inventory_tng

# Imported for its mapped classes, so Base has every model.
from inventory_tng import models  # noqa: F401
from inventory_tng.core.db.base import Base
from inventory_tng.core.local_env import CLONE

SOURCE: Final = Path(inventory_tng.__file__).parent
# All the backend's Python: the app, its tests and the developer's tools.
BACKEND_PYTHON: Final = [
    CLONE / "backend" / folder for folder in ("src", "tests", "devtools")
]
TEMPLATES: Final = SOURCE / "templates"
# Each model's class name, and its table's name.
MODELS: Final = {
    mapper.class_.__name__: mapper.class_.__tablename__
    for mapper in Base.registry.mappers
}

# What a check finds in a module, given its path: the lines that break its
# rule.
type Check = Callable[[ast.Module, Path], list[int]]
# Where a check's rule does not apply: functions by name, in one module
# each, keyed by the module's path.
type Allowed = Mapping[Path, Collection[str]]


def outside(path: Path, check: Check, allowed: Allowed) -> list[int]:
    """`check`'s lines in the module at `path`, but for those inside the
    module's own top-level functions that `allowed` names for that very file
    (by its path, not its name). A nested function, or one of that name in
    another file, is no exception."""
    tree = ast.parse(path.read_text(), str(path))
    names = next((n for p, n in allowed.items() if p.resolve() == path.resolve()), ())
    inside = {
        line
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name in names
        for line in range(node.lineno, (node.end_lineno or node.lineno) + 1)
    }
    return [line for line in check(tree, path) if line not in inside]


# A Jinja comment, which a template check reads past.
JINJA_COMMENT: Final = re.compile(r"{#.*?#}", re.DOTALL)


def template_markup(path: Path) -> str:
    """The template at `path` with its comments blanked, keeping their
    newlines so a match's line number is still its line in the file."""
    return JINJA_COMMENT.sub(
        lambda found: "\n" * found[0].count("\n"), path.read_text()
    )


class Input(NamedTuple):
    """An input in a template: its line, its attributes, and its tag as
    written, Jinja and all."""

    line: int
    attrs: dict[str, str | None]
    tag: str


class _Inputs(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.found: list[Input] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "input":
            raw = self.get_starttag_text() or ""
            self.found.append(Input(self.getpos()[0], dict(attrs), raw))


def template_inputs(path: Path) -> list[Input]:
    """Each input in the template at `path`, its comments read past."""
    parser = _Inputs()
    parser.feed(template_markup(path))
    return parser.found


def template_line(path: Path, source: str, at: int) -> str:
    """Where offset `at` of `source`, the markup of the template at `path`,
    is: its path under TEMPLATES and its line, such as
    "catalogue/item.html:31"."""
    return f"{path.relative_to(TEMPLATES)}:{source.count('\n', 0, at) + 1}"


def found_in_templates(pattern: re.Pattern[str], but: Path | None = None) -> list[str]:
    """Where `pattern` matches in the templates' markup, but for the
    template `but`, each as template_line says."""
    return [
        template_line(path, source, at.start())
        for path in sorted(TEMPLATES.rglob("*.html"))
        if path != but
        for source in [template_markup(path)]
        for at in pattern.finditer(source)
    ]


def found_outside(pattern: re.Pattern[str], macro: Path) -> list[str]:
    """found_in_templates but for `macro`, the one template that may write
    `pattern`. The macro must match it itself: one moved, renamed or
    rewritten would leave the check refusing nothing."""
    assert pattern.search(template_markup(macro)), f"{macro.name} no longer writes it"
    return found_in_templates(pattern, but=macro)


def modules() -> list[Path]:
    """Every module of the app."""
    return sorted(SOURCE.rglob("*.py"))


@cache
def parsed() -> dict[str, ast.Module]:
    """Every module of the app, parsed once for every test, by its path
    under SOURCE, such as "core/db/errors.py"."""
    return {
        str(path.relative_to(SOURCE)): ast.parse(path.read_text(), str(path))
        for path in modules()
    }


@cache
def parsed_backend() -> dict[Path, ast.Module]:
    """Every module in BACKEND_PYTHON, parsed once for every test, by its
    path."""
    return {
        path: ast.parse(path.read_text(), str(path))
        for folder in BACKEND_PYTHON
        for path in sorted(folder.rglob("*.py"))
    }


def offending(check: Check, allowed: Allowed) -> dict[str, list[int]]:
    """`outside` for every module of the app, by its path under SOURCE; those
    with nothing found left out."""
    return {
        str(path.relative_to(SOURCE)): lines
        for path in modules()
        if (lines := outside(path, check, allowed))
    }


# Writes, as the source shows them: one detector for test_history.py
# (statements skip the flush, so history) and test_write_owners.py (who may
# make, write or delete a row of which table).


type How = Literal["statement", "row", "delete"]


class Write(NamedTuple):
    """A line that writes, the table it writes (None where the source
    cannot tell, such as a model in a variable), and how: a statement,
    which skips the flush; a row made (Item(...)); or a row deleted
    (session.delete(row))."""

    line: int
    table: str | None
    how: How


DML: Final = {"insert", "update", "delete"}
BULK: Final = {"bulk_save_objects", "bulk_insert_mappings", "bulk_update_mappings"}
# Either case: SQL is as often written lower. Prose such as "update the
# item" names no table, as "the" is none.
SQL_WRITE: Final = re.compile(
    r"\b(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM|MERGE\s+INTO|TRUNCATE|COPY)\s+\"?(\w+)",
    re.IGNORECASE,
)


def _model(node: ast.expr | None) -> str | None:
    """The table `node` names: Item, stock.Movement or Item.__table__."""
    match node:
        case ast.Attribute(value=model, attr="__table__"):
            return _model(model)
        case ast.Name(id=name) | ast.Attribute(attr=name):
            return MODELS.get(name)
    return None


def _imported(tree: ast.AST) -> tuple[set[str], set[str]]:
    """The names insert, update and delete from SQLAlchemy go by here, and
    the names SQLAlchemy's modules go by."""
    functions: set[str] = set()
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith(
            "sqlalchemy"
        ):
            functions |= {a.asname or a.name for a in node.names if a.name in DML}
        elif isinstance(node, ast.Import):
            modules |= {
                a.asname or a.name.split(".")[0]
                for a in node.names
                if a.name.startswith("sqlalchemy")
            }
    return functions, modules


def _queried(owner: ast.expr) -> ast.Call | None:
    """The session.query(...) call a chain such as
    session.query(Item).filter_by(id=1) starts from, if any."""
    while isinstance(owner, ast.Call | ast.Attribute):
        if isinstance(owner, ast.Call):
            if isinstance(owner.func, ast.Attribute) and owner.func.attr == "query":
                return owner
            owner = owner.func
        else:
            owner = owner.value
    return None


def _call(node: ast.Call, functions: set[str], modules: set[str]) -> list[Write]:
    called = node.func
    first = node.args[0] if node.args else None
    line = node.lineno
    match called:
        # update(Item), or sa.update(Item), however imported.
        case ast.Name(id=name) if name in functions:
            return [Write(line, _model(first), "statement")]
        case ast.Attribute(value=ast.Name(id=module), attr=name) if (
            name in DML and module in modules
        ):
            return [Write(line, _model(first), "statement")]
        # Item.__table__.update().
        case ast.Attribute(
            value=ast.Attribute(attr="__table__") as table, attr=name
        ) if name in DML:
            return [Write(line, _model(table), "statement")]
        # session.query(Item)...update(): the legacy Query's statements.
        case ast.Attribute(value=owner, attr=name) if name in DML and (
            query := _queried(owner)
        ):
            target = query.args[0] if query.args else None
            return [Write(line, _model(target), "statement")]
        case ast.Attribute(attr="delete") if len(node.args) == 1:
            return [Write(line, None, "delete")]
    if (table := _model(called)) is not None:
        return [Write(line, table, "row")]
    return []


def _docstrings(tree: ast.AST) -> set[int]:
    """The ids of the docstrings' nodes, which are prose, even where they
    quote SQL such as "UPDATE movement"."""
    return {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(
            node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
        )
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }


def writes(tree: ast.AST) -> list[Write]:
    """Every write the source shows, by line."""
    functions, modules = _imported(tree)
    prose = _docstrings(tree)
    found: list[Write] = []
    for node in ast.walk(tree):
        if id(node) in prose:
            continue
        if isinstance(node, ast.Call):
            found += _call(node, functions, modules)
        # session.bulk_save_objects() and the like.
        elif isinstance(node, ast.Attribute) and node.attr in BULK:
            found.append(Write(node.lineno, None, "statement"))
        # SQL in a string.
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            found += [
                Write(node.lineno, table, "statement")
                for table in SQL_WRITE.findall(node.value)
                if table in Base.metadata.tables
            ]
    return sorted(set(found), key=lambda w: (w.line, w.table or "", w.how))
