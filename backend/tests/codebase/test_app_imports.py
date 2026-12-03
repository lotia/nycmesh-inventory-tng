"""What the app's modules import at runtime, read from its source with
Python's ast module (helpers.source). Imports inside functions count,
as do relative ones.

No module may import another in a cycle at runtime
(test_no_modules_import_one_another): one held together by an import
inside a function breaks the app's start once that import moves to the
top, and one through a package's __init__.py fails at import already,
whichever module is imported first. Nor may the app import
backend/devtools/, which no image ships (test_the_app_imports_no_devtools).
"""

import ast
from collections.abc import Iterator, Mapping
from graphlib import CycleError, TopologicalSorter
from importlib.util import resolve_name

import pytest

from helpers.source import parsed

# The app's modules by their path under SOURCE, read.
type App = Mapping[str, ast.Module]


def imports(path: str, app: App, *, at_runtime: bool = False) -> set[str]:
    """What the module at `path` imports: the app's modules by path, and any
    other package by its top-level name. Of `from x import y`, y counts where
    it is a module, x where y is a name in it. At runtime, those under
    `if TYPE_CHECKING:` are left out, as they never run."""
    package = ".".join(["inventory_tng", *path.split("/")[:-1]])
    names: list[str] = []
    for node in _run(app[path]) if at_runtime else ast.walk(app[path]):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = resolve_name("." * node.level + (node.module or ""), package)
            names += [f"{base}.{alias.name}" for alias in node.names]
    return {module for name in names if (module := _module(name, app))}


def _run(tree: ast.AST) -> Iterator[ast.AST]:
    """ast.walk, but for what is under `if TYPE_CHECKING:` (its else runs)."""
    match tree:
        case ast.If(
            test=ast.Name(id="TYPE_CHECKING") | ast.Attribute(attr="TYPE_CHECKING")
        ):
            for node in tree.orelse:
                yield from _run(node)
            return
    yield tree
    for node in ast.iter_child_nodes(tree):
        yield from _run(node)


def _module(name: str, app: App) -> str | None:
    """The app's module a dotted name is in, by path (the longest that is
    one; the package itself is none), or another package's top-level name."""
    top, *parts = name.split(".")
    if top != "inventory_tng":
        return top
    while parts:
        stem = "/".join(parts)
        for path in (f"{stem}.py", f"{stem}/__init__.py"):
            if path in app:
                return path
        parts.pop()
    return None


def _packages(path: str) -> set[str]:
    """The __init__.py of each package the module at `path` is in, below
    inventory_tng: models/catalogue.py is in models/__init__.py's, and
    models/__init__.py in its own."""
    parts = path.split("/")
    return {"/".join([*parts[:end], "__init__.py"]) for end in range(1, len(parts))}


def runtime_imports(path: str, app: App) -> set[str]:
    """The app's modules that importing the one at `path` runs, directly:
    those it imports at runtime, in a function too, and the __init__.py of
    each package they are in, which Python runs first; but for the packages
    `path` is in itself, which are running already."""
    found = {module for module in imports(path, app, at_runtime=True) if module in app}
    packages = {init for module in found for init in _packages(module) if init in app}
    return (found | (packages - _packages(path))) - {path}


def import_cycle(app: App) -> list[str]:
    """A cycle of the app's modules importing one another at runtime, each
    imported by the next, ending where it starts; none if there is none."""
    graph = {path: runtime_imports(path, app) for path in app}
    try:
        TopologicalSorter(graph).prepare()
    except CycleError as error:
        return error.args[1]
    return []


def app_imports_devtools(path: str, app: App) -> set[str]:
    """The developer's tools sit outside src/, so the app cannot need them."""
    return {"devtools"} & imports(path, app)


def test_the_app_imports_no_devtools() -> None:
    app = parsed()
    assert {path for path in app if app_imports_devtools(path, app)} == set()


def test_an_import_of_devtools_is_found() -> None:
    app = {
        "web/pages.py": ast.parse(
            "from devtools import seed\nimport devtools.stack\nimport json"
        ),
        "web/forms.py": ast.parse("import json\nfrom inventory_tng.web import pages"),
    }
    assert {path for path in app if app_imports_devtools(path, app)} == {"web/pages.py"}


def test_no_modules_import_one_another() -> None:
    """No runtime import cycle (Ali, 2026-11-28; docs/decisions/0023), so
    every module imports first in a fresh interpreter. The only import this
    cannot see, core/entry_point.py's import_module, runs a command, not an
    import."""
    assert import_cycle(parsed()) == [], "break the cycle: move what both share"


@pytest.mark.parametrize(
    ("app", "cycle"),
    [
        # Held together by an import inside a function.
        (
            {
                "stock/needs_action.py": "def f():\n    from .used_up_routes import KIND",
                "stock/used_up_routes.py": "from inventory_tng.stock import needs_action",
            },
            {"stock/needs_action.py", "stock/used_up_routes.py"},
        ),
        # Through a package's __init__.py, run before any module in it.
        (
            {
                "catalogue/conversion.py": "from inventory_tng.models.base import X",
                "models/__init__.py": "from inventory_tng.models import catalogue",
                "models/base.py": "",
                "models/catalogue.py": "from ..catalogue import conversion",
            },
            {"catalogue/conversion.py", "models/__init__.py", "models/catalogue.py"},
        ),
        # Under if TYPE_CHECKING:, which never runs.
        (
            {
                "core/db/errors.py": (
                    "import typing\nif typing.TYPE_CHECKING:\n"
                    "    from .sessions import DbSession\nelse:\n    pass"
                ),
                "core/db/sessions.py": "from . import errors",
            },
            set(),
        ),
        # A module importing a sibling, in a package whose __init__.py
        # imports it: that __init__.py is running already.
        (
            {
                "models/__init__.py": "from inventory_tng.models import catalogue",
                "models/base.py": "",
                "models/catalogue.py": "from inventory_tng.models.base import X",
            },
            set(),
        ),
    ],
)
def test_import_cycle_is_found(app: dict[str, str], cycle: set[str]) -> None:
    assert set(import_cycle({p: ast.parse(text) for p, text in app.items()})) == cycle
