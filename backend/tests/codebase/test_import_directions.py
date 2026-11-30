"""Which way the app's modules may import one another (docs/decisions/0023),
read from its source with Python's ast module (helpers.source). Imports
inside functions count, as do relative ones.

| Rule | What it finds |
| --- | --- |
| rules_import_fastapi_or_web | rules, queries and forms importing FastAPI or web/ |
| routes_run_queries | a module of routes making or running a query |
| core_imports_a_feature | core importing any of the app but core and models |
| routes_import_another_features_routes | links between features not through paths.py |
| stock_imports_scan | stock importing scan/, which imports stock |
| app_imports_devtools | any of the app importing backend/devtools/, which no image ships |

Nor may modules import one another in a cycle at runtime
(test_no_modules_import_one_another): one held together by an import
inside a function breaks the app's start once that import moves to the
top, and one through a package's __init__.py fails at import already,
whichever module is imported first.

The app breaks none of them. The last test holds where templates sit: a
feature's folder is used by that feature alone, and what sits at the top
is shared.
"""

import ast
import re
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping
from graphlib import CycleError, TopologicalSorter
from importlib.util import resolve_name
from pathlib import Path
from typing import Final

import pytest

# Has every table: helpers.source imports every model.
from inventory_tng.core.db.base import Base

from helpers.source import SOURCE, TEMPLATES, modules, parsed

# The app's modules by their path under SOURCE, read.
type App = Mapping[str, ast.Module]
# What the module at a path breaks a rule with.
type Check = Callable[[str, App], set[str]]

# Rules: each table's owner (db/protection.protection), any queries.py,
# <thing>_queries.py, forms.py or a feature's <thing>_forms.py, and these,
# which hold rules but own no table.
RULES: Final = {
    "admins/authenticator_totp.py",
    "catalogue/name_keys.py",
    "catalogue/units/readings.py",
    "catalogue/units/units.py",
    "scan/batch.py",
    "site_settings/scan_settings.py",
    "stock/balance.py",
    "stock/counts/counts.py",
    "stock/counts/store_counts.py",
    "stock/ledger.py",
    "stock/moments.py",
    *(
        table.info["owner"]
        for table in Base.metadata.tables.values()
        if table.info["owner"] is not None
    ),
}
# What of web/ rules may import. They are rules themselves, so they import
# neither FastAPI nor the rest of web/.
RULES_MAY_IMPORT: Final = {
    "web/formatting.py",
    "web/forms.py",
    "web/form_problems.py",
    "web/typed_emails.py",
}
FASTAPI: Final = {"fastapi", "starlette"}
# Decorators that add a route to a router: @router.get(...) and the like.
ROUTE_DECORATORS: Final = {
    "get",
    "post",
    "put",
    "patch",
    "delete",
    "api_route",
    "websocket",
}
# Calls that make or run a query: select(...), or session.execute and the
# like. A session.get may stay.
QUERY_CALLS: Final = {"select", "execute", "scalar", "scalars"}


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


def is_rules(path: str) -> bool:
    """A module of rules, held to rules_import_fastapi_or_web."""
    name = path.split("/")[-1]
    return (
        path in RULES
        or path in RULES_MAY_IMPORT
        or name in {"queries.py", "forms.py"}
        or name.endswith("_queries.py")
        # web/single_use_forms.py serves pages: it is web/, not rules.
        or (name.endswith("_forms.py") and not path.startswith("web/"))
    )


def is_routes(path: str, app: App) -> bool:
    """A module of routes: one that makes an APIRouter or adds a route to
    one, wherever it was made (@router.get(...), router.add_api_route(...))."""
    for node in ast.walk(app[path]):
        if _called(node) in {"APIRouter", "add_api_route"}:
            return True
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and any(
            _called(decorator) in ROUTE_DECORATORS for decorator in node.decorator_list
        ):
            return True
    return False


def _called(node: ast.AST) -> str | None:
    """The name a call calls, bare or as a method: f(...) or x.f(...)."""
    match node:
        case ast.Call(func=ast.Name(id=name) | ast.Attribute(attr=name)):
            return name
    return None


def rules_import_fastapi_or_web(path: str, app: App) -> set[str]:
    if not is_rules(path):
        return set()
    return {
        module
        for module in imports(path, app)
        if module in FASTAPI
        or (module.startswith("web/") and module not in RULES_MAY_IMPORT)
    }


def routes_run_queries(path: str, app: App) -> set[str]:
    """Each query call in a module of routes, by the top-level function (or
    class) it is in."""
    if not is_routes(path, app):
        return set()
    return {
        f"{getattr(statement, 'name', '<module>')}: {called}"
        for statement in app[path].body
        for node in ast.walk(statement)
        if (called := _called(node)) in QUERY_CALLS
    }


def core_imports_a_feature(path: str, app: App) -> set[str]:
    """What core imports of the app besides core and the models: features
    and web/ alike."""
    if not path.startswith("core/"):
        return set()
    return {
        module
        for module in imports(path, app)
        if module in app and not module.startswith(("core/", "models/"))
    }


def routes_import_another_features_routes(path: str, app: App) -> set[str]:
    """Links between features go through paths.py instead."""
    if not is_routes(path, app):
        return set()
    feature = path.split("/")[0]
    return {
        module
        for module in imports(path, app)
        if module in app and module.split("/")[0] != feature and is_routes(module, app)
    }


def stock_imports_scan(path: str, app: App) -> set[str]:
    """A volunteer's batch (scan/batch.py) writes through the ledger, so
    stock imports nothing of scan/."""
    if not path.startswith("stock/"):
        return set()
    return {module for module in imports(path, app) if module.startswith("scan/")}


def app_imports_devtools(path: str, app: App) -> set[str]:
    """The developer's tools sit outside src/, so the app cannot need them."""
    return {"devtools"} & imports(path, app)


CHECKS: Final[dict[str, Check]] = {
    check.__name__: check
    for check in (
        rules_import_fastapi_or_web,
        routes_run_queries,
        core_imports_a_feature,
        routes_import_another_features_routes,
        stock_imports_scan,
        app_imports_devtools,
    )
}


def test_the_app_breaks_no_import_rule() -> None:
    app = parsed()
    breaks = {
        (rule, path, what)
        for rule, check in CHECKS.items()
        for path in app
        for what in check(path, app)
    }
    assert breaks == set(), "breaks of docs/decisions/0023: put them right"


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


# Each rule, shown a break, finds it. The modules a case's imports may name.
ROUTER: Final = "router = APIRouter()\n"
APP: Final = {
    "models/__init__.py": "",
    "models/places.py": "",
    "core/settings.py": "",
    "catalogue/paths.py": "",
    "catalogue/queries.py": "",
    "catalogue/items_routes.py": ROUTER,
    "scan/batch.py": "",
    "scan/batch_schemas.py": "",
    "stock/counts_api.py": ROUTER,
    "stock/ledger.py": "",
    "web/formatting.py": "",
    "web/forms.py": "",
    "web/pages.py": "",
}


@pytest.mark.parametrize(
    ("rule", "path", "source", "breaks"),
    [
        (
            "rules_import_fastapi_or_web",
            "stock/ledger.py",
            "from fastapi import Request\nfrom inventory_tng.web import formatting",
            {"fastapi"},
        ),
        (
            "rules_import_fastapi_or_web",
            "catalogue/queries.py",
            "def f():\n    from ..web.pages import x",
            {"web/pages.py"},
        ),
        (
            "rules_import_fastapi_or_web",
            "stock/open_packages/over_recorded_queries.py",
            "from fastapi import Request\nfrom inventory_tng.web import formatting",
            {"fastapi"},
        ),
        (
            "rules_import_fastapi_or_web",
            "stock/counts/forms.py",
            "from fastapi import Request\nfrom inventory_tng.web import forms, pages",
            {"fastapi", "web/pages.py"},
        ),
        (
            "routes_run_queries",
            "catalogue/items_routes.py",
            f"{ROUTER}def page(s):\n    s.scalars(select(Item))\n    s.get(Item, 1)",
            {"page: scalars", "page: select"},
        ),
        (
            "routes_run_queries",
            "catalogue/listing.py",
            "from .items_routes import router\n@router.get('/')\ndef page(s):\n    s.execute(x)",
            {"page: execute"},
        ),
        (
            "core_imports_a_feature",
            "core/db/sessions.py",
            (
                "from ...stock import ledger\nfrom inventory_tng import models\n"
                "from inventory_tng.models.places import Location\n"
                "from .. import settings\nimport sqlalchemy"
            ),
            {"stock/ledger.py"},
        ),
        (
            "routes_import_another_features_routes",
            "stock/counts_api.py",
            (
                f"{ROUTER}from ..catalogue import items_routes, paths\n"
                "from inventory_tng.catalogue.queries import x"
            ),
            {"catalogue/items_routes.py"},
        ),
        (
            "stock_imports_scan",
            "stock/ledger.py",
            (
                "def f():\n    from ..scan import batch_schemas\n"
                "from inventory_tng.scan.batch import record\n"
                "from inventory_tng.stock import balance"
            ),
            {"scan/batch_schemas.py", "scan/batch.py"},
        ),
        (
            "app_imports_devtools",
            "web/pages.py",
            "from devtools import seed\nimport devtools.stack\nimport json",
            {"devtools"},
        ),
    ],
)
def test_each_rule_finds_a_break(
    rule: str, path: str, source: str, breaks: set[str]
) -> None:
    app = {name: ast.parse(text) for name, text in APP.items()}
    app[path] = ast.parse(source)
    assert CHECKS[rule](path, app) == breaks


# A template named in Python, or in a template's include, extends or import,
# in either quote Jinja takes.
TEMPLATE_NAME: Final = re.compile(
    r"""["']((?:[a-z0-9_]+/)*[a-z0-9_]+\.(?:html|svg))["']"""
)
# Packages that are not features, so have no folder under templates/: the
# pages web/ renders sit at the top.
NOT_FEATURES: Final = {"core", "models", "web"}


def feature_of(path: Path) -> str:
    """The folder under templates/, or the package, that `path` is in; a
    template at the top counts as web/'s, as it is shared."""
    if path.parent == TEMPLATES:
        return "web"
    return path.relative_to(
        TEMPLATES if path.is_relative_to(TEMPLATES) else SOURCE
    ).parts[0]


def test_a_features_templates_are_used_by_that_feature_alone() -> None:
    """templates/ has a folder per feature, named as its package, used by
    that feature's code and templates alone; at the top, only what web/ or
    another shared template uses, or more than one feature
    (docs/decisions/0023)."""
    folders = {path.name for path in TEMPLATES.iterdir() if path.is_dir()}
    features = {path.parent.name for path in SOURCE.glob("*/__init__.py")}
    top = {path.name for path in TEMPLATES.iterdir() if path.is_file()}
    users: defaultdict[str, set[str]] = defaultdict(set)
    elsewhere = set()
    for user in [*modules(), *TEMPLATES.rglob("*.html")]:
        feature = feature_of(user)
        for name in TEMPLATE_NAME.findall(user.read_text()):
            folder, slash, _ = name.partition("/")
            if slash and folder != feature:
                elsewhere.add((str(user.relative_to(SOURCE)), name))
            users[name].add(feature)
    one_feature = {
        name for name in top if len(users[name]) <= 1 and "web" not in users[name]
    }
    assert (folders - (features - NOT_FEATURES), elsewhere, one_feature) == (
        set(),
        set(),
        set(),
    )
