"""The counts and adjustments list's page, drawn by adjustments_routes.py,
with its adjustment form: how it sorts, and the filters its query string
asks for."""

import uuid
from collections.abc import Mapping
from decimal import Decimal
from typing import Annotated, Any, Final

import structlog
from fastapi import Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import ColumnElement, case, func
from sqlalchemy.orm import Session

from inventory_tng.admins.guards import SignedIn
from inventory_tng.core.db.sessions import by_name
from inventory_tng.core.phrases import Words, in_query, lazy_gettext
from inventory_tng.models.admins import Admin
from inventory_tng.models.base import INTEGER_MAX, whole
from inventory_tng.models.catalogue import Item
from inventory_tng.models.places import Location
from inventory_tng.models.stock import AdjustmentReason, LedgerTransaction
from inventory_tng.site_settings.paths import SETTINGS
from inventory_tng.stock import queries
from inventory_tng.stock.balance import countable
from inventory_tng.stock.forms import shown_field
from inventory_tng.stock.paths import COUNTS
from inventory_tng.web.admin_pages import admin_page, current_rows
from inventory_tng.web.listing import UNASKED, AskedView, Sort, Sorting, View, order

log = structlog.get_logger(__name__)

TITLE: Final = lazy_gettext("Counts and adjustments")


def _places(session: Session) -> list[Location]:
    """Where can be counted or adjusted (balance.countable)."""
    return by_name(session, Location, countable())


# Translators: a count, as a kind of save, before what it saved.
COUNT_KIND: Final = lazy_gettext("Count")
# How it sorts: newest first, as it always has, or by a heading; What by
# its words, Count or the reason (Ali, 2026-11-15, inventory-tng-qwb), in
# the language spoken.
SORTING: Final = Sorting(
    "when",
    {
        "when": Sort.of(LedgerTransaction.id, first="desc"),
        "what": Sort.of(
            case(
                (LedgerTransaction.kind == "count", func.lower(in_query(COUNT_KIND))),
                else_=func.lower(AdjustmentReason.name),
            )
        ),
        "where": Sort.of(func.lower(Location.name)),
        "by": Sort.of(func.lower(Admin.username)),
    },
)


def _view(
    asked: AskedView,
    place: str = "",
    kind: str = "",
    admin: str = "",
) -> View:
    """The list's view as its query string asks: a place or an admin not a
    number, or a kind not offered, is no filter (Ali, 2026-11-15)."""
    place_id = whole(place, 1, INTEGER_MAX)
    admin_id = whole(admin, 1, INTEGER_MAX)
    filters = {
        "place": str(place_id or ""),
        "kind": kind if kind in queries.KINDS else "",
        "admin": str(admin_id or ""),
    }
    return View.read(COUNTS, SORTING, asked, filters=filters)


Viewed = Annotated[View, Depends(_view)]


def _recent(session: Session, view: View) -> tuple[list[dict[str, Any]], View]:
    """The counts and adjustments the view picks, in its order, one page
    of them, with their lines; and the view counted."""
    where: list[ColumnElement[bool]] = []
    if place := view.filtered("place"):
        where.append(queries.count_place == int(place))
    if kind := view.filtered("kind"):
        where.append(LedgerTransaction.kind == kind)
    if admin := view.filtered("admin"):
        where.append(LedgerTransaction.admin_id == int(admin))
    view = view.counted(queries.counts_and_adjustments_found(session, *where))
    rows = queries.counts_and_adjustments(
        session,
        *where,
        order=order(view, LedgerTransaction.id),
        limit=view.per_page,
        offset=view.offset,
    )
    log.debug("counts listed", found=view.found, sort=view.by, page=view.page)
    # Each line in the unit it was recorded in.
    lines: dict[int, list[tuple[Item, Decimal, str]]] = {}
    for transaction_id, item, amount, unit in queries.count_lines(
        session, [row[0].id for row in rows]
    ):
        lines.setdefault(transaction_id, []).append((item, amount, unit))
    return [
        {
            "transaction": transaction,
            "admin": admin,
            "place": place,
            "found": transaction.to_location_id is not None,
            "reason": reason or "",
            "lines": lines.get(transaction.id, []),
        }
        for transaction, admin, place, reason in rows
    ], view


def list_page(
    request: Request,
    session: Session,
    signed: SignedIn,
    *,
    view: View | None = None,
    problems: Mapping[str, Words] | None = None,
    values: Mapping[str, str] | None = None,
) -> HTMLResponse:
    recent, view = _recent(session, view or _view(UNASKED))
    items = queries.countable_items(session)
    # The filters offer where and by whom there are any.
    return admin_page(
        request,
        signed,
        "stock/counts.html",
        {
            "title": TITLE,
            "here": COUNTS,
            "settings_path": SETTINGS,
            "places": _places(session),
            "items": items,
            # The unit each is shown in, beside its name (stock/forms.UNITS).
            "units": shown_field({item.id: item.unit for item in items}),
            "reasons": current_rows(session, AdjustmentReason),
            "recent": recent,
            "view": view,
            "kinds": queries.KINDS,
            "count_kind": COUNT_KIND,
            "counted_places": queries.places_counted(session),
            "counters": queries.counters(session),
            "key": uuid.uuid4(),
            "problems": problems,
            "values": values,
        },
    )
