"""Locations: stores, the areas inside them, and vehicles
(docs/decisions/0003). A volunteer's custody is a location too, made and
retired with the volunteer, so it is shown here but changed there. The tree's
rules are places/locations.py's; this page says them in words. The list is
drawn by locations_list_page.py."""

from collections.abc import Mapping
from typing import Annotated, Final

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, Response
from sqlalchemy.orm import Session

from inventory_tng.admins.guards import AdminSignedIn, SignedIn
from inventory_tng.core.db.errors import attempt
from inventory_tng.core.db.locking import stale_since
from inventory_tng.core.db.sessions import DbSession
from inventory_tng.core.local_time import zone_at
from inventory_tng.core.phrases import Words, lazy_gettext
from inventory_tng.core.time_zones import zones
from inventory_tng.labels import labels
from inventory_tng.models.labels import Label
from inventory_tng.models.places import Location
from inventory_tng.places import locations, queries
from inventory_tng.places.forms import (
    KINDS,
    REFUSED_FIELDS,
    TAKEN,
    new_place,
    place_change,
)
from inventory_tng.places.locations_list_page import list_page, parents
from inventory_tng.places.paths import LOCATIONS
from inventory_tng.places.queries import changeable
from inventory_tng.web.admin_pages import (
    admin_page,
    current_rows,
    now,
    retirement,
    undo_retire,
)
from inventory_tng.web.forms import ALERTS, CHANGED, RULES, form_version, rule_words
from inventory_tng.web.navigation import SECTION_LOCATIONS
from inventory_tng.web.pages import not_found, redirect

router = APIRouter(include_in_schema=False)

CUSTODY: Final = lazy_gettext("Volunteer's custody")


def _location_page(
    request: Request,
    session: Session,
    signed: SignedIn,
    location: Location,
    problems: Mapping[str, Words] | None = None,
    values: Mapping[str, str] | None = None,
    alert: Words | None = None,
) -> HTMLResponse:
    """The location's page. `values`, its form sent back refused: only
    then are the page's problems its boxes' (`form_sent_back`,
    admin_page); a refused retire or bring-back says its problem beside
    the name, marking nothing (inventory-tng-1rmm)."""
    areas = queries.current_areas_of(session, location.id)
    return admin_page(
        request,
        signed,
        "places/location.html",
        {
            "title": location.name,
            "here": f"{LOCATIONS}/{location.id}",
            "back_link": (LOCATIONS, SECTION_LOCATIONS),
            "location": location,
            **retirement(session, location),
            "kind": KINDS.get(location.kind, CUSTODY),
            "areas": areas,
            "labels": labels.current_of(session, Label.location_id == location.id),
            "parents": parents(current_rows(session, Location), location),
            "zones": zones(location.time_zone),
            # What it takes when it has no zone of its own.
            "inherited": zone_at(session, location.parent_id),
            "problems": problems,
            "values": values,
            "alert": alert,
        },
    )


@router.get(LOCATIONS)
def list_locations(
    request: Request, signed: AdminSignedIn, session: DbSession, undo: str = ""
) -> Response:
    back = undo_retire(session, Location, undo, LOCATIONS)
    return list_page(request, session, signed, undo=back)


@router.post(LOCATIONS)
def add_location(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    name: Annotated[str, Form()] = "",
    kind: Annotated[str, Form()] = "",
    parent_id: Annotated[str, Form()] = "",
) -> Response:
    name = name.strip()
    form = {"name": name, "kind": kind, "parent_id": parent_id}
    parent, problems = new_place(session, name, kind, parent_id)
    location, broken = None, None
    if not problems:
        under = parent.id if parent else None
        location, broken = attempt(
            session, lambda: locations.add(session, name, kind, under)
        )
    if broken:
        problems[REFUSED_FIELDS.get(broken, "name")] = rule_words(broken, TAKEN)
    if location is None:
        return list_page(request, session, signed, problems=problems, values=form)
    session.commit()
    return redirect(f"{LOCATIONS}/{location.id}", notice="added")


@router.get(f"{LOCATIONS}/{{location_id}}")
def location(
    request: Request, signed: AdminSignedIn, session: DbSession, location_id: int
) -> Response:
    found = session.get(Location, location_id)
    if found is None:
        return not_found()
    return _location_page(request, session, signed, found)


@router.post(f"{LOCATIONS}/{{location_id}}")
def save_location(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    location_id: int,
    name: Annotated[str, Form()] = "",
    parent_id: Annotated[str, Form()] = "",
    time_zone: Annotated[str, Form()] = "",
    version: Annotated[str, Form()] = "",
) -> Response:
    found = changeable(session, location_id)
    if found is None:
        return not_found()
    seen = form_version(version)
    # Changed since it was shown: said before what is wrong with what was
    # typed (inventory-tng-ryjv).
    if stale_since(session, found, seen):
        return _location_page(request, session, signed, found, alert=RULES[CHANGED])
    name = name.strip()
    broken = None
    parent, problems = place_change(session, found, name, parent_id)

    if not problems:
        under = parent.id if parent else None
        zone = time_zone or None

        def save() -> None:
            locations.save(session, found, name, under, time_zone=zone, seen=seen)

        _, broken = attempt(session, save, location_id=location_id)
        if broken in ALERTS:
            alert = RULES[broken]
            return _location_page(request, session, signed, found, alert=alert)
        if broken:
            problems[REFUSED_FIELDS.get(broken, "name")] = rule_words(broken, TAKEN)
    if problems:
        values = {
            "name": name,
            "parent_id": parent_id,
            "time_zone": time_zone,
            "version": version,
        }
        return _location_page(request, session, signed, found, problems, values)
    session.commit()
    return redirect(f"{LOCATIONS}/{location_id}", notice="saved")


@router.post(f"{LOCATIONS}/{{location_id}}/retire")
def retire_location(
    request: Request, signed: AdminSignedIn, session: DbSession, location_id: int
) -> Response:
    found = changeable(session, location_id)
    if found is None:
        return not_found()
    _, broken = attempt(
        session,
        lambda: locations.retire(session, found, now()),
        location_id=location_id,
    )
    if broken:
        problems = {"name": rule_words(broken, TAKEN)}
        return _location_page(request, session, signed, found, problems)
    session.commit()
    return redirect(LOCATIONS, notice="retired", undo=str(location_id))


@router.post(f"{LOCATIONS}/{{location_id}}/restore")
def restore_location(
    request: Request, signed: AdminSignedIn, session: DbSession, location_id: int
) -> Response:
    found = changeable(session, location_id)
    if found is None:
        return not_found()
    _, broken = attempt(
        session, lambda: locations.restore(session, found), location_id=location_id
    )
    if broken:
        problems = {"name": RULES[broken]}
        return _location_page(request, session, signed, found, problems)
    session.commit()
    return redirect(f"{LOCATIONS}/{location_id}", notice="restored")
