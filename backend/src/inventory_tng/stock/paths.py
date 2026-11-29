"""The stock pages' paths, which other features' pages link to."""

from typing import Final

from inventory_tng.catalogue.paths import ITEMS
from inventory_tng.web.paths import ADMIN

STOCK: Final = f"{ADMIN}/stock"
REORDER: Final = f"{STOCK}/reorder"
NEEDS_COUNTING: Final = f"{STOCK}/needs-counting"

# Lines recorded with more than was moved
# (stock/open_packages/over_recorded_routes.py): those waiting, and those
# settled.
OVER_RECORDED: Final = f"{STOCK}/recorded-more"
OVER_RECORDED_SETTLED: Final = f"{OVER_RECORDED}/settled"

LENGTHS: Final = f"{STOCK}/length-checks"
USED_UP: Final = f"{STOCK}/used-up"
CLOSE: Final = f"{ITEMS}/{{item_id}}/open-packages/{{open_id}}/close"

COUNTS: Final = f"{ADMIN}/counts"
ADJUSTMENTS: Final = f"{COUNTS}/adjustments"
