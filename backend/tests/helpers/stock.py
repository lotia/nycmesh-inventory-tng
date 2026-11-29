"""Stock to move: the rows a batch needs, batches written, and the forms
and signs of the pages that put stock right."""

import uuid
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from decimal import Decimal
from http import HTTPStatus
from typing import Any, Final, Protocol

from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from inventory_tng.catalogue import items
from inventory_tng.catalogue.units import recounts
from inventory_tng.labels import labels
from inventory_tng.models.base import INTEGER_MAX
from inventory_tng.models.catalogue import Category, Item, ItemPackage
from inventory_tng.models.places import Location
from inventory_tng.models.stock import (
    AdjustmentReason,
    LedgerTransaction,
    Movement,
    OpenPackage,
    OverRecorded,
)
from inventory_tng.models.volunteers import Volunteer
from inventory_tng.scan.batch import record
from inventory_tng.scan.batch_schemas import Batch
from inventory_tng.stock.forms import UNITS, shown_field
from inventory_tng.stock.ledger import LOOSE, Entry, Form, insert_transaction
from inventory_tng.stock.moments import expected_forms_at
from inventory_tng.stock.open_packages import open_packages, over_recorded
from inventory_tng.stock.paths import COUNTS
from inventory_tng.web.navigation import retired_holding

from helpers.api_json import as_sent
from helpers.concurrency import Committed
from helpers.markup import Element, hidden_fields, read
from helpers.rows import add, item_fields, tag
from helpers.sign_in import admin_named, new_admin_id

# Where the scan page sends its batches.
URL: Final = "/api/transactions"
# How long Spools' spool is, in its cable's unit.
SPOOL_LENGTH: Final = 305


def item_unit(session: Session, item_id: int) -> str:
    """The unit an item is counted in now, which a batch's line says it
    showed (batch_schemas.Line.unit)."""
    item = session.get(Item, item_id)
    assert item is not None
    return item.unit


def to_feet(session: Session, item: Item) -> None:
    """The item's unit set to ft, and nothing else: its lines read
    converted, as after a confirmed change (catalogue/units/changes.py)."""
    item.unit = "ft"
    session.flush()


def recount(
    session: Session,
    item: Item,
    unit: str = "ft",
    *,
    seen: str | None = None,
    sizes: dict[int, recounts.Sized] | None = None,
    admin_id: int | None = None,
) -> recounts.Recounted:
    """The item recounted into `unit` by a new administrator, unless
    `admin_id`, its packages given `sizes`, from a page that showed `seen`,
    or what it shows now, as its route sends it, giving no other amount
    (catalogue/units/recounts.py)."""
    return recounts.recount(
        session,
        item,
        unit,
        recounts.Amounts(None, None, {}, sizes or {}),
        seen=recounts.planned(session, item).seen if seen is None else seen,
        key=uuid.uuid4(),
        admin_id=new_admin_id(session) if admin_id is None else admin_id,
        at=datetime.now(UTC),
    )


def unit_of(row: ItemPackage | OpenPackage) -> str:
    """The unit of the item a package or an open package is of."""
    session = object_session(row)
    assert session is not None
    return item_unit(session, row.item_id)


class Place:
    """The rows a batch needs, made in one session: its cable in
    `cable_unit`, from the start, as its ledger lines are then recorded in
    it."""

    def __init__(self, session: Session, *, cable_unit: str = "m") -> None:
        mark = tag()
        category = add(session, Category(name=f"Radios {mark}"))
        self.item = add(session, Item(name=f"LiteBeam {mark}", category_id=category.id))
        self.cable = add(
            session,
            Item(name=f"Cable {mark}", category_id=category.id, unit=cable_unit),
        )
        self.store = add(session, Location(name=f"Store {mark}", kind="store"))
        self.van = add(session, Location(name=f"Van {mark}", kind="vehicle"))
        self.volunteer = add(session, Volunteer(name=f"Volunteer {mark}"))

    def batch(self, **fields: object) -> dict[str, Any]:
        """A move from the store to the van, as the scan page sends it."""
        return {
            "key": str(uuid.uuid4()),
            "kind": "move",
            "volunteer_id": self.volunteer.id,
            "from_location_id": self.store.id,
            "to_location_id": self.van.id,
            "lines": [
                {"item_id": self.item.id, "quantity": "3", "unit": self.item.unit}
            ],
        } | fields


def converted_reel(session: Session) -> tuple[Place, ItemPackage, ItemPackage]:
    """A Place whose cable, no stock moved, had its Spool of 305 m, then,
    labelled, was converted to ft, as answering Yes does
    (units/changes.convert), and was given a Reel of 1000 ft, too short to
    use below 10 ft; its label revoked, its unit is fixed by the
    conversion alone (Ali, 2026-11-25, inventory-tng-l26i). The cable,
    its Spool and its Reel."""
    place = Place(session)
    spool = add(session, ItemPackage(item_id=place.cable.id, name="Spool", size=305))
    return place, spool, converted_with_reel(session, place.cable, "ft")


def converted_with_reel(session: Session, cable: Item, unit: str) -> ItemPackage:
    """The `cable`, no stock moved, labelled and converted to `unit`, as
    answering Yes does, then given a Reel of 1000 `unit`, too short to
    use below 10; its label revoked, so the conversion alone fixes its
    unit. The Reel."""
    label = labels.make_for_item(session, cable.id)
    assert label is not None
    fields = item_fields(cable, unit=unit)
    items.save(session, cable, fields, seen=None, recorded_in=cable.unit)
    assert labels.revoke(session, label.id, datetime.now(UTC))
    reel = items.add_package(session, cable, "Reel", Decimal(1000), shown_unit=unit)
    reel.short_below = Decimal(10)
    session.flush()
    return reel


def committed_place(committed: Committed) -> Place:
    """A Place, committed, for tests on two connections."""
    setup = committed.session()
    place = Place(setup)
    setup.commit()
    return place


def stocked(session: Session, quantity: str = "5") -> Place:
    """A Place with `quantity` radios received into its store."""
    place = Place(session)
    received(
        session,
        place,
        [{"item_id": place.item.id, "quantity": quantity, "unit": place.item.unit}],
    )
    return place


def received(
    session: Session, place: Place, lines: list[dict[str, object]] | None = None
) -> LedgerTransaction:
    """A receipt into the place's store: of `lines`, else three radios."""
    fields: dict[str, object] = {
        "kind": "receipt",
        "from_location_id": None,
        "to_location_id": place.store.id,
    }
    if lines is not None:
        fields["lines"] = lines
    return write(session, place, **fields)


def write(session: Session, place: Place, **fields: object) -> LedgerTransaction:
    return record(
        session, Batch.model_validate(as_sent(place.batch(**fields))), device_id=None
    ).transaction


def raise_check(
    session: Session,
    transaction: LedgerTransaction | None,
    more: Decimal = Decimal(1),
) -> OverRecorded:
    """`more` recorded than moved of the transaction's line, raised
    directly; over_recorded.one_bag_waits goes through the API."""
    assert transaction is not None
    movement_id = session.scalars(
        select(Movement.id).where(Movement.transaction_id == transaction.id)
    ).one()
    over_recorded.raise_checks(session, {movement_id: more})
    return session.scalars(
        select(OverRecorded).where(OverRecorded.movement_id == movement_id)
    ).one()


def held_by_form(
    session: Session, place_id: int, item_id: int
) -> dict[tuple[int, Form], Decimal]:
    """What the records hold of the item at the place now, by form."""
    return expected_forms_at(session, [place_id], INTEGER_MAX, [item_id]).get(
        place_id, {}
    )


def counts_written(session: Session) -> list[LedgerTransaction]:
    """The counts and adjustments in the ledger, oldest first."""
    return list(
        session.scalars(
            select(LedgerTransaction)
            .where(LedgerTransaction.kind.in_(("count", "adjustment")))
            .order_by(LedgerTransaction.id)
        )
    )


def ada_id(session: Session) -> int:
    """The id of admin_client's administrator."""
    return admin_named(session, "ada").id


class Retirable(Protocol):
    retired_at: Any


def retire(session: Session, *rows: Retirable) -> None:
    """Rows retired by hand, in a test's own session, whatever their rules."""
    for row in rows:
        row.retired_at = datetime.now(UTC)
    session.flush()


def adjustment_form(
    session: Session,
    location: Location,
    item: Item,
    *,
    reason: str = "Damaged",
    **fields: str,
) -> dict[str, str]:
    """An adjustment as the Counts page sends it: one of the item written
    off at the place, for `reason`, with a key of its own, the item shown
    in its unit; `fields` change any of that."""
    reason_id = session.scalars(
        select(AdjustmentReason.id).where(AdjustmentReason.name == reason)
    ).one()
    return {
        "key": str(uuid.uuid4()),
        "location_id": str(location.id),
        "item_id": str(item.id),
        "amount": "1",
        "direction": "off",
        "reason_id": str(reason_id),
        UNITS: shown_field({item.id: item.unit}),
    } | fields


def badge(page: str | Element) -> tuple[str, str] | None:
    """The badge beside Counts, if any: the number shown, and the words a
    screen reader reads in its place."""
    for link in read(page).all("a"):
        if link.text.startswith("Counts "):
            for shown in link.all("span", class_="badge"):
                return (
                    shown.one("span", aria_hidden="true").text,
                    shown.one("span", class_="sr-only").text,
                )
    return None


def badge_of(places: int) -> tuple[str, str]:
    """The badge saying how many retired places hold stock."""
    return str(places), f": {retired_holding(places)}"


def at_retired_van(session: Session) -> Place:
    """Five radios in the store, and three of them saved into the van after
    it was retired."""
    place = stocked(session)
    retire(session, place.van)
    write(session, place)
    return place


class Spools:
    """A Place whose cable comes in spools of SPOOL_LENGTH m, tracked when
    opened (docs/decisions/0020), and two sealed ones received into its
    store. Or of SPOOL_LENGTH in `cable_unit`, from the start."""

    def __init__(
        self, session: Session, *, tracked: bool = True, cable_unit: str = "m"
    ) -> None:
        self.session = session
        self.place = Place(session, cable_unit=cable_unit)
        self.cable = self.place.cable
        self.cable.track_opened = tracked
        self.spool = add(
            session,
            ItemPackage(item_id=self.cable.id, name="Spool", size=SPOOL_LENGTH),
        )
        self.store, self.van = self.place.store, self.place.van
        self.receive(uuid.uuid4(), spools=2)

    @property
    def sealed(self) -> Form:
        return Form(package_id=self.spool.id)

    def write(
        self, header: Mapping[str, object], *lines: Entry, key: uuid.UUID | None = None
    ) -> LedgerTransaction | None:
        return insert_transaction(self.session, key or uuid.uuid4(), header, lines)

    def receive(self, key: uuid.UUID, spools: int = 1) -> None:
        """Sealed spools received into the store, under `key`."""
        self.write(
            {"kind": "receipt", "to_location_id": self.store.id},
            Entry(self.cable.id, Decimal(SPOOL_LENGTH * spools), LOOSE, self.sealed),
            key=key,
        )

    def opened(self, at: datetime | None = None) -> OpenPackage:
        """One spool opened in the store: an open package of all of it,
        opened `at` if given, else now. The app never changes when one was
        opened, so one opened `at` is made first, and make() finds it."""
        key = uuid.uuid4()
        if at is not None:
            row = OpenPackage(
                key=key,
                opened_at=at,
                item_id=self.cable.id,
                package_id=self.spool.id,
                location_id=self.store.id,
            )
            self.session.add(row)
            self.session.flush()
        made = open_packages.make(self.session, key, self.spool.id, self.store.id)
        self.write(
            {
                "kind": "open",
                "from_location_id": self.store.id,
                "to_location_id": self.store.id,
            },
            Entry(
                self.cable.id,
                Decimal(SPOOL_LENGTH),
                self.sealed,
                Form(open_package_id=made.id),
            ),
        )
        return made

    def move(self, *lines: Entry, kind: str = "move") -> LedgerTransaction | None:
        """From the store to the van."""
        header = {
            "kind": kind,
            "from_location_id": self.store.id,
            "to_location_id": self.van.id,
        }
        return self.write(header, *lines)

    def install(
        self, place: int, metres: int = SPOOL_LENGTH
    ) -> LedgerTransaction | None:
        """Sealed spools of `metres` installed from `place`."""
        return self.write(
            {"kind": "install", "from_location_id": place},
            Entry(self.cable.id, Decimal(metres), self.sealed),
        )

    def unfollow(self, admin_id: int, at: datetime) -> int:
        """The cable's opened spools no longer followed, as its page saves
        it, by `admin_id` `at`: how many open packages that closed."""
        cable = self.cable
        _, closed = open_packages.unfollowing(
            self.session,
            admin_id,
            at,
            lambda: items.save(
                self.session, cable, item_fields(cable, track_opened=False), seen=None
            ),
            item_ids=[cable.id],
        )
        return closed


def netted_retired(session: Session) -> Spools:
    """Spools whose cable is retired, then two spools' length of loose
    cable taken from the store holding only sealed spools: nothing in all,
    but sealed and loose are wrong."""
    spools = Spools(session)
    retire(session, spools.cable)
    spools.write(
        {"kind": "install", "from_location_id": spools.store.id},
        Entry(spools.cable.id, Decimal(2 * SPOOL_LENGTH)),
    )
    return spools


def length(made: OpenPackage, left: str, unit: str = "m") -> dict[str, str]:
    """A batch's report of what is really on an open package, `left` in
    `unit`, the one the page showed."""
    return {"open_package_key": str(made.key), "left": left, "unit": unit}


def report(
    spools: Spools, *lengths: dict[str, str], used_up: Iterable[object] = ()
) -> dict[str, object]:
    """A batch of reports alone at the spools' store: of `lengths`, and of
    the open packages whose keys are `used_up` used up."""
    return spools.place.batch(
        kind="report",
        to_location_id=None,
        lines=[],
        lengths=list(lengths),
        used_up=[str(key) for key in used_up],
    )


def cut(made: OpenPackage, quantity: str, **fields: object) -> dict[str, object]:
    """A batch's line taking `quantity` from an open package, cut loose
    unless `fields` say otherwise."""
    return {
        "item_id": str(made.item_id),
        "quantity": quantity,
        "unit": unit_of(made),
        "open_package_key": str(made.key),
    } | fields


def sealed_line(spools: Spools, quantity: str) -> dict[str, object]:
    """A batch's line of `quantity` of the cable in sealed spools."""
    return {
        "item_id": spools.cable.id,
        "quantity": quantity,
        "unit": spools.cable.unit,
        "package_id": spools.spool.id,
        "package_size": str(SPOOL_LENGTH),
    }


def opening(spools: Spools, *lines: dict[str, object]) -> dict[str, object]:
    """A batch opening `lines` in the spools' store."""
    store = spools.store.id
    return spools.place.batch(
        kind="open", from_location_id=store, to_location_id=store, lines=list(lines)
    )


def opened_line(spools: Spools, **fields: object) -> dict[str, object]:
    """A line opening a sealed spool, under a key of its own."""
    return (
        sealed_line(spools, str(SPOOL_LENGTH))
        | {"open_package_key": str(uuid.uuid4())}
        | fields
    )


def count_form(page: Response) -> dict[str, str]:
    """A count page's hidden fields, as it was shown: its key, the places'
    latest ledger entry then and how many it saw, the units and package
    sizes it showed, the places it showed, the items each asked for again
    and their figures while counted, and the areas gone from it since it
    was first shown, with that moment."""
    shown = {"key", "as_of", "seen", "units", "sizes", "places", "gone", "gone_since"}
    return {
        name: value
        for name, value in hidden_fields(page.text)
        if name in shown or name.endswith("items") or "while_" in name
    }


def count_form_at(client: TestClient, place_id: int) -> dict[str, str]:
    """A place's count form's hidden fields, as shown now."""
    return count_form(client.get(f"{COUNTS}/{place_id}"))


def count_at(
    client: TestClient,
    place_id: int,
    lines: dict[str, str],
    shown: dict[str, str] | None = None,
    *,
    status: int = HTTPStatus.SEE_OTHER,
) -> Response:
    """A count of a place sent with `lines`, from its form as shown now, or
    as `shown`, answered with `status`: saved, unless said otherwise."""
    form = shown if shown is not None else count_form_at(client, place_id)
    response = client.post(f"{COUNTS}/{place_id}", data=form | lines)
    assert response.status_code == status
    return response
