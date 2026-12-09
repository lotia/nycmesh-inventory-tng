"""The registration codes' list, the Devices page, drawn by
devices_routes.py: how it sorts, and the states it filters by, in the
words a code's page says them in too."""

from typing import Annotated, Final

import structlog
from babel.support import LazyProxy
from fastapi import Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from inventory_tng.admins.guards import SignedIn
from inventory_tng.core.local_time import site_zone
from inventory_tng.core.phrases import Words, lazy_gettext, lazy_pgettext
from inventory_tng.devices import devices, forms, queries
from inventory_tng.devices.paths import CODES, DEVICE_LIST, DEVICES
from inventory_tng.web.admin_pages import admin_page, now
from inventory_tng.web.listing import AskedView, Sort, Sorting, View, arranged
from inventory_tng.web.navigation import SECTION_DEVICES

log = structlog.get_logger(__name__)

# How the codes list sorts, each row a code, its state and how many
# devices it registered: newest first, as it always has, or by a heading
# (Ali, 2026-11-15, inventory-tng-qwb), a state by its words as shown.
CODE_SORTING: Final = Sorting(
    "made",
    {
        "made": Sort.keyed(lambda row: row[0].created_at, first="desc"),
        "code": Sort.keyed(lambda row: row[0].name.lower()),
        "state": Sort.keyed(lambda row: str(STATE_WORDS[row[1]]).lower()),
        "used": Sort.keyed(lambda row: row[0].uses),
        "until": Sort.keyed(lambda row: row[0].expires_at),
    },
)
# What the codes' state filter offers: each state in the words the table
# shows it in (inventory-tng-qwb).
CODE_STATES: Final[tuple[devices.State, ...]] = (
    "open",
    "used up",
    "expired",
    "revoked",
)
# Each state in words, as a filter or a tag says it.
STATE_WORDS: Final[dict[devices.State, LazyProxy]] = {
    "open": lazy_pgettext("state", "Open"),
    "used up": lazy_gettext("Used up"),
    "expired": lazy_gettext("Expired"),
    "revoked": lazy_gettext("Revoked"),
}


def _view(asked: AskedView, state: str = "") -> View:
    """The list's view as its query string asks, filtered by state (Ali,
    2026-11-15): one not offered is none."""
    filters = {"state": state if state in CODE_STATES else ""}
    return View.read(DEVICES, CODE_SORTING, asked, filters=filters)


Viewed = Annotated[View, Depends(_view)]


def list_page(
    request: Request,
    session: Session,
    signed: SignedIn,
    *,
    view: View,
    problems: dict[str, Words] | None = None,
    values: dict[str, str] | None = None,
) -> HTMLResponse:
    codes = queries.codes_newest_first(session)
    at = now()
    wanted = view.filtered("state") or None
    stated = ((code, devices.state(code, at)) for code in codes)
    shown, view = arranged(
        (row for row in stated if wanted is None or row[1] == wanted), view
    )
    # How many devices each code on the page registered.
    counts = queries.devices_registered_by(session, [code.id for code, _ in shown])
    rows = [(code, said, counts.get(code.id, 0)) for code, said in shown]
    log.debug("codes listed", found=view.found, sort=view.by, page=view.page)
    return admin_page(
        request,
        signed,
        "devices/devices.html",
        {
            "title": SECTION_DEVICES,
            "here": DEVICES,
            "codes_path": CODES,
            "device_list": DEVICE_LIST,
            "view": view,
            "states": CODE_STATES,
            "state_words": STATE_WORDS,
            "codes": rows,
            "zone": site_zone(session),
            "uses_max": forms.USES_MAX,
            "days_max": forms.DAYS_MAX,
            "codes_max": forms.CODES_MAX,
            "problems": problems,
            "values": values,
        },
    )
