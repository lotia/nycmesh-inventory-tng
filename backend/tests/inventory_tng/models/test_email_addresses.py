"""How an administrator's and a volunteer's email address is kept: plain
ASCII, held by a CHECK constraint, and spelt as email-validator spells it
(docs/decisions/0025, inventory-tng-0nz2)."""

from collections.abc import Callable
from typing import Final

import pytest
from sqlalchemy.orm import Session

from inventory_tng.models.admins import Admin
from inventory_tng.models.email_addresses import EMAIL_MAX
from inventory_tng.models.volunteers import Volunteer

from helpers.rows import add, violates

# Each table with an email, and a row of it with this address.
ROWS: Final[dict[str, Callable[[str], Admin | Volunteer]]] = {
    "admin": lambda email: Admin(username="ada", email=email),
    "volunteer": lambda email: Volunteer(name="Ada", email=email),
}


@pytest.mark.parametrize("table", ROWS)
@pytest.mark.parametrize(
    "email",
    [
        "jürgen@example.com",
        "user@bücher.example",
        "not an address",
        "a@" + "b" * (EMAIL_MAX - 1),
    ],
)
def test_only_an_ascii_address_is_kept(
    session: Session, table: str, email: str
) -> None:
    with violates(session, f"ck_{table}_email"):
        session.add(ROWS[table](email))


@pytest.mark.parametrize("table", ROWS)
def test_an_address_is_kept_with_its_domain_in_lower_case(
    session: Session, table: str
) -> None:
    row = add(session, ROWS[table]("Ada@EXAMPLE.org"))
    assert row.email == "Ada@example.org"


@pytest.mark.parametrize("table", ROWS)
def test_an_internationalized_domain_typed_in_ascii_is_kept_so(
    session: Session, table: str
) -> None:
    row = add(session, ROWS[table]("ada@XN--BCHER-KVA.example"))
    assert row.email == "ada@xn--bcher-kva.example"
