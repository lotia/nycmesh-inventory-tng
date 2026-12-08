"""The locations list's page, drawn by locations_routes.py: the tree of
stores and the areas inside them, and volunteers' custody. A location's
page offers the same parents."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from fastapi import Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from inventory_tng.admins.guards import SignedIn
from inventory_tng.core.phrases import Words
from inventory_tng.models.places import STORE_KINDS, Location
from inventory_tng.places import queries
from inventory_tng.places.forms import KINDS
from inventory_tng.places.paths import LOCATIONS
from inventory_tng.volunteers.queries import volunteer_names
from inventory_tng.web.admin_pages import admin_page, current_rows
from inventory_tng.web.navigation import SECTION_LOCATIONS


@dataclass
class Place:
    """A location with the current areas inside it, for the tree."""

    location: Location
    areas: list[Place] = field(default_factory=list)


def _tree(locations: list[Location]) -> list[Place]:
    places = {location.id: Place(location) for location in locations}
    roots: list[Place] = []
    for place in places.values():
        parent = places.get(place.location.parent_id or 0)
        (parent.areas if parent else roots).append(place)
    return roots


def parents(current: list[Location], moving: Location | None = None) -> list[Location]:
    """Where an area may go: current stores and areas, but not itself."""
    return [
        location
        for location in current
        if location.kind in STORE_KINDS and (moving is None or location.id != moving.id)
    ]


def list_page(
    request: Request,
    session: Session,
    signed: SignedIn,
    *,
    problems: Mapping[str, Words] | None = None,
    values: Mapping[str, str] | None = None,
    undo: str | None = None,
) -> HTMLResponse:
    current = current_rows(session, Location)
    custody = [loc for loc in current if loc.kind == "custody"]
    volunteers = volunteer_names(session, [loc.volunteer_id for loc in custody])
    return admin_page(
        request,
        signed,
        "places/locations.html",
        {
            "title": SECTION_LOCATIONS,
            "undo": undo,
            "here": LOCATIONS,
            "tree": _tree([loc for loc in current if loc.kind != "custody"]),
            "custody": [(loc, volunteers.get(loc.volunteer_id, "")) for loc in custody],
            "retired": queries.retired_places(session),
            "kinds": KINDS,
            "parents": parents(current),
            "problems": problems,
            "values": values,
        },
    )
