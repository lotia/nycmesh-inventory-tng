"""The categories list's page, drawn by categories_routes.py, and how
it sorts."""

from typing import Annotated, Final

import structlog
from fastapi import Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from inventory_tng.admins.guards import SignedIn
from inventory_tng.catalogue import queries
from inventory_tng.catalogue.paths import CATEGORIES
from inventory_tng.core.phrases import Words
from inventory_tng.web.admin_pages import admin_page
from inventory_tng.web.listing import AskedView, Sort, Sorting, View, arranged
from inventory_tng.web.navigation import SECTION_CATEGORIES

log = structlog.get_logger(__name__)


# How the categories list sorts, each row a category and how many current
# items it has: by name, as it always has, or by a heading (Ali,
# 2026-11-15, inventory-tng-qwb).
SORTING: Final = Sorting(
    "name",
    {
        "name": Sort.keyed(lambda row: row[0].name.lower()),
        "items": Sort.keyed(lambda row: row[1]),
    },
)


def _view(asked: AskedView) -> View:
    """The list's view as its query string asks."""
    return View.read(CATEGORIES, SORTING, asked)


Viewed = Annotated[View, Depends(_view)]


def list_page(
    request: Request,
    session: Session,
    signed: SignedIn,
    problem: Words | None = None,
    name: str | None = None,
    *,
    view: View,
    undo: str | None = None,
) -> HTMLResponse:
    rows = queries.categories_by_name(session)
    items = queries.current_items_by_category(session)
    current, view = arranged(
        ((c, items.get(c.id, 0)) for c in rows if c.retired_at is None),
        view,
    )
    log.debug("categories listed", found=view.found, sort=view.by, page=view.page)
    return admin_page(
        request,
        signed,
        "catalogue/categories.html",
        {
            "title": SECTION_CATEGORIES,
            "undo": undo,
            "here": CATEGORIES,
            "view": view,
            "current": current,
            "retired": [c for c in rows if c.retired_at is not None],
            "problems": {"name": problem} if problem else None,
            "values": {"name": name} if name is not None else None,
        },
    )
