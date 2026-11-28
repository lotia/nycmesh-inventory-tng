"""What a count form asks for at each place, as the records say as of its
moment, less what came from the areas gone from it
(arrivals.held_aside): each item's forms, as rows to count
(groups.form_row), and which items a full count of a place asks
for."""

from collections.abc import Callable, Collection, Mapping, Sequence
from decimal import Decimal

from sqlalchemy.orm import Session

from inventory_tng.models.catalogue import ItemPackage
from inventory_tng.models.stock import OpenPackage
from inventory_tng.stock import queries
from inventory_tng.stock.counts.arrivals import Aside, less
from inventory_tng.stock.counts.forms import LOOSE_FIELD
from inventory_tng.stock.counts.groups import FormRow, form_order, form_row
from inventory_tng.stock.ledger import LOOSE, Form, by_item
from inventory_tng.stock.moments import expected_at, expected_forms_at
from inventory_tng.stock.open_packages.over_recorded import openings_waiting_at


def forms_by_place(
    session: Session,
    as_of: int,
    item_ids: Mapping[int, Sequence[int]],
    openings: Mapping[int, Mapping[int, Collection[int]]],
    aside: Mapping[int, Aside],
    packages: Mapping[int, ItemPackage],
) -> dict[int, dict[int, list[FormRow]]]:
    """At each place, by id, the items of `item_ids` there whose stock was
    in more than loose units, as of the form, each form a row: sealed
    packages, by how many; open packages; loose. Others are counted by
    their total, as before, but an item of an opening waiting there,
    recorded more than opened (`openings`, by place,
    open_packages/over_recorded.openings_waiting_at): it is counted by form,
    with a row of
    each package it opened sealed, though the records hold none, as a total
    puts neither of its ends right (docs/decisions/0020). Less, by place,
    what is `aside` there, in the forms held (arrivals.held_aside): an
    open package set aside whole is no row. `packages`, by id,
    every package of those items. The same number of queries however many
    places."""
    every = sorted(set().union(*item_ids.values())) if item_ids else []
    found = expected_forms_at(session, item_ids.keys(), as_of, every)
    opened: dict[int, list[OpenPackage]] = {}
    for row in queries.open_at(session, item_ids.keys(), every):
        opened.setdefault(row.location_id, []).append(row)
    forms: dict[int, dict[int, list[FormRow]]] = {}
    for place_id, items in item_ids.items():
        here = aside.get(place_id, {})
        left = less(found.get(place_id, {}), here)
        forms[place_id] = _place_forms(
            set(items),
            left,
            packages,
            {
                row.id: row
                for row in opened.get(place_id, [])
                if row.item_id in items and not _aside_whole(row, here, left)
            },
            openings.get(place_id, {}),
        )
    return forms


def _aside_whole(
    row: OpenPackage,
    aside: Mapping[tuple[int, Form], Decimal],
    left: Mapping[tuple[int, Form], Decimal],
) -> bool:
    """Whether the open package is set aside whole: what arrived, counted
    apart, so none of it is the place's own."""
    line = (row.item_id, Form(open_package_id=row.id))
    return line in aside and line not in left


def _place_forms(
    item_ids: Collection[int],
    found: Mapping[tuple[int, Form], Decimal],
    packages: Mapping[int, ItemPackage],
    opened: Mapping[int, OpenPackage],
    openings: Mapping[int, Collection[int]],
) -> dict[int, list[FormRow]]:
    """forms_by_place at one place, from what it read."""
    held: dict[int, dict[Form, Decimal]] = {}
    for (item_id, form), amount in found.items():
        # Of its items only; and one closed since is not counted: its row
        # is gone from the place.
        if item_id in item_ids and (
            form.open_package_id is None or form.open_package_id in opened
        ):
            held.setdefault(item_id, {})[form] = amount
    for row in opened.values():
        held.setdefault(row.item_id, {}).setdefault(
            Form(open_package_id=row.id), Decimal(0)
        )
    for item_id in item_ids:
        for package_id in openings.get(item_id, ()):
            held.setdefault(item_id, {}).setdefault(
                Form(package_id=package_id), Decimal(0)
            )

    rows: dict[int, list[FormRow]] = {}
    for item_id, forms in held.items():
        if set(forms) <= {LOOSE}:
            continue
        each = rows.setdefault(item_id, [])
        for form in sorted(forms, key=lambda form: form_order(form, packages)):
            each.append(form_row(item_id, form, forms[form], packages, opened))
        if not any(row.field.startswith(LOOSE_FIELD) for row in each):
            each.append(form_row(item_id, LOOSE, Decimal(0), packages, opened))
    return rows


def asks_for(
    session: Session,
    as_of: int,
    aside: Callable[[], Mapping[int, Aside]],
    place_id: int,
    item_id: int,
) -> bool:
    """Whether a full count of the place, as of moment `as_of`, asks for the
    item: the records hold some there, less what `aside()` says is there,
    by place (arrivals.held_aside), read only when asked, or an
    opening of it waits there
    (open_packages/over_recorded.openings_waiting_at), asked for by form
    though they hold none."""
    held = expected_at(session, [place_id], as_of, [item_id]).get(place_id, {})
    return bool(less(held, by_item(aside().get(place_id, {})))) or (
        item_id in openings_waiting_at(session, [place_id], as_of).get(place_id, {})
    )
