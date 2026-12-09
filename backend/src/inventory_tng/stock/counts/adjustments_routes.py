"""Counts and adjustments: the page listing the counts and adjustments
saved, and the adjustment, with which an administrator puts the records
right (docs/decisions/0003). The writing is counts.py's
(record_adjustment); this page checks what was typed and says what is
wrong. A place's count form is place_routes.py's. The list is drawn by
counts_list_page.py.

An adjustment carries a key made when its form was shown, so sending it
twice writes it once, and the unit it showed each item in. An item
counted in another unit since, even between the page's checks and the
write, is refused, and the form shown again in the unit it is counted in
now, saying so, nothing written (stock/units_shown.py; Ali, 2026-11-23,
inventory-tng-57u8). So too a place retired meanwhile, which the ledger
refuses (location_countable).
"""

from typing import Final

import structlog
from fastapi import APIRouter, Request
from fastapi.responses import Response

from inventory_tng.admins.guards import AdminSignedIn
from inventory_tng.core.db.errors import refusal
from inventory_tng.core.db.sessions import DbSession
from inventory_tng.core.phrases import lazy_gettext
from inventory_tng.core.sent_forms import form_key
from inventory_tng.models.base import INTEGER_MAX, whole
from inventory_tng.stock.counts.counts import COUNTABLE, WHOLE, record_adjustment
from inventory_tng.stock.counts.counts_list_page import Viewed, list_page
from inventory_tng.stock.forms import adjustment, now_counted_in
from inventory_tng.stock.paths import ADJUSTMENTS, COUNTS
from inventory_tng.stock.units_shown import SHOWN_OTHERWISE, Now, ShownOtherwise
from inventory_tng.web.admin_pages import TextForm
from inventory_tng.web.decimal_separator import decimal_separator
from inventory_tng.web.forms import RULES
from inventory_tng.web.pages import add_notices, redirect

log = structlog.get_logger(__name__)
# The rules that may refuse an adjustment as it is saved.
ADJUSTMENT_RULES: Final = (WHOLE, COUNTABLE, SHOWN_OTHERWISE)

router = APIRouter(include_in_schema=False)

ADJUSTED: Final = lazy_gettext("Recorded.")
add_notices({"adjusted": ADJUSTED})


@router.get(COUNTS)
def counts(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    view: Viewed,
) -> Response:
    return list_page(request, session, signed, view=view)


@router.get(f"{COUNTS}/place")
def choose_place(location_id: str = "") -> Response:
    """The "Count a place" form, sent as a GET, goes to that place's count."""
    place_id = whole(location_id, 1, INTEGER_MAX)
    if place_id is None:
        return redirect(COUNTS)
    return redirect(f"{COUNTS}/{place_id}")


@router.post(ADJUSTMENTS)
def adjust(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    view: Viewed,
    form: TextForm,
) -> Response:
    key = form_key(form.get("key", ""))
    asked, problems = adjustment(
        session, form, key, separator=decimal_separator(request)
    )
    if asked is None:
        return list_page(
            request, session, signed, view=view, problems=problems, values=form
        )
    place, item, amount, direction, reason, key, unit = asked
    # The item as it is now, if shown otherwise
    # (stock/units_shown.ShownOtherwise).
    now: Now | None = None

    def adjust_it() -> None:
        nonlocal now
        try:
            record_adjustment(
                session,
                key,
                signed.admin.id,
                place.id,
                item.id,
                amount,
                found=direction == "found",
                reason_id=reason.id,
                shown_unit=unit,
            )
        except ShownOtherwise as broken:
            now = broken.now
            raise

    _, broken = refusal(session, adjust_it, *ADJUSTMENT_RULES, item_id=item.id)
    if broken is not None:
        if now is not None:
            # Asked again in the unit it is counted in now, which the form
            # shown again shows.
            words = now_counted_in(now.units[item.id])
            return list_page(
                request,
                session,
                signed,
                view=view,
                problems={"amount": words},
                values=form,
            )
        field = "location_id" if broken == COUNTABLE else "amount"
        problems = {field: RULES[broken]}
        # The savepoint's rollback keeps the item as read before it.
        session.refresh(item)
        if unit != item.unit:
            # Refused for another reason, shown again in the unit it is
            # counted in now, keeping what was typed: one changed since is
            # said too, so it is never saved in it unawares.
            log.info("adjustment shown again in a unit changed since", item_id=item.id)
            problems["amount"] = now_counted_in(item.unit)
        return list_page(
            request, session, signed, view=view, problems=problems, values=form
        )
    session.commit()
    return redirect(COUNTS, notice="adjusted", section="adjust")
