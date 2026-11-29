"""The ledger (docs/decisions/0003): its rules, which insert_transaction
enforces, the privileges that keep it append-only, and the batch endpoint
the scan page saves to."""

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from http import HTTPStatus
from typing import Any, Final

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, insert, select, text, update
from sqlalchemy.orm import Session
from structlog.testing import capture_logs

from inventory_tng.catalogue import items
from inventory_tng.catalogue.units import changes
from inventory_tng.core.db.sessions import set_actor
from inventory_tng.core.history import LEDGER
from inventory_tng.core.local_time import DEFAULT_ZONE, zone_at
from inventory_tng.models.admins import Admin
from inventory_tng.models.catalogue import Item
from inventory_tng.models.core import CatalogueHistory
from inventory_tng.models.places import Location
from inventory_tng.models.stock import AdjustmentReason, LedgerTransaction, Movement
from inventory_tng.scan.batch import retired_sides
from inventory_tng.scan.batch_schemas import BodyRefusedReply
from inventory_tng.stock.balance import balance, countable, retired_places_holding_stock
from inventory_tng.stock.counts.counts import record_adjustment, record_count
from inventory_tng.stock.ledger import (
    Entry,
    insert_transaction,
    line_breaks,
    lines_break,
    on_order_after,
    repeated,
)
from inventory_tng.stock.moments import Moment

from helpers.api_json import as_sent
from helpers.rows import add, breaks, item_fields, named, refused, tag, violates
from helpers.stock import URL, Place, received, retire, stocked, write


@pytest.fixture
def client(registered_client: TestClient) -> TestClient:
    """Every request here is from a registered device."""
    return registered_client


def saved(session: Session, key: str) -> list[LedgerTransaction]:
    return list(
        session.scalars(
            select(LedgerTransaction).where(LedgerTransaction.idempotency_key == key)
        )
    )


def balances(session: Session, *items: Item) -> dict[tuple[int, int], Decimal]:
    rows = session.execute(
        select(balance.c.item_id, balance.c.location_id, balance.c.quantity).where(
            balance.c.item_id.in_([item.id for item in items])
        )
    )
    return {(item_id, location_id): quantity for item_id, location_id, quantity in rows}


# The batch endpoint.


def test_a_batch_is_written_whole(
    client: TestClient, session: Session, place: Place
) -> None:
    lines = [
        {"item_id": place.item.id, "quantity": "3", "unit": place.item.unit},
        {"item_id": place.cable.id, "quantity": "12.5", "unit": place.cable.unit},
    ]
    with capture_logs() as logs:
        response = client.post(URL, json=as_sent(place.batch(lines=lines)))
    assert response.status_code == HTTPStatus.CREATED
    transaction = session.get_one(LedgerTransaction, response.json()["transactionId"])
    assert (transaction.kind, transaction.volunteer_id) == ("move", place.volunteer.id)
    assert transaction.device_id is not None
    assert balances(session, place.item, place.cable) == {
        (place.item.id, place.store.id): Decimal(-3),
        (place.item.id, place.van.id): Decimal(3),
        (place.cable.id, place.store.id): Decimal("-12.5"),
        (place.cable.id, place.van.id): Decimal("12.5"),
    }
    (line,) = [line for line in logs if line["event"] == "transaction recorded"]
    assert line["transaction_id"] == transaction.id
    assert line["lines"] == len(lines)


def test_a_batch_sent_again_is_written_once(
    client: TestClient, session: Session, place: Place
) -> None:
    batch = place.batch()
    first = client.post(URL, json=as_sent(batch))
    again = client.post(URL, json=as_sent(batch))
    assert (first.status_code, again.status_code) == (HTTPStatus.CREATED, HTTPStatus.OK)
    assert first.json() == again.json()
    assert len(saved(session, batch["key"])) == 1


def test_a_key_cannot_be_used_for_another_batch(
    client: TestClient, place: Place
) -> None:
    batch = place.batch()
    assert client.post(URL, json=as_sent(batch)).status_code == HTTPStatus.CREATED
    changed = batch | {
        "lines": [{"item_id": place.item.id, "quantity": "4", "unit": place.item.unit}]
    }
    response = client.post(URL, json=as_sent(changed))
    assert (response.status_code, response.json()["reason"]) == (
        HTTPStatus.CONFLICT,
        "key_reused",
    )


def test_a_refusal_names_each_bad_line(
    client: TestClient, session: Session, place: Place
) -> None:
    lines = [
        {"item_id": place.item.id, "quantity": "1", "unit": place.item.unit},
        {"item_id": 999999, "quantity": "1", "unit": "each"},
        {"item_id": place.item.id, "quantity": "1.5", "unit": place.item.unit},
        {"item_id": place.cable.id, "quantity": "1.5", "unit": place.cable.unit},
    ]
    batch = place.batch(lines=lines, to_location_id=999999, volunteer_id=999999)
    response = client.post(URL, json=as_sent(batch))
    assert response.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    assert [(p["loc"], p["type"]) for p in response.json()["detail"]] == [
        (["body", "volunteerId"], "not_found"),
        (["body", "toLocationId"], "not_found"),
        (["body", "lines", 0, "itemId"], "repeated"),
        (["body", "lines", 1, "itemId"], "not_found"),
        (["body", "lines", 2, "itemId"], "repeated"),
        (["body", "lines", 2, "quantity"], "not_whole"),
    ]
    # Kinds, never words: the scan page words each kind itself.
    assert {tuple(p) for p in response.json()["detail"]} == {("type", "loc")}
    assert saved(session, batch["key"]) == []


def test_a_body_that_cannot_be_a_batch_is_refused_as_the_schema_says(
    client: TestClient, place: Place
) -> None:
    """FastAPI's own 422, in pydantic's types and words, is the other shape
    the route declares (BodyRefusedReply)."""
    batch = place.batch(lines=[{"item_id": place.item.id, "unit": "each"}])
    response = client.post(URL, json=as_sent(batch))
    assert response.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    refused = BodyRefusedReply.model_validate(response.json())
    assert [(p.loc, p.type) for p in refused.detail] == [
        (["body", "lines", 0, "quantity"], "missing")
    ]


def test_a_batch_naming_an_item_twice_is_refused(
    client: TestClient, session: Session, place: Place
) -> None:
    """Each line of the item is named, nothing is written, and the key is
    still free for the batch put right."""
    lines = [
        {"item_id": place.item.id, "quantity": "3", "unit": place.item.unit},
        {"item_id": place.cable.id, "quantity": "1", "unit": place.cable.unit},
        {"item_id": place.item.id, "quantity": "2", "unit": place.item.unit},
    ]
    batch = place.batch(lines=lines)
    response = client.post(URL, json=as_sent(batch))
    assert response.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    assert [(p["loc"], p["type"]) for p in response.json()["detail"]] == [
        (["body", "lines", 0, "itemId"], "repeated"),
        (["body", "lines", 2, "itemId"], "repeated"),
    ]
    assert saved(session, batch["key"]) == []
    assert balances(session, place.item, place.cable) == {}
    quantity = 5
    merged = batch | {
        "lines": [
            {
                "item_id": place.item.id,
                "quantity": str(quantity),
                "unit": place.item.unit,
            }
        ]
    }
    first = client.post(URL, json=as_sent(merged))
    again = client.post(URL, json=as_sent(merged))
    assert (first.status_code, again.status_code) == (HTTPStatus.CREATED, HTTPStatus.OK)
    assert balances(session, place.item)[(place.item.id, place.van.id)] == quantity


@pytest.mark.parametrize(
    "fields",
    [
        {"to_location_id": None},
        {"kind": "receipt"},
        {"kind": "install"},
        {"install_number": 1234},
        {"kind": "count"},
        {"lines": []},
        {"lines": [{"item_id": 1, "quantity": "0", "unit": "each"}]},
        # Not ids at all, and never past the database's integer.
        {"volunteer_id": -1},
        {"kind": "install", "to_location_id": None, "install_number": 2**31},
    ],
)
def test_a_batch_that_cannot_be_is_refused(
    client: TestClient, place: Place, fields: dict[str, Any]
) -> None:
    assert (
        client.post(URL, json=as_sent(place.batch(**fields))).status_code
        == HTTPStatus.UNPROCESSABLE_CONTENT
    )


def test_an_unregistered_device_saves_nothing(
    client: TestClient, session: Session, place: Place
) -> None:
    client.cookies.clear()
    batch = place.batch()
    response = client.post(URL, json=as_sent(batch))
    assert (response.status_code, response.json()) == (
        HTTPStatus.FORBIDDEN,
        {"reason": "unregistered"},
    )
    assert saved(session, batch["key"]) == []


def test_a_retired_volunteer_is_still_accepted(
    client: TestClient, session: Session, place: Place
) -> None:
    """The batch may have waited in the outbox while they were merged."""
    place.volunteer.retired_at = datetime.now(UTC)
    session.flush()
    assert (
        client.post(URL, json=as_sent(place.batch())).status_code == HTTPStatus.CREATED
    )


def test_an_install_records_its_install_number(
    client: TestClient, session: Session, place: Place
) -> None:
    install_number = 1234
    batch = place.batch(
        kind="install", to_location_id=None, install_number=install_number
    )
    response = client.post(URL, json=as_sent(batch))
    assert response.status_code == HTTPStatus.CREATED
    transaction = session.get_one(LedgerTransaction, response.json()["transactionId"])
    assert transaction.install_number == install_number
    assert balances(session, place.item) == {(place.item.id, place.store.id): -3}


@pytest.mark.parametrize(
    ("on_order", "received", "after"),
    [
        (Decimal(5), Decimal(3), Decimal(2)),
        (Decimal(5), Decimal(8), Decimal(0)),
        (Decimal("2.5"), Decimal("2.5"), Decimal(0)),
    ],
)
def test_on_order_goes_down_by_what_arrives(
    on_order: Decimal, received: Decimal, after: Decimal
) -> None:
    assert on_order_after(on_order, received) == after


def test_a_receipt_lowers_on_order_but_not_below_zero(
    client: TestClient, session: Session, place: Place
) -> None:
    place.item.on_order = Decimal(5)
    place.cable.on_order = Decimal(100)
    session.flush()
    lines = [
        {"item_id": place.item.id, "quantity": "8", "unit": place.item.unit},
        {"item_id": place.cable.id, "quantity": "30", "unit": place.cable.unit},
    ]
    batch = place.batch(kind="receipt", from_location_id=None, lines=lines)
    assert client.post(URL, json=as_sent(batch)).status_code == HTTPStatus.CREATED
    session.expire_all()
    assert (place.item.on_order, place.cable.on_order) == (0, 70)
    actor = session.scalar(
        select(CatalogueHistory.actor)
        .where(
            CatalogueHistory.table_name == "item",
            CatalogueHistory.row_id == place.item.id,
        )
        .order_by(CatalogueHistory.id.desc())
        .limit(1)
    )
    assert actor == f"volunteer:{place.volunteer.id}"


# The ledger's rules, without the database.


@pytest.mark.parametrize(
    ("kind", "unit", "amount", "retired", "broken"),
    [
        ("move", "each", Decimal(1), False, []),
        ("move", "each", Decimal("1.5"), False, ["movement_whole_units"]),
        ("move", "m", Decimal("1.5"), False, []),
        ("receipt", "each", Decimal(1), True, ["receipt_retired_item"]),
        # What is left of a retired item may still go, or be counted.
        ("move", "each", Decimal(1), True, []),
        ("install", "each", Decimal(1), True, []),
        ("count", "each", Decimal(1), True, []),
        ("adjustment", "each", Decimal(1), True, []),
        # Every rule broken is named, in this order.
        (
            "receipt",
            "each",
            Decimal("1.5"),
            True,
            ["movement_whole_units", "receipt_retired_item"],
        ),
    ],
)
def test_the_rules_a_line_breaks(
    kind: str, unit: str, amount: Decimal, retired: bool, broken: list[str]
) -> None:
    item = Item(unit=unit, retired_at=datetime.now(UTC) if retired else None)
    assert line_breaks(kind, item, amount) == broken


def test_each_line_is_checked_on_its_own() -> None:
    """A line of an item not held is the foreign key's to refuse."""
    radio = Item(id=1, unit="each")
    lines = [(1, Decimal(1)), (2, Decimal(1)), (1, Decimal("1.5"))]
    assert lines_break("move", {1: radio}, lines) == [
        [],
        None,
        ["movement_whole_units"],
    ]


@pytest.mark.parametrize(
    ("item_ids", "twice"),
    [
        ([1], set()),
        ([1, 2, 3], set()),
        ([1, 2, 1], {0, 2}),
        ([4, 4, 5, 5, 4], {0, 1, 2, 3, 4}),
        # None names no item, so repeats none.
        ([None, 1, None], set()),
    ],
)
def test_a_repeated_item_names_each_of_its_lines(
    item_ids: list[int | None], twice: set[int]
) -> None:
    assert repeated(item_ids) == twice


# The ledger's rules, on PostgreSQL: each refused by the function that
# writes it.


def test_a_transaction_has_movements(session: Session, place: Place) -> None:
    """All but a count, which may find what the records say (the initial
    migration)."""
    header = {"kind": "receipt", "to_location_id": place.store.id}
    with breaks(session, "ledger_transaction_lines"):
        insert_transaction(session, uuid.uuid4(), header, [])


def test_items_counted_in_each_move_in_whole_units(
    session: Session, place: Place
) -> None:
    """In an adjustment too, which never passes through a batch's checks."""
    admin = add(session, Admin(username="ada"))
    reason = named(session, AdjustmentReason, "Found")
    with breaks(session, "movement_whole_units"):
        record_adjustment(
            session,
            uuid.uuid4(),
            admin.id,
            place.store.id,
            place.item.id,
            Decimal("0.5"),
            found=True,
            reason_id=reason.id,
        )


def test_a_retired_item_is_never_received(session: Session, place: Place) -> None:
    """Whoever writes it: not only the batch endpoint."""
    retire(session, place.item)
    header = {"kind": "receipt", "to_location_id": place.store.id}
    with breaks(session, "receipt_retired_item"):
        insert_transaction(session, uuid.uuid4(), header, [(place.item.id, Decimal(1))])


def test_an_item_is_on_one_line_whoever_writes(session: Session, place: Place) -> None:
    """Not only the scan API and the count page, which say which lines: a
    second line of an item is refused, never dropped (inventory-tng-8i4.122)."""
    header = {"kind": "receipt", "to_location_id": place.store.id}
    twice = [(place.item.id, Decimal(1)), (place.item.id, Decimal(2))]
    with breaks(session, "movement_item_once"):
        insert_transaction(session, uuid.uuid4(), header, twice)
    admin = add(session, Admin(username="ada"))
    with breaks(session, "movement_item_once"):
        record_count(
            session, uuid.uuid4(), admin.id, place.store.id, twice, Moment(0, 0)
        )
    assert not session.scalars(select(LedgerTransaction)).all()


def test_an_item_once_in_a_transaction_is_the_databases_too(
    session: Session, place: Place
) -> None:
    header = {"kind": "receipt", "to_location_id": place.store.id}
    lines = [(place.item.id, Decimal(1))]
    transaction = insert_transaction(session, uuid.uuid4(), header, lines)
    assert transaction is not None
    with violates(session, "uq_movement_line"):
        session.execute(
            insert(Movement).values(
                transaction_id=transaction.id,
                item_id=place.item.id,
                quantity=1,
                unit=place.item.unit,
            )
        )


def test_a_line_of_no_item_is_the_foreign_keys_to_refuse(
    session: Session, place: Place
) -> None:
    """Given a unit, as it has none of its own to be written in."""
    header = {"kind": "receipt", "to_location_id": place.store.id}
    line = Entry(999999, Decimal(1), unit="each")
    with violates(session, "fk_movement_item_id_item"):
        insert_transaction(session, uuid.uuid4(), header, [line])


# Each line records the unit it was entered in (inventory-tng-2rlr)


def _units(session: Session, transaction_id: int) -> list[str]:
    return list(
        session.scalars(
            select(Movement.unit).where(Movement.transaction_id == transaction_id)
        )
    )


def test_lines_record_the_unit_they_were_shown_or_counted_in(
    session: Session, place: Place
) -> None:
    """A batch's line in the unit the scan page showed; a count's, read
    from the records, and an adjustment's, as its form showed it, in the
    cable's."""
    line: dict[str, object] = {"item_id": place.cable.id, "quantity": "50", "unit": "m"}
    receipt = received(session, place, [line])
    assert _units(session, receipt.id) == ["m"]
    admin = add(session, Admin(username=f"ada-{tag()}"))
    (counted,) = record_count(
        session,
        uuid.uuid4(),
        admin.id,
        place.store.id,
        [(place.cable.id, Decimal(40))],
        Moment(receipt.id, 1),
    ).written
    found = named(session, AdjustmentReason, "Found")
    (adjusted,) = record_adjustment(
        session,
        uuid.uuid4(),
        admin.id,
        place.store.id,
        place.cable.id,
        Decimal("2.5"),
        found=True,
        reason_id=found.id,
        shown_unit="m",
    )
    assert [_units(session, each.id) for each in (counted, adjusted)] == [["m"]] * 2


def test_a_line_in_another_unit_than_its_items_is_refused(
    session: Session, place: Place
) -> None:
    """Never written in a unit its item is not counted in: the page that
    showed it checks first (units_shown), and the ledger holds it too."""
    header = {"kind": "receipt", "to_location_id": place.store.id}
    line = Entry(place.cable.id, Decimal(50), unit="ft")
    with breaks(session, "movement_unit"):
        insert_transaction(session, uuid.uuid4(), header, [line])
    assert not session.scalars(select(Movement)).all()


def test_a_batch_cannot_say_when(
    client: TestClient, session: Session, place: Place
) -> None:
    """A createdAt sent with a batch is refused, as any field the schema
    does not name is (core/api_schemas): the database's now() is when it
    happened."""
    long_ago = datetime(2020, 1, 1, tzinfo=UTC)
    response = client.post(
        URL, json=as_sent(place.batch(created_at=long_ago.isoformat()))
    )
    assert response.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    [problem] = response.json()["detail"]
    assert (problem["type"], problem["loc"]) == (
        "extra_forbidden",
        ["body", "createdAt"],
    )
    assert not session.scalars(select(LedgerTransaction)).all()


def test_a_batch_spelt_in_snake_case_is_refused(
    client: TestClient, session: Session, place: Place
) -> None:
    """The API takes camelCase only (Ali, 2026-11-28): a batch spelt by
    the Python names is refused, saying so, and nothing is written."""
    response = client.post(URL, json=place.batch())
    assert response.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    [problem] = response.json()["detail"]
    assert (problem["type"], problem["loc"]) == ("python_name", ["body"])
    assert "volunteerId" in problem["msg"]
    assert not session.scalars(select(LedgerTransaction)).all()


def test_the_server_clock_decides_when_whoever_writes(
    session: Session, place: Place
) -> None:
    """insert_transaction ignores a created_at in its header too."""
    long_ago = datetime(2020, 1, 1, tzinfo=UTC)
    header = {
        "kind": "receipt",
        "to_location_id": place.store.id,
        "created_at": long_ago,
    }
    lines = [(place.item.id, Decimal(1))]
    transaction = insert_transaction(session, uuid.uuid4(), header, lines)
    assert transaction is not None
    assert transaction.created_at > long_ago + timedelta(days=365)


# The privileges that keep the ledger append-only.


@pytest.fixture
def written(session: Session, place: Place) -> LedgerTransaction:
    set_actor(session, "system:test")
    return write(session, place)


CHANGES: Final = pytest.mark.parametrize(
    "change",
    [
        lambda t: (
            update(LedgerTransaction)
            .where(LedgerTransaction.id == t.id)
            .values(kind="adjustment")
        ),
        lambda t: delete(LedgerTransaction).where(LedgerTransaction.id == t.id),
        lambda t: (
            update(Movement).where(Movement.transaction_id == t.id).values(quantity=1)
        ),
        lambda t: delete(Movement).where(Movement.transaction_id == t.id),
    ],
    ids=[
        "update transaction",
        "delete transaction",
        "update movement",
        "delete movement",
    ],
)


@CHANGES
def test_the_app_may_not_change_the_ledger(
    session: Session, written: LedgerTransaction, change: Callable[..., Any]
) -> None:
    """Its login lacks the privileges (the initial migration)."""
    with refused(session):
        session.execute(change(written))


@pytest.mark.parametrize("table", LEDGER)
def test_the_app_may_not_truncate_the_ledger(session: Session, table: str) -> None:
    with refused(session):
        session.execute(text(f"TRUNCATE {table} CASCADE"))


@pytest.mark.parametrize(
    ("fields", "constraint"),
    [
        ({"kind": "move", "to_location_id": None}, "ck_ledger_transaction_sides"),
        ({"kind": "receipt"}, "ck_ledger_transaction_sides"),
        ({"kind": "install"}, "ck_ledger_transaction_sides"),
        ({"install_number": 12}, "ck_ledger_transaction_install_number_on_install"),
        (
            {"kind": "install", "to_location_id": None, "install_number": 0},
            "ck_ledger_transaction_install_number",
        ),
        ({"kind": "loan"}, "ck_ledger_transaction_kind"),
    ],
)
def test_transaction_checks(
    session: Session, place: Place, fields: dict[str, Any], constraint: str
) -> None:
    row = {
        "idempotency_key": uuid.uuid4(),
        "time_zone": DEFAULT_ZONE,
        "kind": "move",
        "from_location_id": place.store.id,
        "to_location_id": place.van.id,
    } | fields
    with violates(session, constraint):
        session.add(LedgerTransaction(**row))


def test_a_transaction_goes_between_two_places(session: Session, place: Place) -> None:
    with violates(session, "ck_ledger_transaction_two_places"):
        session.add(
            LedgerTransaction(
                time_zone=DEFAULT_ZONE,
                idempotency_key=uuid.uuid4(),
                kind="move",
                from_location_id=place.store.id,
                to_location_id=place.store.id,
            )
        )


def test_an_items_unit_is_fixed_once_stock_has_moved(
    session: Session, place: Place
) -> None:
    """In whole units or not: the ledger's quantities are in that unit.
    Another length converts, once asked (catalogue/items.save)."""
    items.save(session, place.cable, item_fields(place.cable, unit="ft"), seen=None)
    write(
        session,
        place,
        lines=[
            {"item_id": place.cable.id, "quantity": "1.5", "unit": place.cable.unit}
        ],
    )
    for unit, rule in (
        ("each", "item_unit_fixed"),
        ("m", changes.UNIT_UNCONFIRMED),
    ):
        with breaks(session, rule):
            items.save(
                session, place.cable, item_fields(place.cable, unit=unit), seen=None
            )
    items.save(
        session,
        place.cable,
        item_fields(place.cable, unit="ft", notes="By the reel"),
        seen=None,
    )
    assert (place.cable.unit, place.cable.notes) == ("ft", "By the reel")


def test_a_retired_item_is_taken_never_received(
    client: TestClient, session: Session, place: Place
) -> None:
    """What is left of it may go out; nothing more comes in."""
    received(session, place)
    retire(session, place.item)
    receipt = place.batch(
        kind="receipt", from_location_id=None, to_location_id=place.store.id
    )
    refused = client.post(URL, json=as_sent(receipt))
    assert refused.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    assert [(p["loc"], p["type"]) for p in refused.json()["detail"]] == [
        (["body", "lines", 0, "itemId"], "retired")
    ]
    assert (
        client.post(URL, json=as_sent(place.batch())).status_code == HTTPStatus.CREATED
    )


# Stock at a retired place (docs/decisions/0003)


@pytest.mark.parametrize(
    ("from_id", "to_id", "sides"),
    [
        (1, 2, []),
        (1, 3, ["to"]),
        (3, 1, ["from"]),
        (3, 4, ["from", "to"]),
        (None, 3, ["to"]),
        (3, None, ["from"]),
        (5, None, []),  # A place that does not exist is not retired.
    ],
)
def test_the_sides_at_a_retired_place(
    from_id: int | None, to_id: int | None, sides: list[str]
) -> None:
    places = {1: False, 2: False, 3: True, 4: True}
    assert retired_sides(from_id, to_id, places) == sides


def test_a_batch_at_a_retired_place_is_accepted_and_logged(
    client: TestClient, session: Session, place: Place
) -> None:
    """It may have waited in the outbox while the van was retired."""
    retire(session, place.van)
    with capture_logs() as logs:
        response = client.post(URL, json=as_sent(place.batch()))
    assert response.status_code == HTTPStatus.CREATED
    (line,) = [
        line for line in logs if line["event"] == "transaction at a retired place"
    ]
    assert line == {
        "event": "transaction at a retired place",
        "log_level": "warning",
        "transaction_id": response.json()["transactionId"],
        "from_location_id": place.store.id,
        "to_location_id": place.van.id,
    }


def test_a_batch_between_current_places_logs_no_warning(
    client: TestClient, place: Place
) -> None:
    with capture_logs() as logs:
        assert (
            client.post(URL, json=as_sent(place.batch())).status_code
            == HTTPStatus.CREATED
        )
    assert not [line for line in logs if line["log_level"] == "warning"]


def test_retired_places_holding_stock_more_or_less_than_nothing(
    session: Session, place: Place
) -> None:
    """Not a current place, nor a retired one holding nothing."""

    def holding() -> set[int]:
        return {location.id for location in retired_places_holding_stock(session)}

    write(session, place)  # The store short three, the van three.
    assert {place.store.id, place.van.id}.isdisjoint(holding())
    retire(session, place.store, place.van)
    assert holding() >= {place.store.id, place.van.id}
    write(session, place, from_location_id=place.van.id, to_location_id=place.store.id)
    assert {place.store.id, place.van.id}.isdisjoint(holding())


def test_only_current_places_and_retired_ones_holding_stock_are_countable(
    session: Session, place: Place
) -> None:
    def countable_ids() -> set[int]:
        return set(session.scalars(select(Location.id).where(countable())))

    write(session, place)  # The store short three, the van three.
    assert {place.store.id, place.van.id} <= countable_ids()
    retire(session, place.store, place.van)
    assert {place.store.id, place.van.id} <= countable_ids()
    write(session, place, from_location_id=place.van.id, to_location_id=place.store.id)
    assert {place.store.id, place.van.id}.isdisjoint(countable_ids())


# Time zones per location (dp5)


def test_a_transaction_keeps_the_zone_of_where_it_happened(
    session: Session,
) -> None:
    """Where stock left (a move), where it arrived (a receipt): the place's
    own zone, else its parent's, else the site's; kept when a zone is set
    later."""
    place = stocked(session)
    area = add(
        session, Location(name=f"Shelf {tag()}", kind="area", parent_id=place.store.id)
    )
    place.store.time_zone = "America/Chicago"
    session.flush()
    assert received(session, place).time_zone == "America/Chicago"
    moved = write(session, place)
    assert moved.time_zone == "America/Chicago"
    # The van has no zone of its own, nor a parent: the site's.
    left = write(session, place, from_location_id=place.van.id, to_location_id=area.id)
    assert left.time_zone == DEFAULT_ZONE
    # Into the area, out of the store, or found there by a count: the
    # store's, as its parent's.
    back = write(session, place, from_location_id=area.id, to_location_id=place.van.id)
    assert back.time_zone == "America/Chicago"
    place.store.time_zone = "America/Denver"
    session.flush()
    assert moved.time_zone == "America/Chicago"


def test_a_move_out_of_custody_keeps_the_zone_where_it_arrived(
    session: Session,
) -> None:
    """A volunteer's custody is a person, not a place with a clock."""
    place = stocked(session)
    place.store.time_zone = "America/Chicago"
    custody = add(
        session,
        Location(name=f"Held {tag()}", kind="custody", volunteer_id=place.volunteer.id),
    )
    write(session, place, to_location_id=custody.id)
    back = write(
        session, place, from_location_id=custody.id, to_location_id=place.store.id
    )
    assert back.time_zone == "America/Chicago"


def test_a_zone_is_found_even_if_parents_loop(session: Session) -> None:
    """locations.no_cycle stops a loop; were one made by hand, the site's."""
    place = Place(session)
    a = add(session, Location(name=f"A {tag()}", kind="area", parent_id=place.store.id))
    b = add(session, Location(name=f"B {tag()}", kind="area", parent_id=a.id))
    a.parent_id = b.id
    session.flush()
    assert zone_at(session, a.id) == DEFAULT_ZONE
