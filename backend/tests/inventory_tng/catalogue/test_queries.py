"""What the catalogue's pages read (catalogue/queries.py)."""

from decimal import Decimal

from sqlalchemy.orm import Session

from inventory_tng.catalogue import queries
from inventory_tng.models.catalogue import Category, ItemPackage

from helpers.items import NOW, new_item, same_size_twins
from helpers.rows import add


def test_packages_are_listed_current_first_then_smallest_ties_by_id(
    session: Session, radios: Category
) -> None:
    item = new_item(session, radios)
    old = add(session, ItemPackage(item_id=item.id, name="Old", size=1, retired_at=NOW))
    first, second = same_size_twins(session, item)
    small = add(session, ItemPackage(item_id=item.id, name="Small", size=Decimal(2)))
    listed = queries.packages_of_item(session, item.id)
    assert listed == [small, first, second, old]
