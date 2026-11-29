"""What waits for an administrator's decision (docs/decisions/0020): a kind
of decision with its page, and its open packages one line per item, as the
kind's page and "Needs your action" (needs_action.py) list them."""

from collections import Counter, defaultdict
from collections.abc import Iterable
from decimal import Decimal
from typing import NamedTuple

from babel.support import LazyProxy
from sqlalchemy import ColumnElement

from inventory_tng.stock.open_packages import open_packages
from inventory_tng.web.formatting import times


class ItemWaiting(NamedTuple):
    """One item's open packages waiting for one kind of decision, as
    "Needs your action" lists them (docs/decisions/0020)."""

    item_id: int
    item: str
    # How many of each package, by its name (formatting.times).
    packages: str
    count: int
    # How far below zero those showing less than nothing are, together, in
    # the item's unit, so none is confirmed unseen; 0 if none is.
    below: Decimal
    unit: str


def by_item(shown: Iterable[open_packages.Shown]) -> list[ItemWaiting]:
    """Open packages, one line per item, by its name."""
    grouped: defaultdict[int, list[open_packages.Shown]] = defaultdict(list)
    for each in shown:
        grouped[each.row.item_id].append(each)
    lines = []
    for item_id, found in grouped.items():
        # Each package as named, never a word made from its name
        # (inventory-tng-b1z), each as formatting.times says it.
        names = Counter(each.package for each in found)
        lines.append(
            ItemWaiting(
                item_id,
                found[0].item,
                ", ".join(times(n, name) for name, n in sorted(names.items())),
                len(found),
                -sum((each.left for each in found if each.left < 0), Decimal(0)),
                found[0].unit,
            )
        )
    return sorted(lines, key=lambda line: (line.item.lower(), line.item_id))


class Kind(NamedTuple):
    """A kind of decision, its page, and which open packages wait for it."""

    title: LazyProxy
    path: str
    where: tuple[ColumnElement[bool], ...]
