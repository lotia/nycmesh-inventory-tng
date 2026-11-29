"""The catalogue's pages' paths, which other features' pages link to."""

from typing import Final
from urllib.parse import urlencode

from inventory_tng.web.paths import ADMIN

ITEMS: Final = f"{ADMIN}/items"
CATEGORIES: Final = f"{ADMIN}/categories"
READINGS: Final = f"{ADMIN}/unit-readings"
SEED: Final = f"{READINGS}/seed"
# An item's guided recount into another unit (catalogue/units/recounts.py),
# and the page after it.
UNIT_RECOUNT: Final = f"{ITEMS}/{{item_id}}/unit-recount"
UNIT_RECOUNTED: Final = f"{ITEMS}/{{item_id}}/unit-recounted"


def unit_recount(item_id: int, unit: str) -> str:
    """The guided recount of the item into `unit`."""
    return f"{UNIT_RECOUNT.format(item_id=item_id)}?{urlencode({'unit': unit})}"
