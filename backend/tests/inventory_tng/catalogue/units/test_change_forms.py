"""The guided recount's form read in the new unit (change_forms)."""

from decimal import Decimal

import pytest

from inventory_tng.catalogue.units.change_forms import SIZE_OF, recount_amounts
from inventory_tng.models.catalogue import ItemPackage


@pytest.mark.parametrize(
    ("unit", "said"),
    [
        ("m", "Enter how much it contains, in m."),
        ("ft", "Enter how much it contains, in ft."),
        ("each", "Enter how many it contains."),
    ],
)
def test_a_size_left_blank_says_what_to_enter_in_the_new_unit(
    unit: str, said: str
) -> None:
    """A package's Contains left blank on a recount into `unit`: missing,
    in that unit, or, counted each, how many (Ali, 2026-11-29,
    inventory-tng-9uvs). No route recounts sizes into each today, as only
    a converted item's are asked again, and it converts only between
    lengths; the words are right should one."""
    reel = ItemPackage(id=7, name="Reel", size=Decimal(1000), unit="ft")
    amounts, problems = recount_amounts(
        {f"{SIZE_OF}7": ""}, [], [reel], unit, separator="."
    )
    assert amounts is None
    assert problems == {f"{SIZE_OF}7": said}
