"""The volunteers list's page, drawn by volunteers_routes.py, as its
query string asks for it."""

from collections.abc import Mapping
from typing import Annotated, Final

from fastapi import Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import exists, func, not_
from sqlalchemy.orm import Session

from inventory_tng.admins.guards import SignedIn
from inventory_tng.core.phrases import Words, lazy_gettext
from inventory_tng.models.places import Location
from inventory_tng.models.volunteers import Volunteer
from inventory_tng.volunteers import queries
from inventory_tng.volunteers.paths import VOLUNTEERS
from inventory_tng.web.admin_pages import admin_page
from inventory_tng.web.listing import AskedView, Listing, Searched, Sort, Sorting
from inventory_tng.web.navigation import SECTION_VOLUNTEERS

BRING_THEM_BACK: Final = lazy_gettext("Bring them back")


# Whether a volunteer holds stock: has a current custody location.
HOLDS: Final = exists().where(
    Location.kind == "custody",
    Location.retired_at.is_(None),
    Location.volunteer_id == Volunteer.id,
)
# How the volunteers list sorts: by name, as it always has, or by whether
# they hold stock, those who do first (Ali, 2026-11-15, inventory-tng-qwb).
SORTING: Final = Sorting(
    "name",
    {
        "name": Sort.of(func.lower(Volunteer.name)),
        "holds": Sort.of(HOLDS, first="desc"),
    },
)
# What the holds-stock filter offers.
HOLDING: Final = {"yes": HOLDS, "no": not_(HOLDS)}

# How the volunteers list finds one: by name.
SEARCHED: Final = Searched(
    VOLUNTEERS, Volunteer, Volunteer.search_text, Volunteer.name, sorting=SORTING
)


def _listed(
    asked: AskedView,
    q: str = "",
    show: str = "",
    pick: str = "",
    holds: str = "",
) -> Listing[Volunteer]:
    """The volunteers list as its query string asks for it, with its filter
    by holding stock or not (Ali, 2026-11-15): anything else is none."""
    held = HOLDING.get(holds)
    return SEARCHED.read(
        q,
        show,
        pick,
        asked,
        filters={"holds": holds if held is not None else ""},
        where=[held] if held is not None else (),
    )


Listed = Annotated[Listing[Volunteer], Depends(_listed)]


def list_page(
    request: Request,
    session: Session,
    signed: SignedIn,
    *,
    listing: Listing[Volunteer] | None = None,
    problems: Mapping[str, Words] | None = None,
    values: Mapping[str, str] | None = None,
    undo: str | None = None,
) -> HTMLResponse:
    listing = (listing or SEARCHED.read()).find(session)
    shown = [v.id for v in listing.rows]
    holders = queries.ids_where(session, shown, HOLDS)
    merged_into = {v.merged_into_id for v in listing.rows} - {None}
    names = queries.volunteer_names(session, merged_into) if merged_into else {}
    return admin_page(
        request,
        signed,
        "volunteers/volunteers.html",
        {
            "title": SECTION_VOLUNTEERS,
            "undo": undo,
            "undo_words": BRING_THEM_BACK,
            "here": VOLUNTEERS,
            "listing": listing,
            "holders": holders,
            "names": names,
            "problems": problems,
            "values": values,
        },
    )
