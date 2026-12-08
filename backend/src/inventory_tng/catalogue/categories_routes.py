"""Categories: the simplest catalogue page, and the pattern the others
follow. A category with current items cannot be retired: they would be
left in a category nobody can pick. The list is drawn by
categories_list_page.py."""

from collections.abc import Mapping
from typing import Annotated

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, Response
from sqlalchemy.orm import Session

from inventory_tng.admins.guards import AdminSignedIn, SignedIn
from inventory_tng.catalogue import categories, queries
from inventory_tng.catalogue.categories_list_page import SORTING, list_page
from inventory_tng.catalogue.forms import CATEGORY_TAKEN
from inventory_tng.catalogue.paths import CATEGORIES
from inventory_tng.core.db.errors import refusal
from inventory_tng.core.db.locking import stale_since
from inventory_tng.core.db.sessions import DbSession
from inventory_tng.core.phrases import Words
from inventory_tng.models.catalogue import Category
from inventory_tng.web.admin_pages import admin_page, now, retirement, undo_retire
from inventory_tng.web.forms import ALERTS, CHANGED, RULES, form_version, name_problem
from inventory_tng.web.listing import AskedView, View
from inventory_tng.web.navigation import SECTION_CATEGORIES
from inventory_tng.web.pages import not_found, redirect

router = APIRouter(include_in_schema=False)


def _category_page(
    request: Request,
    session: Session,
    signed: SignedIn,
    category: Category,
    problem: Words | None = None,
    alert: Words | None = None,
    values: Mapping[str, str] | None = None,
) -> HTMLResponse:
    """The category's page; `values`, its rename as sent back refused:
    only then is the name refused (`form_sent_back`, admin_page); a
    refused retire says its problem beside the name, marking nothing
    (inventory-tng-1rmm)."""
    items = queries.current_items_of(session, category.id)
    return admin_page(
        request,
        signed,
        "catalogue/category.html",
        {
            "title": category.name,
            "here": f"{CATEGORIES}/{category.id}",
            "back_link": (CATEGORIES, SECTION_CATEGORIES),
            "category": category,
            **retirement(session, category),
            "items": items,
            "problems": {"name": problem} if problem else None,
            "values": values,
            "alert": alert,
        },
    )


@router.get(CATEGORIES)
def list_categories(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    asked: AskedView,
    undo: str = "",
) -> Response:
    back = undo_retire(session, Category, undo, CATEGORIES)
    view = View.read(CATEGORIES, SORTING, asked)
    return list_page(request, session, signed, view=view, undo=back)


@router.post(CATEGORIES)
def add_category(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    name: Annotated[str, Form()] = "",
) -> Response:
    name = name.strip()
    problem = name_problem(name)
    added = None
    if problem is None:
        added, _ = refusal(session, lambda: categories.add(session, name), "unique")
        problem = None if added else CATEGORY_TAKEN
    if added is None:
        return list_page(request, session, signed, problem, name)
    session.commit()
    return redirect(CATEGORIES, notice="added")


@router.get(f"{CATEGORIES}/{{category_id}}")
def category(
    request: Request, signed: AdminSignedIn, session: DbSession, category_id: int
) -> Response:
    found = session.get(Category, category_id)
    if found is None:
        return not_found()
    return _category_page(request, session, signed, found)


@router.post(f"{CATEGORIES}/{{category_id}}/name")
def rename_category(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    category_id: int,
    name: Annotated[str, Form()] = "",
    version: Annotated[str, Form()] = "",
) -> Response:
    found = session.get(Category, category_id)
    if found is None:
        return not_found()
    seen = form_version(version)
    # Changed since it was shown: said before what is wrong with the name
    # (inventory-tng-ryjv).
    if stale_since(session, found, seen):
        return _category_page(request, session, signed, found, alert=RULES[CHANGED])
    name = name.strip()
    problem = name_problem(name)
    if problem is None:
        _, broken = refusal(
            session,
            lambda: categories.rename(session, found, name, seen=seen),
            "unique",
            *ALERTS,
            category_id=found.id,
        )
        if broken in ALERTS:
            return _category_page(request, session, signed, found, alert=RULES[broken])
        problem = broken and CATEGORY_TAKEN
    if problem is not None:
        # Refused, its box holds what was typed, marked invalid
        # (inventory-tng-gjuq).
        values = {"name": name, "version": version}
        return _category_page(request, session, signed, found, problem, values=values)
    session.commit()
    return redirect(f"{CATEGORIES}/{category_id}", notice="saved")


@router.post(f"{CATEGORIES}/{{category_id}}/retire")
def retire_category(
    request: Request, signed: AdminSignedIn, session: DbSession, category_id: int
) -> Response:
    found = session.get(Category, category_id)
    if found is None:
        return not_found()
    # Under the catalogue lock: items added or brought back meanwhile too.
    _, broken = refusal(
        session,
        lambda: categories.retire(session, found, now()),
        "category_has_items",
        category_id=category_id,
    )
    if broken:
        return _category_page(
            request, session, signed, found, RULES["category_has_items"]
        )
    session.commit()
    return redirect(CATEGORIES, notice="retired", undo=str(category_id))


@router.post(f"{CATEGORIES}/{{category_id}}/restore")
def restore_category(session: DbSession, category_id: int) -> Response:
    found = session.get(Category, category_id)
    if found is None:
        return not_found()
    # Its name is its own still: names are unique, retired ones too.
    categories.restore(session, found)
    session.commit()
    return redirect(f"{CATEGORIES}/{category_id}", notice="restored")
