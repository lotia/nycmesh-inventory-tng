"""Locations: stores, areas and vehicles (places/locations_routes.py,
locations_list_page.py)."""

import re
from http import HTTPStatus

from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.orm import Session

from inventory_tng.models.names import NAME_MAX
from inventory_tng.models.places import Location
from inventory_tng.models.volunteers import Volunteer
from inventory_tng.places.forms import PICK_WHAT, PICK_WHERE, TAKEN
from inventory_tng.places.paths import LOCATIONS
from inventory_tng.web.forms import PICK_A_ZONE, RULES, name_up_to

from helpers.markup import options, read, text
from helpers.rows import add, history, named, shown, tag
from helpers.stock import Place, write


def place(
    session: Session, name: str, kind: str, parent: Location | None = None
) -> Location:
    return add(
        session,
        Location(name=name, kind=kind, parent_id=parent.id if parent else None),
    )


def test_adding_a_store_and_an_area_inside_it(
    admin_client: TestClient, session: Session
) -> None:
    admin_client.post(LOCATIONS, data={"name": "Hub", "kind": "store"})
    hub = named(session, Location, "Hub")
    assert (history(session, "location", hub.id)[0].actor or "").startswith("admin:")
    admin_client.post(
        LOCATIONS, data={"name": "Shelf A", "kind": "area", "parent_id": str(hub.id)}
    )
    assert named(session, Location, "Shelf A").parent_id == hub.id
    page = text(admin_client.get(LOCATIONS))
    assert page.index("Hub") < page.index("Shelf A")


def test_the_place_an_area_is_part_of_is_named_by_no_preposition(
    admin_client: TestClient, session: Session
) -> None:
    """The picker says what an area is part of, not where it sits in it;
    with no kind of place to choose a preposition for (Ali, 2026-11-22)."""
    hub = place(session, "Hub", "store")
    shelf = place(session, "Shelf", "area", hub)
    adding = read(admin_client.get(LOCATIONS).text)
    adding.one("label", "Part of for an area only Nothing Hub Shelf")
    assert ("area", "Area", False) in options(adding.one("select", name="kind"))
    shown_hub = read(admin_client.get(f"{LOCATIONS}/{hub.id}").text)
    shown_hub.one("section", "Areas Shelf")
    shown_shelf = read(admin_client.get(f"{LOCATIONS}/{shelf.id}").text)
    shown_shelf.one("label", "Part of Hub")


def test_an_area_needs_a_place_to_be(admin_client: TestClient) -> None:
    refused = admin_client.post(LOCATIONS, data={"name": "Shelf", "kind": "area"})
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert str(PICK_WHERE) in text(refused)


def test_a_place_needs_a_kind_and_an_area_keeps_a_place(
    admin_client: TestClient, session: Session
) -> None:
    refused = admin_client.post(LOCATIONS, data={"name": "Shelf", "kind": "cave"})
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert str(PICK_WHAT) in text(refused)
    nameless = admin_client.post(LOCATIONS, data={"name": " ", "kind": "store"})
    assert nameless.status_code == HTTPStatus.BAD_REQUEST
    assert name_up_to(NAME_MAX) in text(nameless)
    hub = place(session, "Hub", "store")
    shelf = place(session, "Shelf", "area", hub)
    form = {"name": "Shelf", "parent_id": "", "version": shown(shelf)}
    refused = admin_client.post(f"{LOCATIONS}/{shelf.id}", data=form)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert str(PICK_WHERE) in text(refused)


def test_an_area_is_part_of_a_store_or_area_not_a_vehicle(
    admin_client: TestClient, session: Session
) -> None:
    van = place(session, "Van", "vehicle")
    refused = admin_client.post(
        LOCATIONS, data={"name": "Glovebox", "kind": "area", "parent_id": str(van.id)}
    )
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert "An area is part of a store or another area." in text(refused)


def test_names_are_unique_beside_each_other_only(
    admin_client: TestClient, session: Session
) -> None:
    hub = place(session, "Hub", "store")
    depot = place(session, "Depot", "store")
    place(session, "Shelf A", "area", hub)
    taken = admin_client.post(
        LOCATIONS, data={"name": "shelf a", "kind": "area", "parent_id": str(hub.id)}
    )
    assert str(TAKEN) in text(taken)
    elsewhere = admin_client.post(
        LOCATIONS, data={"name": "Shelf A", "kind": "area", "parent_id": str(depot.id)}
    )
    assert elsewhere.status_code == HTTPStatus.SEE_OTHER


def test_moving_an_area_but_never_into_part_of_itself(
    admin_client: TestClient, session: Session
) -> None:
    hub = place(session, "Hub", "store")
    depot = place(session, "Depot", "store")
    shelf = place(session, "Shelf", "area", hub)
    bin_ = place(session, "Bin", "area", shelf)
    path = f"{LOCATIONS}/{shelf.id}"
    assert (
        admin_client.post(
            path,
            data={"name": "Shelf", "parent_id": str(depot.id), "version": shown(shelf)},
        ).status_code
        == HTTPStatus.SEE_OTHER
    )
    assert shelf.parent_id == depot.id
    # A move under its own area is refused.
    form = {"name": "Shelf", "parent_id": str(bin_.id), "version": shown(shelf)}
    loop = admin_client.post(path, data=form)
    assert loop.status_code == HTTPStatus.BAD_REQUEST
    assert "That would make it part of itself." in text(loop)
    assert shelf.parent_id == depot.id


def test_retiring_needs_its_areas_gone_first(
    admin_client: TestClient, session: Session
) -> None:
    hub = place(session, "Hub", "store")
    shelf = place(session, "Shelf", "area", hub)
    refused = admin_client.post(f"{LOCATIONS}/{hub.id}/retire")
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert "places are still part of it:" in text(refused)
    admin_client.post(f"{LOCATIONS}/{shelf.id}/retire")
    assert (
        admin_client.post(f"{LOCATIONS}/{hub.id}/retire").status_code
        == HTTPStatus.SEE_OTHER
    )
    # Bringing the area back first is refused: its store is retired.
    back = admin_client.post(f"{LOCATIONS}/{shelf.id}/restore")
    assert "Its place is retired" in text(back)
    admin_client.post(f"{LOCATIONS}/{hub.id}/restore")
    assert (
        admin_client.post(f"{LOCATIONS}/{shelf.id}/restore").status_code
        == HTTPStatus.SEE_OTHER
    )
    assert shelf.retired_at is None


def test_custody_is_shown_but_changed_with_the_volunteer(
    admin_client: TestClient, session: Session
) -> None:
    ada = add(session, Volunteer(name="Ada"))
    custody = add(
        session, Location(name="Ada's bag", kind="custody", volunteer_id=ada.id)
    )
    page = text(admin_client.get(LOCATIONS))
    assert "Held by volunteers" in page
    assert "Ada's bag" in page
    path = f"{LOCATIONS}/{custody.id}"
    assert (
        admin_client.post(path, data={"name": "Mine"}).status_code
        == HTTPStatus.NOT_FOUND
    )
    assert admin_client.post(f"{path}/retire").status_code == HTTPStatus.NOT_FOUND
    assert admin_client.post(f"{path}/restore").status_code == HTTPStatus.NOT_FOUND
    assert "change it with the volunteer" in text(admin_client.get(path))


def test_a_place_holding_stock_is_not_retired(
    admin_client: TestClient, session: Session
) -> None:
    """Once retired it could be neither counted nor adjusted."""
    stock = Place(session)
    write(session, stock)  # Three into the van.
    refused = admin_client.post(f"{LOCATIONS}/{stock.van.id}/retire")
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert str(RULES["location_holds_stock"]) in text(refused)
    assert stock.van.retired_at is None


def test_a_place_needs_a_name(admin_client: TestClient, session: Session) -> None:
    hub = place(session, "Hub", "store")
    refused = admin_client.post(
        f"{LOCATIONS}/{hub.id}", data={"name": " ", "version": shown(hub)}
    )
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert hub.name == "Hub"


def test_a_location_has_a_zone_of_its_own_or_its_parents(
    admin_client: TestClient, session: Session
) -> None:
    store = add(session, Location(name=f"Hub {tag()}", kind="store"))
    page = text(admin_client.get(f"{LOCATIONS}/{store.id}"))
    assert "The site's (America/New_York)" in page
    form = {"name": store.name, "time_zone": "America/Chicago", "version": shown(store)}
    assert (
        admin_client.post(f"{LOCATIONS}/{store.id}", data=form).status_code
        == HTTPStatus.SEE_OTHER
    )
    assert store.time_zone == "America/Chicago"
    area = add(session, Location(name="Shelf", kind="area", parent_id=store.id))
    assert "Its parent's (America/Chicago)" in text(
        admin_client.get(f"{LOCATIONS}/{area.id}")
    )
    refused = admin_client.post(
        f"{LOCATIONS}/{store.id}",
        data=form | {"time_zone": "Mars/Olympus", "version": shown(store)},
    )
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    # Under the zone, not the name.
    assert re.search(
        rf"Time zone.*{re.escape(str(PICK_A_ZONE))}", text(refused), re.DOTALL
    )


def test_a_zone_these_rules_dropped_stays_through_a_rename(
    admin_client: TestClient, session: Session
) -> None:
    """Shown first in the list, so a save keeps it; checked only if changed."""
    store = add(session, Location(name=f"Hub {tag()}", kind="store"))
    session.execute(
        update(Location).where(Location.id == store.id).values(time_zone="Gone/Away")
    )
    session.expire(store)
    page = admin_client.get(f"{LOCATIONS}/{store.id}").text
    assert (None, "Gone/Away", True) in options(page)
    form = {"name": "Renamed", "time_zone": "Gone/Away", "version": shown(store)}
    assert (
        admin_client.post(f"{LOCATIONS}/{store.id}", data=form).status_code
        == HTTPStatus.SEE_OTHER
    )
    assert (store.name, store.time_zone) == ("Renamed", "Gone/Away")
