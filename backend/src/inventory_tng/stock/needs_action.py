"""What waits for an administrator's decision, on the home page as "Needs
your action (N)" (docs/decisions/0020, 2026-11-12): by kind, each kind's
open packages one line per item (waiting.py), linking to its page showing
only that item (only_item.py)."""

from typing import NamedTuple

from sqlalchemy import and_
from sqlalchemy.orm import Session

from inventory_tng.stock.open_packages import (
    length_checks_routes,
    open_packages,
    over_recorded_routes,
    used_up_routes,
)
from inventory_tng.stock.waiting import ItemWaiting, Kind, by_item


class Waiting(NamedTuple):
    """A kind of decision waiting: each item's waiting, and how many in
    all."""

    kind: Kind
    items: list[ItemWaiting]

    @property
    def total(self) -> int:
        """How many wait, every item's together."""
        return sum(line.count for line in self.items)


def needs_action(session: Session) -> list[Waiting]:
    """What waits for an administrator's decision, by kind, those with
    something waiting: shown on the home page until each is made."""
    kinds = [used_up_routes.KIND, *length_checks_routes.KINDS]
    # Every kind's read at once (inventory-tng-hqk), each package marked
    # with the kinds it waits for: it may wait for more than one.
    picks = [and_(*kind.where) for kind in kinds]
    marked = open_packages.marked(session, picks)
    found = []
    for n, kind in enumerate(kinds):
        if items := by_item(each for each, met in marked if met[n]):
            found.append(Waiting(kind, items))
    # Lines, not open packages: its own rows.
    if over := over_recorded_routes.by_item(session):
        found.append(Waiting(over_recorded_routes.KIND, over))
    return found
