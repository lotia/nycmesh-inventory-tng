"""What the tests of sealed and open packages share
(tests/inventory_tng/stock/open_packages/test_forms_*.py)."""

from decimal import Decimal
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from inventory_tng.models.catalogue import Item
from inventory_tng.stock.balance import by_form
from inventory_tng.stock.ledger import Form

CABLE: Final = 1
OTHER: Final = 2
SPOOL: Final = 10
BOX: Final = 11
OPEN: Final = 20
GONE: Final = 21
ELSEWHERE: Final = 22
FRESH: Final = 23
SEALED: Final = Form(package_id=SPOOL)
SEALED_BOX: Final = Form(package_id=BOX)


def open_form(open_id: int) -> Form:
    return Form(open_package_id=open_id)


def quantities_by_form(
    session: Session, item: Item
) -> dict[tuple[int, int | None, int | None], Decimal]:
    rows = session.execute(
        select(
            by_form.c.location_id,
            by_form.c.package_id,
            by_form.c.open_package_id,
            by_form.c.quantity,
        ).where(by_form.c.item_id == item.id, by_form.c.quantity != 0)
    )
    return {(place, package, opened): amount for place, package, opened, amount in rows}
