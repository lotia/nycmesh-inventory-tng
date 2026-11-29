"""What the tests of lines recorded with more than was moved share
(tests/inventory_tng/stock/open_packages/test_over_recorded_*.py)."""

from http import HTTPStatus
from typing import Any, Final

from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from inventory_tng.models.catalogue import ItemPackage
from inventory_tng.models.stock import (
    AdjustmentReason,
    LedgerTransaction,
    Movement,
    OpenPackage,
    OverRecorded,
)
from inventory_tng.stock import ledger
from inventory_tng.stock.ledger import Form
from inventory_tng.stock.open_packages import over_recorded
from inventory_tng.stock.queries import item_moved

from helpers.api_json import as_sent
from helpers.markup import Element, read
from helpers.stock import (
    URL,
    Place,
    Spools,
    cut,
    length,
    opened_line,
    opening,
    received,
    retire,
    sealed_line,
    unit_of,
)

PAGE: Final = "/admin/stock/recorded-more"


def bagged(bags: ItemPackage, n: int) -> dict[str, object]:
    return {
        "item_id": bags.item_id,
        "quantity": str(50 * n),
        "unit": unit_of(bags),
        "package_id": bags.id,
        "package_size": "50",
    }


def checks(session: Session) -> list[OverRecorded]:
    session.expire_all()
    return list(session.scalars(select(OverRecorded).order_by(OverRecorded.id)))


def recorded_then_changed(
    client: TestClient, first: dict[str, Any], **changed: object
) -> dict[str, Any]:
    """`first` recorded, then sent again changed under its key, as a page
    sends a cart put back with `first`'s lines (changed_from, unless
    `changed` says otherwise): the 409."""
    assert client.post(URL, json=as_sent(first)).status_code == HTTPStatus.CREATED
    response = client.post(
        URL, json=as_sent(first | {"changed_from": first["lines"]} | changed)
    )
    assert response.status_code == HTTPStatus.CONFLICT
    return response.json()


def one_bag_waits(client: TestClient, place: Place, bags: ItemPackage) -> None:
    """Two bags recorded, then one: one bag waits. Through the API, as a
    page sends it; stock.raise_check raises a check on a written transaction
    directly."""
    first = place.batch(lines=[bagged(bags, 2)])
    recorded_then_changed(client, first, lines=[bagged(bags, 1)])


def answered(
    client: TestClient, session: Session, action: str, **form: str
) -> Response:
    """`form` sent to the one waiting's `action`, as seen."""
    (check,) = checks(session)
    data = {"seen": over_recorded.seen(check)} | form
    return client.post(f"{PAGE}/{check.id}/{action}", data=data)


def radios_raised(client: TestClient, place: Place) -> None:
    """Three radios recorded moved from the store to the van, then one: two
    wait, loose at each end."""
    recorded_then_changed(
        client,
        place.batch(),
        lines=[{"item_id": place.item.id, "quantity": "1", "unit": place.item.unit}],
    )


def mark_checked(client: TestClient, session: Session, **form: str) -> Response:
    """The one waiting marked checked, as seen, with `form`'s reason."""
    return answered(client, session, "checked", **form)


def checked_forms(page: str) -> list[Element]:
    """Each Mark checked form on `page`."""
    return [
        form
        for form in read(page).all("form")
        if "/checked" in form.attrs.get("action", "")
    ]


def moved_whole(
    client: TestClient, spools: Spools, reported: str | None = None
) -> OpenPackage:
    """A spool's open package moved whole from the store to the van and
    recorded, then sent again without it: it waits, whole. With
    `reported`, the batch that moved it said that length was left on it."""
    made = spools.opened()
    whole = cut(made, "305") | {"whole": True}
    loose = {
        "item_id": spools.place.item.id,
        "quantity": "1",
        "unit": spools.place.item.unit,
    }
    lengths = [length(made, reported)] if reported else None
    recorded_then_changed(
        client,
        spools.place.batch(lines=[whole, loose], lengths=lengths),
        lines=[loose],
        lengths=None,
    )
    return made


def counted(
    admin_client: TestClient, session: Session, count: str, **form: str
) -> tuple[OverRecorded, Any]:
    """The one waiting, and the answer to its count sent as `count`, shown
    in its line's unit, as the page shows it."""
    (check,) = checks(session)
    _, unit = item_moved(session, check.movement_id)
    shown = {"unit": unit} | form
    return check, answered(admin_client, session, "count", count=count, **shown)


def adjustments(session: Session) -> list[tuple[object, ...]]:
    return [
        tuple(each)
        for each in session.execute(
            select(
                LedgerTransaction.from_location_id,
                LedgerTransaction.to_location_id,
                Movement.quantity,
                Movement.from_open_package_id,
                Movement.to_open_package_id,
                AdjustmentReason.name,
            )
            .join(Movement, Movement.transaction_id == LedgerTransaction.id)
            .join(AdjustmentReason, AdjustmentReason.id == LedgerTransaction.reason_id)
            .where(LedgerTransaction.kind == "adjustment")
        )
    ]


def adjustment_units(session: Session) -> list[str]:
    """The unit each adjustment's line was written in."""
    query = (
        select(Movement.unit)
        .join(LedgerTransaction, LedgerTransaction.id == Movement.transaction_id)
        .where(LedgerTransaction.kind == "adjustment")
    )
    return list(session.scalars(query))


def from_emptied_store(client: TestClient, session: Session) -> Place:
    """Three radios received into the store and moved to the van, then sent
    again as one: two wait, and the store holds nothing, retired."""
    place = Place(session)
    received(session, place)
    radios_raised(client, place)
    retire(session, place.store)
    return place


def correct(client: TestClient, session: Session) -> Response:
    return answered(client, session, "correct")


def count_ids(session: Session) -> list[int]:
    return list(
        session.scalars(
            select(LedgerTransaction.id)
            .where(LedgerTransaction.kind == "count")
            .order_by(LedgerTransaction.id)
        )
    )


def opening_raised(client: TestClient, spools: Spools) -> OverRecorded:
    """Both sealed spools in the store recorded opened, then one: one
    waits, sealed where it left, open (tracked) or loose where it
    arrived."""
    # A page sends a line for each tracked one opened, under its own key;
    # one line of them all for loose units.
    lines = (
        [opened_line(spools) for _ in range(2)]
        if spools.cable.track_opened
        else [sealed_line(spools, "610")]
    )
    first = opening(spools, *lines)
    recorded_then_changed(client, first, lines=[lines[0] | {"quantity": "305"}])
    (check,) = checks(spools.session)
    return check


def opened_into(session: Session, check: OverRecorded) -> Form:
    """The form its movement arrived in: the open package, or loose."""
    movement = session.get_one(Movement, check.movement_id)
    return Form(movement.to_package_id, movement.to_open_package_id)


def arrived_field(spools: Spools, into: Form) -> str:
    """The count form's field of the form an opening arrived in."""
    if into.open_package_id is not None:
        return f"opened_{into.open_package_id}"
    return loose_field(spools)


def loose_field(spools: Spools) -> str:
    return f"loose_{spools.cable.id}"


def sealed_field(spools: Spools) -> str:
    return f"sealed_{spools.cable.id}_{spools.spool.id}"


def reason_adjustments(session: Session, reason: str) -> list[Movement]:
    """The lines of adjustments with `reason`."""
    return list(
        session.scalars(
            select(Movement)
            .join(LedgerTransaction, LedgerTransaction.id == Movement.transaction_id)
            .join(AdjustmentReason, AdjustmentReason.id == LedgerTransaction.reason_id)
            .where(AdjustmentReason.name == reason)
        )
    )


def correct_check(
    session: Session, check: OverRecorded, seen: str, admin: int
) -> over_recorded.Settled:
    """Corrected as the page does: its places, then it. How it was settled."""
    held = over_recorded.places_of(session, check.id)
    ledger.lock_places(session, held)
    return over_recorded.correct(session, check.id, seen, admin, held)
