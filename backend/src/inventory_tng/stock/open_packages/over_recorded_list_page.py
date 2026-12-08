"""The list of lines recorded with more than moved that wait, drawn by
over_recorded_routes.py for all items or one: its title, and the links
between it and those settled."""

from http import HTTPStatus
from typing import Any, Final

import structlog
from fastapi import Request
from fastapi.responses import Response

from inventory_tng.admins.guards import AdminSignedIn
from inventory_tng.core.db.sessions import DbSession
from inventory_tng.core.local_time import site_zone
from inventory_tng.core.phrases import Words, gettext, lazy_gettext, number
from inventory_tng.models.catalogue import Item
from inventory_tng.models.stock import Movement
from inventory_tng.stock.only_item import OnlyItem, query_string
from inventory_tng.stock.open_packages import over_recorded, over_recorded_queries
from inventory_tng.stock.paths import (
    COUNTS,
    OVER_RECORDED,
    OVER_RECORDED_SETTLED,
    STOCK,
)
from inventory_tng.web.admin_pages import admin_page
from inventory_tng.web.listing import View, arranged
from inventory_tng.web.navigation import SECTION_STOCK
from inventory_tng.web.pages import redirect

log = structlog.get_logger(__name__)

TITLE: Final = lazy_gettext("Recorded more than moved")
# A view of those settled, beside those waiting (stock/_views.html).
SETTLED_VIEW: Final = lazy_gettext("Settled")


def waiting_view(waiting: int) -> str:
    return gettext("Waiting (%(count)s)", count=number(waiting))


def views(waiting: int, only: Item | None) -> list[tuple[str, Words, str]]:
    """The links between those waiting and those settled, for stock/_views.html,
    each of one item still if one (Ali, 2026-11-15, inventory-tng-73p)."""
    kept = query_string(only)
    return [
        (f"{OVER_RECORDED}{kept}", waiting_view(waiting), "waiting"),
        (f"{OVER_RECORDED_SETTLED}{kept}", SETTLED_VIEW, "settled"),
    ]


def list_page(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    only: OnlyItem,
    view: View,
    problems: dict[str, Words] | None = None,
    values: dict[str, str] | None = None,
    *,
    alert: Words | None = None,
    refused: dict[str, Any] | None = None,
    notice: str | None = None,
    checking: int | None = None,
) -> Response:
    """The page, with the problems of a count or a Mark checked sent, and
    what was typed; a refusal's alert; or a notice in words of its own.
    Mark checked sent for an open package moved whole (`checking`), whose
    row offers only Confirm count, is asked again above the list, as a
    refusal offers it; one no longer listed is told it changed meanwhile,
    as it would be with a reason. A Mark checked refused for its reason
    from a refusal's alert draws that alert again, with the problem
    under it: 400, as any problem typed, not 409, as the refusal was."""
    where = [Movement.item_id == only.id] if only else []
    waiting = over_recorded_queries.shown(session, *where)
    asking = None
    if checking is not None:
        found = next((each for each in waiting if each.row.id == checking), None)
        if found is None:
            return redirect(view.link(), notice="over_recorded_unchanged")
        if found.moved_whole:
            asking = found
    shown, view = arranged(waiting, view)
    log.debug("over recorded listed", found=view.found, sort=view.by, page=view.page)
    return admin_page(
        request,
        signed,
        "stock/over_recorded.html",
        {
            "title": TITLE,
            "here": OVER_RECORDED,
            "back_link": (STOCK, SECTION_STOCK),
            "only": only,
            "waiting": shown,
            "view": view,
            "recorded_views": views(len(waiting), only),
            "reasons": over_recorded.CHECKED_REASONS,
            "seen": over_recorded.seen,
            "zone": site_zone(session),
            "counts_path": COUNTS,
            "problems": problems,
            "values": values,
            "alert": alert,
            "refused": refused,
            "asking": asking,
            "notice": notice,
        },
        HTTPStatus.BAD_REQUEST
        if problems
        else HTTPStatus.CONFLICT
        if refused
        else None,
    )
