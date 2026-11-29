"""The catalogue's rules: the database's own (models/, the initial
migration), each failing write checked by the constraint it names, which
is what describe_error() logs; and the app's, each refused through its domain
function by the rule's name (db/errors.RuleBroken), whose every case
places/test_locations.py and volunteers/test_volunteers.py test without a
database."""

import dataclasses
import unicodedata
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal
from itertools import product
from typing import Final

import pytest
from sqlalchemy import delete, exc, literal_column, select, text, update
from sqlalchemy.orm import Session

from inventory_tng.catalogue import categories, items
from inventory_tng.catalogue.name_keys import LOOK_ALIKES, name_key, name_key_sql
from inventory_tng.catalogue.units.amount_rules import counted_whole
from inventory_tng.core.db.base import Base
from inventory_tng.core.db.errors import refusal
from inventory_tng.core.db.sessions import ACTOR_INFO, set_actor
from inventory_tng.labels import labels
from inventory_tng.models.catalogue import UNITS, Category, Item, ItemPackage
from inventory_tng.models.core import CatalogueHistory
from inventory_tng.models.labels import (
    LABEL_ALPHABET,
    LABEL_LENGTH,
    Label,
    mint_code,
    mint_label_code,
)
from inventory_tng.models.names import canonical
from inventory_tng.models.places import Location
from inventory_tng.models.search_text import fold, fuzzy
from inventory_tng.models.stock import AdjustmentReason
from inventory_tng.models.volunteers import Volunteer
from inventory_tng.places import locations
from inventory_tng.volunteers import volunteers

from helpers.rows import add, breaks, item_fields, violates

NOW: Final = datetime(2026, 11, 1, tzinfo=UTC)
# UTF-16's surrogates, which PostgreSQL cannot hold.
SURROGATES: Final = range(0xD800, 0xE000)


def change(session: Session, row: Base, **values: object) -> None:
    """An UPDATE straight to the database, as its constraints see it."""
    model = type(row)
    session.execute(update(model).where(model.id == row.id).values(**values))  # ty: ignore[unresolved-attribute]


def merge(session: Session, duplicate: Volunteer, into: Volunteer) -> None:
    change(session, duplicate, merged_into_id=into.id, retired_at=NOW)


@pytest.fixture
def category(session: Session) -> Category:
    return add(session, Category(name="Radios"))


@pytest.fixture
def new_item(session: Session, category: Category) -> Callable[..., Item]:
    def make(name: str = "LiteBeam 5AC", **fields: object) -> Item:
        return add(session, Item(name=name, category_id=category.id, **fields))

    return make


@pytest.fixture
def store(session: Session) -> Location:
    return add(session, Location(name="Main store", kind="store"))


def test_names_are_unique_ignoring_case_retired_ones_too(
    session: Session, category: Category, store: Location
) -> None:
    """So a retired one can always be brought back (docs/decisions/0019)."""
    with violates(session, "uq_category_name"):
        session.add(Category(name="RADIOS"))
    category.retired_at = NOW
    session.flush()
    with violates(session, "uq_category_name"):
        session.add(Category(name="radios"))
    store.retired_at = NOW
    session.flush()
    with violates(session, "uq_location_name"):
        session.add(Location(name=store.name.upper(), kind=store.kind))


def test_item_names_are_unique_ignoring_case_spaces_and_punctuation(
    new_item: Callable[..., Item], session: Session
) -> None:
    """ToughCable and Tough cable are one name, retired ones too
    (docs/decisions/0021)."""
    tough = new_item("ToughCable")
    assert tough.name_key == "toughcable"
    assert name_key("Tough-Cable, Pro!") == "toughcablepro"
    for clash in (
        "Tough cable",
        "TOUGH-CABLE",
        "tough_cable.",
        " Tough  Cable ",
        # Look-alikes, read as ASCII's.
        "Tough\u00a0cable",
        "Tough\u2013cable",
        "\u201cTough\u201d cable",
    ):
        with violates(session, "uq_item_name"):
            new_item(clash)
    tough.retired_at = NOW
    session.flush()
    with violates(session, "uq_item_name"):
        new_item("tough cable")
    # Letters and digits still tell names apart, beyond ASCII too.
    new_item("Tough cable Pro")
    new_item("Câble")
    new_item("Cble")
    new_item("LiteBeam 5AC Gen1")
    new_item("LiteBeam 5AC Gen2")
    # Only ASCII's letters are lowered, and only its spaces and punctuation
    # ignored, and their look-alikes, whatever the database's locale
    # (catalogue/name_keys.py).
    new_item("CÂBLE")
    new_item("Tough\u00b1cable")


def test_names_are_stored_in_canonical_spelling(
    new_item: Callable[..., Item], session: Session, category: Category
) -> None:
    """NFC, with µ as μ and ℃ and ℉ as °C and °F; case, m² and ﬁ as typed,
    which NFKC would change (docs/decisions/0021, 2026-11-14). As each is
    set, on every model whose name an administrator types."""
    assert canonical("10\u00b5F 50\u2126 4\u212a 85\u2103 72\u2109") == (
        "10\u03bcF 50\u03a9 4K 85°C 72°F"
    )
    assert canonical("Cafe\u0301 \ufb01ber 1 m\u00b2 MHz") == (
        "Caf\u00e9 \ufb01ber 1 m\u00b2 MHz"
    )
    # What searches compare is the same of either spelling.
    for typed in ("10\u00b5F", "85\u2103", "50\u2126", "Cafe\u0301"):
        assert fold(canonical(typed)) == fold(typed)
    item = new_item("Cap 10\u00b5F")
    package = add(session, ItemPackage(item_id=item.id, name="Reel 85\u2103", size=1))
    rows = (
        item,
        package,
        add(session, Location(name="Cold room 4\u2103", kind="store")),
        add(session, Volunteer(name="Rene\u0301e")),
        add(session, AdjustmentReason(name="Lost at 72\u2109")),
    )
    category.name = "Capacitors \u00b5F"
    item.name = "Cap 22\u00b5F"
    session.flush()
    for row in (*rows, category):
        session.refresh(row)
    assert [row.name for row in (*rows, category)] == [
        "Cap 22\u03bcF",
        "Reel 85°C",
        "Cold room 4°C",
        "Ren\u00e9e",
        "Lost at 72°F",
        "Capacitors \u03bcF",
    ]
    # So a name typed in another spelling clashes with it.
    with violates(session, "uq_item_name"):
        new_item("cap 22 \u03bcf")
    # No name is refused by NOT NULL, as ever, not by the respelling.
    for nameless in (Category(name=None), Item(name=None, category_id=category.id)):
        with pytest.raises(exc.IntegrityError), session.begin_nested():
            add(session, nameless)


def test_a_decimal_point_between_digits_tells_names_apart(
    new_item: Callable[..., Item], session: Session
) -> None:
    """'305 m' and '30.5 m' are two names; a point anywhere else, and a
    comma anywhere, is punctuation, as US number conventions have it
    (docs/decisions/0021, 2026-11-12), for an item's packages too."""
    spool = new_item("Spool 305 m")
    new_item("Spool 30.5 m")
    new_item("Spool 3.05 m")
    # '30,5' is a false clash, where a comma is the decimal mark.
    for clash in ("Spool 30,5 m", "Spool 30. 5 m", "Spool. 305 m.", "spool 30.5 m!"):
        with violates(session, "uq_item_name"):
            new_item(clash)
    new_item("Box 1000 ft")
    with violates(session, "uq_item_name"):
        new_item("Box 1,000 ft")
    add(session, ItemPackage(item_id=spool.id, name="Reel 30.5 m", size=30))
    add(session, ItemPackage(item_id=spool.id, name="Reel 305 m", size=305))
    with violates(session, "uq_item_package_name"):
        add(session, ItemPackage(item_id=spool.id, name="reel 30.5 m.", size=1))


# Each compared as items' names are, and what tells them apart.
TRICKY_NAMES: Final = {
    "30.5": "30.5",
    "30,5": "305",
    "1,000": "1000",
    "1,000.5": "1000.5",
    "3.0.5": "3.0.5",
    "v1.2": "v1.2",
    "1. 5": "15",
    "1 .5": "15",
    "1.,5": "15",
    "1,.5": "15",
    "1..5": "15",
    ".5": "5",
    "5.": "5",
    "a.b": "ab",
    "Spool 305 m": "spool305m",
    "Spool 30.5 m": "spool30.5m",
    "Tough-Cable, Pro!": "toughcablepro",
    "Câble": "câble",
    "CÂBLE": "cÂble",
    "Tab\tand\vfeed\x0c": "tabandfeed",
    # Look-alikes read as ASCII's: spaces, quotes, dashes.
    "\u00a0\u2013\u2019": "",
    "Tough\u00a0cable": "toughcable",
    "Tough\u3000cable\u202f": "toughcable",
    "Ubiquiti\u2019s": "ubiquitis",
    "\u201cPro\u201d": "pro",
    "6\u2033 \u2014 12\u2032": "612",
    "a\u2212b\u2011c\u00adD": "abcd",
    "1\u2013.5": "15",
    "\u00b1\u2026": "\u00b1\u2026",
    "...": "",
}


def _sample() -> list[str]:
    """Names to compare the app's key and the database's by: the tricky
    ones; every character PostgreSQL can hold, in runs of 256; and every
    name of up to five of digits, points, a comma, a space and letters, for
    what a point between digits keeps."""
    every = [
        "".join(chr(c) for c in range(start, start + 256) if c not in SURROGATES)
        for start in range(0, 0x110000, 256)
    ]
    every[0] = every[0][1:]  # PostgreSQL's text holds no NUL.
    near = ["".join(name) for n in range(1, 6) for name in product("1.,␣aA", repeat=n)]
    return [*TRICKY_NAMES, *filter(None, every), *(n.replace("␣", " ") for n in near)]


def test_names_are_keyed_alike_by_the_app_and_the_database(session: Session) -> None:
    """name_keys.name_key, which the app writes, and name_keys.name_key_sql,
    which the CHECK constraints hold it to, agree on every character, as
    each migrated CHECK does (the initial migration writes it out); Python
    has no [[:punct:]], so the pattern names code points.
    name_keys.LOOK_ALIKES, listed by hand so PostgreSQL reads the same list,
    holds every space Unicode has (Zs), so none tells two names apart."""
    assert {name: name_key(name) for name in TRICKY_NAMES} == TRICKY_NAMES
    assert {chr(c) for c in range(0x110000) if unicodedata.category(chr(c)) == "Zs"} - {
        " "
    } <= LOOK_ALIKES.keys()
    sample = _sample()
    keys = [name_key(name) for name in sample]
    key = name_key_sql(literal_column("name")).compile(
        session.get_bind(), compile_kwargs={"literal_binds": True}
    )
    checks = [
        session.scalar(
            text(
                "SELECT pg_get_expr(conbin, conrelid) FROM pg_constraint"
                " WHERE conname = :name"
            ),
            {"name": f"ck_{table}_name_key"},
        )
        for table in ("item", "item_package", "item_alias")
    ]
    rows = session.execute(
        text(
            f"SELECT {key}, {', '.join(f'({check})' for check in checks)}"
            " FROM unnest(CAST(:names AS text[]), CAST(:keys AS text[]))"
            " AS t(name, name_key)"
        ),
        {"names": sample, "keys": keys},
    ).all()
    assert {name: row[0] for name, row in zip(sample, rows, strict=True)} == dict(
        zip(sample, keys, strict=True)
    )
    # Each migrated CHECK accepts every key the app writes.
    assert [
        name for name, row in zip(sample, rows, strict=True) if not all(row[1:])
    ] == []


def test_a_name_key_written_wrong_is_refused(
    new_item: Callable[..., Item], session: Session
) -> None:
    """The app writes each name's key as the name is set; a CHECK refuses a
    key the name does not make, or a name written without its key, by SQL
    or a bug, so the unique indexes on the keys always compare names."""
    spool = new_item("Spool 30.5 m")
    package = add(session, ItemPackage(item_id=spool.id, name="Reel 30.5 m", size=30))
    assert (spool.name_key, package.name_key) == ("spool30.5m", "reel30.5m")
    spool.name = "Spool, 305 M"
    session.flush()
    assert spool.name_key == "spool305m"
    for row, constraint in (
        (spool, "ck_item_name_key"),
        (package, "ck_item_package_name_key"),
    ):
        with violates(session, constraint):
            change(session, row, name_key="other")
        with violates(session, constraint):
            change(session, row, name="Other")


def test_a_custody_name_is_unique_only_among_current_ones(session: Session) -> None:
    """Retired, and made again, each time its volunteer stops and starts
    holding stock."""
    sam = add(session, Volunteer(name="Sam"))
    held = add(session, Location(name="Sam", kind="custody", volunteer_id=sam.id))
    held.retired_at = NOW
    session.flush()
    add(session, Location(name="Sam", kind="custody", volunteer_id=sam.id))
    other = add(session, Volunteer(name="Sam B"))
    with violates(session, "uq_location_custody_name"):
        session.add(Location(name="sam", kind="custody", volunteer_id=other.id))


def test_location_names_are_unique_among_siblings(
    session: Session, store: Location
) -> None:
    other = add(session, Location(name="Hub store", kind="store"))
    add(session, Location(name="Shelf A", kind="area", parent_id=store.id))
    add(session, Location(name="Shelf A", kind="area", parent_id=other.id))
    with violates(session, "uq_location_name"):
        session.add(Location(name="shelf a", kind="area", parent_id=store.id))


def test_identifiers_are_unique(
    new_item: Callable[..., Item], session: Session
) -> None:
    new_item(manufacturer="Ubiquiti", part_number="LBE-5AC-Gen2", old_code="NYCM-1")
    with violates(session, "uq_item_manufacturer_part_number"):
        new_item("Other", manufacturer="ubiquiti", part_number="lbe-5ac-gen2")
    with violates(session, "uq_item_old_code"):
        new_item("Another", old_code="NYCM-1")
    # Either half alone is not unique.
    new_item("Third", manufacturer="Ubiquiti")
    new_item("Fourth", part_number="LBE-5AC-Gen2")


@pytest.mark.parametrize(
    ("fields", "constraint"),
    [
        ({"unit": "kg"}, "ck_item_unit"),
        ({"minimum": Decimal(-1)}, "ck_item_minimum"),
        ({"on_order": Decimal(-1)}, "ck_item_on_order"),
    ],
)
def test_item_checks(
    new_item: Callable[..., Item],
    session: Session,
    fields: dict[str, object],
    constraint: str,
) -> None:
    with violates(session, constraint):
        new_item(**fields)


@pytest.mark.parametrize("unit", UNITS)
def test_reorder_at_is_whole_for_every_unit_counted_whole(
    new_item: Callable[..., Item], session: Session, unit: str
) -> None:
    """The check covers units/amount_rules.COUNTED_WHOLE as the migrations
    wrote it, so a unit added there is held too (inventory-tng-gfes)."""
    if counted_whole(unit):
        with violates(session, "ck_item_minimum_whole"):
            new_item(unit=unit, minimum=Decimal("2.5"))
        new_item("Whole", unit=unit, minimum=Decimal(2))
    else:
        new_item(unit=unit, minimum=Decimal("2.5"))


def test_unit_defaults_to_each(new_item: Callable[..., Item], session: Session) -> None:
    item = new_item()
    session.refresh(item)
    assert item.unit == "each"


def test_nothing_is_deleted_out_from_under_a_reference(
    new_item: Callable[..., Item], session: Session, category: Category
) -> None:
    new_item()
    with violates(session, "fk_item_category_id_category"):
        session.execute(delete(Category).where(Category.id == category.id))


def test_codes_of_any_length_come_from_the_alphabet() -> None:
    length = 40
    code = mint_code(length)
    assert len(code) == length
    assert set(code) <= set(LABEL_ALPHABET)


def test_minted_codes_pass_the_check(session: Session, store: Location) -> None:
    code = mint_label_code()
    assert len(code) == LABEL_LENGTH
    assert set(code) <= set(LABEL_ALPHABET)
    label = add(session, Label(location_id=store.id))
    assert len(label.code) == LABEL_LENGTH
    with violates(session, "ck_label_code"):
        session.add(Label(code="O0I1L" * 2, location_id=store.id))


def test_a_label_names_an_item_or_a_location(
    session: Session, new_item: Callable[..., Item], store: Location
) -> None:
    item = new_item()
    with violates(session, "ck_label_item_or_location"):
        session.add(Label())
    with violates(session, "ck_label_item_or_location"):
        session.add(Label(item_id=item.id, location_id=store.id))


def test_one_current_label_for_each_thing(
    session: Session, new_item: Callable[..., Item], store: Location
) -> None:
    item = new_item()
    add(session, Label(item_id=item.id))
    add(session, Label(location_id=store.id))
    with violates(session, "uq_label_current"):
        session.add(Label(item_id=item.id))
    with violates(session, "uq_label_current"):
        session.add(Label(location_id=store.id))
    add(session, Label(item_id=item.id, revoked_at=datetime.now(UTC)))


def test_a_labels_package_belongs_to_its_item(
    session: Session, new_item: Callable[..., Item], store: Location
) -> None:
    cable, radio = new_item("Cable"), new_item("Radio")
    reel = add(session, ItemPackage(item_id=cable.id, name="reel", size=Decimal(305)))
    with violates(session, "ck_label_package_needs_item"):
        session.add(Label(location_id=store.id, package_id=reel.id))
    # Another item's package names nothing of this one's.
    assert labels.make_for_item(session, radio.id, reel.id) is None
    assert labels.make_for_item(session, cable.id, reel.id) is not None


def test_package_sizes_are_positive(
    session: Session, new_item: Callable[..., Item]
) -> None:
    item = new_item()
    with violates(session, "ck_item_package_size"):
        session.add(ItemPackage(item_id=item.id, name="empty", size=Decimal(0)))


@pytest.mark.parametrize(
    ("fields", "constraint"),
    [
        ({"kind": "area"}, "ck_location_area_has_parent"),
        ({"kind": "custody"}, "ck_location_custody_has_volunteer"),
        ({"kind": "shed"}, "ck_location_kind"),
    ],
)
def test_location_checks(
    session: Session, fields: dict[str, object], constraint: str
) -> None:
    with violates(session, constraint):
        session.add(Location(name="Somewhere", **fields))


def test_an_areas_parent_is_a_store_or_an_area(
    session: Session, store: Location
) -> None:
    van = locations.add(session, "Van", "vehicle")
    with breaks(session, "location_area_parent"):
        locations.add(session, "Glovebox", "area", van.id)
    shelf = locations.add(session, "Shelf", "area", store.id)
    bin_ = locations.add(session, "Bin", "area", store.id)
    with breaks(session, "location_area_parent"):
        locations.save(session, bin_, "Bin", van.id, seen=None)
    locations.save(session, bin_, "Bin", shelf.id, seen=None)
    # Renamed where it is, nothing is checked.
    locations.save(session, van, "Big van", seen=None)


def test_the_location_tree_has_no_cycles(session: Session, store: Location) -> None:
    shelf = locations.add(session, "Shelf", "area", store.id)
    bin_ = locations.add(session, "Bin", "area", shelf.id)
    with breaks(session, "location_no_cycle"):
        locations.save(session, shelf, "Shelf", bin_.id, seen=None)
    with breaks(session, "location_no_cycle"):
        locations.save(session, shelf, "Shelf", shelf.id, seen=None)


def test_custody_belongs_to_one_current_volunteer(session: Session) -> None:
    alice = add(session, Volunteer(name="Volunteer A"))
    add(session, Location(name="With A", kind="custody", volunteer_id=alice.id))
    with violates(session, "uq_location_custody_volunteer_id"):
        session.add(Location(name="Also with A", kind="custody", volunteer_id=alice.id))
    gone = add(session, Volunteer(name="Volunteer B", retired_at=NOW))
    with breaks(session, "location_custody_volunteer"):
        locations.add_custody(session, gone.id, "With B")


def test_a_volunteer_holding_stock_stays_current(session: Session) -> None:
    holder = volunteers.add(session, "Volunteer A", None)
    other = volunteers.add(session, "Volunteer B", None)
    custody = volunteers.hold_stock(session, holder)
    with breaks(session, "location_custody_volunteer"):
        volunteers.retire(session, holder, NOW)
    with breaks(session, "location_custody_volunteer"):
        volunteers.merge(session, holder, other.id, NOW)
    locations.retire(session, custody, NOW)
    volunteers.merge(session, holder, other.id, NOW)
    # Nor does custody come back for a volunteer who is gone.
    with breaks(session, "location_custody_volunteer"):
        locations.restore(session, custody)


def test_a_volunteers_custody_is_renamed_with_them(session: Session) -> None:
    holder = volunteers.add(session, "Volunteer A", None)
    other = volunteers.add(session, "Volunteer B", None)
    custody = volunteers.hold_stock(session, holder)
    volunteers.save(session, holder, "Volunteer Ada", "ada@example.org", seen=None)
    volunteers.save(session, other, "Volunteer Ben", None, seen=None)
    assert (custody.name, holder.email) == ("Volunteer Ada", "ada@example.org")


def test_current_areas_have_current_parents(session: Session, store: Location) -> None:
    shelf = locations.add(session, "Shelf", "area", store.id)
    with breaks(session, "location_parent_current"):
        locations.retire(session, store, NOW)
    locations.retire(session, shelf, NOW)
    locations.retire(session, store, NOW)
    with breaks(session, "location_parent_current"):
        locations.add(session, "New shelf", "area", store.id)
    with breaks(session, "location_parent_current"):
        locations.restore(session, shelf)


def test_root_locations_of_different_kinds_may_share_a_name(session: Session) -> None:
    alex = add(session, Volunteer(name="Alex"))
    add(session, Location(name="Alex", kind="vehicle"))
    add(session, Location(name="Alex", kind="custody", volunteer_id=alex.id))
    with violates(session, "uq_location_name"):
        session.add(Location(name="ALEX", kind="vehicle"))


@pytest.mark.parametrize("actor", ["Jane Doe", "admin:", "admin:3; DROP", "root:1"])
def test_actors_are_ids(session: Session, actor: str) -> None:
    with pytest.raises(ValueError, match="actor"):
        set_actor(session, actor)


def test_merges_point_at_a_current_volunteer(session: Session) -> None:
    a, b, c = (volunteers.add(session, f"Volunteer {n}", None) for n in "ABC")
    with violates(session, "ck_volunteer_not_merged_into_self"):
        merge(session, a, a)
    with violates(session, "ck_volunteer_merged_is_retired"):
        change(session, a, merged_into_id=b.id)
    volunteers.merge(session, a, b.id, NOW)
    # Not into one that is merged itself...
    with breaks(session, "volunteer_merge_target"):
        volunteers.merge(session, c, a.id, NOW)
    # ...and the target stays current while others point at it.
    with breaks(session, "volunteer_merge_target"):
        volunteers.retire(session, b, NOW)
    # Point the others onward first, and then it can go.
    volunteers.restore(session, a)
    volunteers.merge(session, a, c.id, NOW)
    volunteers.merge(session, b, c.id, NOW)


def test_saving_an_item_blanks_no_field_left_out() -> None:
    """items.save sets every field, so none may have a default: one left
    out is an error, not a blank (inventory-tng-8i4.122)."""
    defaults = [
        field.name
        for field in dataclasses.fields(items.Fields)
        if field.default is not dataclasses.MISSING
        or field.default_factory is not dataclasses.MISSING
    ]
    assert defaults == []
    with pytest.raises(TypeError):
        items.Fields(name="LiteBeam", category_id=1)  # ty: ignore[missing-argument]


def test_current_items_sit_in_current_categories(session: Session) -> None:
    """inventory-tng-8i4.58."""
    radios = categories.add(session, "Radios rule")
    old = categories.add(session, "Old rule")
    categories.retire(session, old, NOW)
    item = items.add(
        session, items.Fields.new(name="LiteBeam rule", category_id=radios.id)
    )
    with breaks(session, "item_category_current"):
        items.add(session, items.Fields.new(name="Into the old", category_id=old.id))
    with breaks(session, "item_category_current"):
        items.save(session, item, item_fields(item, category_id=old.id), seen=None)
    # A category with a current item stays current...
    with breaks(session, "category_has_items"):
        categories.retire(session, radios, NOW)
    # ...until the item goes, and a retired item cannot come back into it.
    items.retire(session, item, NOW)
    categories.retire(session, radios, NOW)
    with breaks(session, "item_category_current"):
        items.restore(session, item)
    # A retired item may sit in a retired category, but is read only there
    # until brought back (docs/decisions/0019).
    with breaks(session, "retired_read_only"):
        items.save(session, item, item_fields(item, notes="kept for parts"), seen=None)


# What the migrations made that runs inside PostgreSQL, by kind: triggers
# (PostgreSQL's own, for foreign keys, aside), functions (an extension's,
# such as pg_trgm's, aside), views, rules (pg_rules leaves out a view's own
# _RETURN rule), and row-level security, its policies or a table with it on.
PUBLIC: Final = "relnamespace = 'public'::regnamespace"
LOGIC: Final = {
    "trigger": "SELECT tgrelid::regclass || ' ' || tgname FROM pg_trigger"
    f" WHERE NOT tgisinternal AND tgrelid IN (SELECT oid FROM pg_class WHERE {PUBLIC})",
    "function": "SELECT proname FROM pg_proc p"
    " WHERE pronamespace = 'public'::regnamespace AND NOT EXISTS"
    " (SELECT FROM pg_depend WHERE classid = 'pg_proc'::regclass"
    " AND objid = p.oid AND deptype = 'e')",
    "view": f"SELECT relname FROM pg_class WHERE {PUBLIC} AND relkind IN ('v', 'm')",
    "rule": "SELECT tablename || ' ' || rulename FROM pg_rules"
    " WHERE schemaname = 'public'",
    "policy": "SELECT polrelid::regclass || ' ' || polname FROM pg_policy"
    f" WHERE polrelid IN (SELECT oid FROM pg_class WHERE {PUBLIC})",
    "row security": f"SELECT relname FROM pg_class WHERE {PUBLIC}"
    " AND (relrowsecurity OR relforcerowsecurity)",
}


def test_no_logic_is_in_the_database(session: Session) -> None:
    """Every rule is the app's (domain modules, ledger.insert_transaction,
    SiteSettings), history is history.py's, stock is a select, and what may
    never change or go is kept by the app login's privileges."""
    found = {kind: session.scalars(text(sql)).all() for kind, sql in LOGIC.items()}
    assert found == {kind: [] for kind in LOGIC}


def test_a_rule_a_change_does_not_expect_is_raised(session: Session) -> None:
    """db/errors.refusal: a check the page should have caught first, refused by
    the database, is a bug, raised rather than shown as a vague problem."""
    radios = add(session, Category(name="Radios refused"))
    bad = Item(name="Below nothing", category_id=radios.id, minimum=-1)
    with pytest.raises(ValueError, match="ck_item_minimum"):
        refusal(session, lambda: session.add(bad), "unique")


def test_volunteer_emails_are_unique_ignoring_case(session: Session) -> None:
    add(session, Volunteer(name="Volunteer A", email="a@example.org"))
    with violates(session, "uq_volunteer_email"):
        session.add(Volunteer(name="Volunteer B", email="A@example.org"))


def test_every_change_is_recorded_with_its_actor(
    session: Session, new_item: Callable[..., Item]
) -> None:
    set_actor(session, "admin:3")
    item = new_item()
    item.notes = "on the top shelf"
    session.flush()
    rows = session.scalars(
        select(CatalogueHistory)
        .where(CatalogueHistory.table_name == "item")
        .where(CatalogueHistory.row_id == item.id)
        .order_by(CatalogueHistory.id)
    ).all()
    assert [(row.action, row.actor) for row in rows] == [
        ("insert", "admin:3"),
        ("update", "admin:3"),
    ]
    inserted, updated = rows
    assert inserted.old_row is None
    assert updated.old_row is not None
    assert updated.new_row is not None
    assert (updated.old_row["notes"], updated.new_row["notes"]) == (
        None,
        "on the top shelf",
    )


def test_search_is_fuzzy_and_indexed(
    session: Session, new_item: Callable[..., Item]
) -> None:
    new_item("LiteBeam 5AC", manufacturer="Ubiquiti", part_number="LBE-5AC-Gen2")
    new_item("Patch cable")
    found = session.scalars(
        select(Item.name).where(fuzzy(Item.search_text, "litebeem ubiquity"))
    ).all()
    assert found == ["LiteBeam 5AC"]
    # The query's expression is the index's, so the planner can use it. Alembic
    # cannot compare this index, so this is what checks it.
    session.execute(text("SET LOCAL enable_seqscan = off"))
    query = select(Item.id).where(fuzzy(Item.search_text, "litebeam"))
    compiled = query.compile(dialect=session.get_bind().dialect)
    explained = session.connection().exec_driver_sql(
        "EXPLAIN " + compiled.string, compiled.params
    )
    plan = "\n".join(line for (line,) in explained)
    assert "ix_item_search" in plan


def test_an_update_that_changes_nothing_is_not_recorded(
    session: Session, category: Category
) -> None:
    # Set without its value loaded, the ORM cannot tell it is the same, so
    # it writes the UPDATE: history is what sees that nothing changed.
    name = category.name
    session.expire(category, ["name"])
    category.name = name
    session.flush()
    actions = session.scalars(
        select(CatalogueHistory.action).where(
            CatalogueHistory.table_name == "category",
            CatalogueHistory.row_id == category.id,
        )
    ).all()
    assert actions == ["insert"]


def test_history_refuses_a_name_as_actor(session: Session) -> None:
    """Even set without set_actor(), as a shell or script might."""
    session.info[ACTOR_INFO] = "Jane Doe"
    with violates(session, "ck_catalogue_history_actor"):
        session.add(Category(name="Tools"))
