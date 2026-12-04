"""The items list's page, drawn by items_routes.py, as its query string
asks for it."""

from collections.abc import Mapping, Sequence
from typing import Annotated

from fastapi import Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from inventory_tng.admins.guards import SignedIn
from inventory_tng.catalogue import items, queries
from inventory_tng.catalogue.item_name_field import name_field
from inventory_tng.catalogue.items_listing import SEARCHED
from inventory_tng.catalogue.loose_notice import loose_said
from inventory_tng.catalogue.paths import CATEGORIES, ITEMS, READINGS
from inventory_tng.core.phrases import Words
from inventory_tng.models.base import INTEGER_MAX, whole
from inventory_tng.models.catalogue import UNITS, Item
from inventory_tng.web.admin_pages import admin_page
from inventory_tng.web.listing import AskedView, Listing
from inventory_tng.web.navigation import SECTION_ITEMS


def _listed(
    asked: AskedView,
    q: str = "",
    show: str = "",
    pick: str = "",
    category: str = "",
) -> Listing[Item]:
    """The items list as its query string asks for it, with its filter by
    category (Ali, 2026-11-15): one not a number is none."""
    category_id = whole(category, 1, INTEGER_MAX)
    return SEARCHED.read(
        q,
        show,
        pick,
        asked,
        filters={"category": str(category_id or "")},
        where=[Item.category_id == category_id] if category_id else (),
    )


Listed = Annotated[Listing[Item], Depends(_listed)]


def list_page(
    request: Request,
    session: Session,
    signed: SignedIn,
    *,
    listing: Listing[Item] | None = None,
    problems: Mapping[str, Words] | None = None,
    values: Mapping[str, str] | None = None,
    undo: str | None = None,
    similar: Sequence[items.Close] = (),
) -> HTMLResponse:
    listing = (listing or SEARCHED.read()).find(session)
    categories = queries.categories_by_name(session)
    return admin_page(
        request,
        signed,
        "catalogue/items.html",
        {
            "title": SECTION_ITEMS,
            "undo": undo,
            "here": ITEMS,
            "categories_path": CATEGORIES,
            "readings_path": READINGS,
            "listing": listing,
            "categories": [c for c in categories if c.retired_at is None],
            "all_categories": categories,
            "category_names": {c.id: c.name for c in categories},
            "units": UNITS,
            "problems": problems,
            "values": values,
            **name_field(session, similar),
            **loose_said(request),
        },
    )
