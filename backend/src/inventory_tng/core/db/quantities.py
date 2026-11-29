"""How a quantity is stored: its column type and the amounts it holds. Not
in models/base.py: catalogue/units/conversion.py rounds to its scale, and
importing anything of models/ runs models/__init__.py, which imports
models/catalogue.py, which imports conversion: a cycle."""

from decimal import Decimal
from typing import Final

from sqlalchemy import Numeric

# Quantities are numeric(12,3): this many digits in all, and this many of
# them after the point, so an amount is whole thousandths of its unit
# (frontend shared/quantity.ts AMOUNT_DIGITS and AMOUNT_PLACES).
QUANTITY_PRECISION: Final = 12
QUANTITY_SCALE: Final = 3
QUANTITY: Final = Numeric(QUANTITY_PRECISION, QUANTITY_SCALE)
# The largest amount QUANTITY holds: every digit a 9. The schema does not
# carry it, so the scan page writes it again (frontend scan/batch.ts
# AMOUNT_MAX).
QUANTITY_MAX: Final = Decimal(10**QUANTITY_PRECISION - 1).scaleb(-QUANTITY_SCALE)
# The smallest amount above none QUANTITY holds: one in its last place.
QUANTITY_STEP: Final = Decimal(1).scaleb(-QUANTITY_SCALE)
