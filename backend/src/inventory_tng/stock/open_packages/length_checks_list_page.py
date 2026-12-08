"""The list of open packages to check, drawn by length_checks_routes.py
for all of them or one kind: how it sorts, and each one's recent cuts."""

from collections.abc import Collection, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Final, NamedTuple

import structlog
from babel.support import LazyProxy
from fastapi import Request
from fastapi.responses import Response
from sqlalchemy import ColumnElement
from sqlalchemy.orm import Session

from inventory_tng.admins.guards import SignedIn
from inventory_tng.core.local_time import site_zone
from inventory_tng.core.phrases import Words, lazy_gettext
from inventory_tng.models.catalogue import Item
from inventory_tng.stock import queries
from inventory_tng.stock.only_item import of_only
from inventory_tng.stock.open_packages import open_packages
from inventory_tng.stock.open_packages.listing import BY_PACKAGE, BY_SHOWS, OLDEST_FIRST
from inventory_tng.stock.paths import LENGTHS, STOCK
from inventory_tng.web.admin_pages import admin_page
from inventory_tng.web.listing import Sorting, View, arranged
from inventory_tng.web.navigation import SECTION_STOCK

log = structlog.get_logger(__name__)


# Cuts shown beside each, newest first.
RECENT: Final = 5


# A cut's transaction kind (models.stock.TRANSACTION_KINDS), in words, where no
# volunteer made it: the kind of save that took some of an open package. Not
# "loosen", which has no words to show (Ali, 2026-11-24, inventory-tng-j89e):
# queries.recent_cuts leaves it out.
CUT_KINDS: Final = {
    # Translators: a kind of save, a noun.
    "move": lazy_gettext("move"),
    # Translators: a kind of save, a noun.
    "receipt": lazy_gettext("receipt"),
    # Translators: a kind of save, a noun.
    "install": lazy_gettext("install"),
    # Translators: a kind of save, a noun.
    "count": lazy_gettext("count"),
    # Translators: a kind of save, a noun.
    "adjustment": lazy_gettext("adjustment"),
    # Translators: a kind of save, a noun.
    "open": lazy_gettext("open"),
    # Translators: a kind of save, a noun.
    "report": lazy_gettext("report"),
}


class Cut(NamedTuple):
    at: datetime
    quantity: Decimal
    # The unit it was recorded in.
    unit: str
    kind: str
    volunteer: str | None

    @property
    def by(self) -> Words:
        """Who made it, or, made by no volunteer, its kind in words."""
        return self.volunteer or CUT_KINDS[self.kind]


class Checked(NamedTuple):
    """An open package to check, as the page shows it, and what the
    administrator sees of its check (open_packages.check_seen)."""

    shown: open_packages.Shown
    # Who said what is really on it, if a volunteer did.
    reported_by: str | None
    cuts: list[Cut]
    seen: str


def recent_cuts(session: Session, open_ids: Collection[int]) -> dict[int, list[Cut]]:
    """What was last taken from each of these open packages, newest first,
    RECENT of each, a count's or an adjustment's too, named by its kind,
    never a move of it whole: one query, however many."""
    cuts: dict[int, list[Cut]] = {open_id: [] for open_id in open_ids}
    if not cuts:
        return cuts
    for open_id, _, *cut in queries.recent_cuts(session, list(cuts), RECENT):
        cuts[open_id].append(Cut(*cut))
    return cuts


# How those to check (open_packages.Shown) sort: as they always have, as
# open_packages.shown() lists them, the first reported used up, then the
# first opened; or by a heading (Ali, 2026-11-15, inventory-tng-qwb).
SORTING: Final = Sorting(
    "waiting",
    {
        "waiting": OLDEST_FIRST,
        "package": BY_PACKAGE,
        "shows": BY_SHOWS,
    },
)


def list_page(
    request: Request,
    signed: SignedIn,
    session: Session,
    only: Item | None,
    title: LazyProxy,
    where: Sequence[ColumnElement[bool]],
    view: View,
) -> Response:
    # Read first: a count or adjustment since is added to what the page
    # showed when it is set (length_checks_routes._set).
    moment = queries.latest_transaction_id(session)
    found, view = arranged(open_packages.shown(session, *of_only(where, only)), view)
    # Only the page's own cuts and reporters.
    cuts = recent_cuts(session, [each.row.id for each in found])
    reporters = {each.row.length_reported_by_volunteer_id for each in found}
    volunteers: dict[int | None, str] = {
        volunteer.id: volunteer.name
        for volunteer in queries.volunteers_with_ids(session, reporters)
    }
    checked = [
        Checked(
            each,
            volunteers.get(each.row.length_reported_by_volunteer_id),
            cuts[each.row.id],
            open_packages.check_seen(each.row, each.unit),
        )
        for each in found
    ]
    log.debug("length checks listed", found=view.found, sort=view.by, page=view.page)
    return admin_page(
        request,
        signed,
        "stock/length_checks.html",
        {
            "title": title,
            "here": LENGTHS,
            "all_path": request.url.path,
            "back_link": (STOCK, SECTION_STOCK),
            "only": only,
            "checked": checked,
            "view": view,
            "moment": moment,
            "zone": site_zone(session),
        },
    )
