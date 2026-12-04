"""The item name field the items list's add form and an item's page
share (name_field)."""

from collections.abc import Mapping, Sequence

from sqlalchemy.orm import Session

from inventory_tng.catalogue import forms, items
from inventory_tng.catalogue.paths import ITEMS
from inventory_tng.catalogue.units import units
from inventory_tng.catalogue.units.reading_rules import NOT_A_UNIT
from inventory_tng.models.catalogue import reading_rules_held
from inventory_tng.models.names import canonical


def name_field(session: Session, similar: Sequence[items.Close]) -> dict[str, object]:
    """What catalogue/_item_name.html and catalogue/_units_read.html need
    besides the form's values: units_read, what may be units in a name as
    typed, as the reading rules read them, and shown_as, how a name typed
    is shown where that is not as saved (units.shown_name, Ali,
    2026-11-15), read as the form sent answers it, as saving it would
    (inventory-tng-nbo)."""
    rules = reading_rules_held(session)

    def units_read(typed: str) -> list[units.Found]:
        # One per unit as typed, as one answer reads them all.
        once: dict[str, units.Found] = {}
        for each in units.found_in(canonical(typed.strip()), rules):
            once.setdefault(each.key, each)
        return list(once.values())

    def shown_as(typed: str, sent: Mapping[str, str]) -> str | None:
        read = forms.read(typed, rules, sent)
        shown = units.shown_name(read.name, read.rules)
        return shown if shown != read.name else None

    return {
        "similar": similar,
        "items_path": ITEMS,
        "different": forms.DIFFERENT,
        "units_read": units_read,
        "shown_as": shown_as,
        "reading_field": forms.READING,
        "not_a_unit": NOT_A_UNIT,
    }
