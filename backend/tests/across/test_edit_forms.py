"""Edit forms: a save sent from a form shown before another save of the
same row is refused, and shows the row as it is now, rather than putting
back what the form showed (inventory-tng-8i4.123, models.base.Versioned)."""

from decimal import Decimal
from http import HTTPStatus
from typing import Final

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from inventory_tng.models.catalogue import Category, Item
from inventory_tng.models.names import NAME_MAX
from inventory_tng.web.forms import CHANGED, RULES

from helpers.edit_forms import FORMS, category_form
from helpers.markup import text
from helpers.rows import add, shown


@pytest.mark.parametrize("name", FORMS)
def test_a_save_after_another_since_the_form_was_shown_is_refused(
    admin_client: TestClient, session: Session, name: str
) -> None:
    make, column, meanwhile = FORMS[name]
    path, sends, row, field = make(session)
    form = sends | {field: shown(row)}
    setattr(row, column, meanwhile)
    session.flush()
    refused = admin_client.post(path, data=form)
    assert refused.status_code == HTTPStatus.CONFLICT
    assert str(RULES[CHANGED]) in text(refused)
    session.refresh(row)
    assert getattr(row, column) == meanwhile
    # Shown again as it is now, the form saves.
    form = sends | {field: shown(row)}
    assert admin_client.post(path, data=form).status_code == HTTPStatus.SEE_OTHER


# A field of each form, sent wrong: every form in FORMS has one.
WRONG: Final[dict[str, dict[str, str]]] = {
    "item": {"minimum": "-1"},
    "package": {"size": "-5"},
    "package_settings": {"minimum_sealed": "1.5"},
    "category": {"name": ""},
    "location": {"name": ""},
    "reading": {"reading": "xx"},
    "volunteer": {"name": ""},
    "device": {"label": "x" * (NAME_MAX + 1)},
    "reason": {"name": "x" * (NAME_MAX + 1)},
    "scan": {"name_check_minutes": "-1"},
    "sign_in": {"session_days": "0"},
    "site": {"time_zone": "Mars/Olympus_Mons"},
}


@pytest.mark.parametrize("name", FORMS)
def test_a_stale_form_says_so_before_its_fields_problems(
    admin_client: TestClient, session: Session, name: str
) -> None:
    """At once, so the admin does not fix a field only to be told the row
    changed, losing what they typed (inventory-tng-ryjv)."""
    make, column, meanwhile = FORMS[name]
    path, sends, row, field = make(session)
    form = sends | WRONG[name] | {field: shown(row)}
    # Sent while current, the field is refused: it really is wrong.
    refused = admin_client.post(path, data=form)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert str(RULES[CHANGED]) not in text(refused)
    setattr(row, column, meanwhile)
    session.flush()
    refused = admin_client.post(path, data=form)
    assert refused.status_code == HTTPStatus.CONFLICT
    assert str(RULES[CHANGED]) in text(refused)


@pytest.mark.parametrize("version", ["", "0", "x"])
def test_a_form_without_its_version_is_refused(
    admin_client: TestClient, session: Session, version: str
) -> None:
    path, sends, row, _ = category_form(session)
    refused = admin_client.post(path, data=sends | {"version": version})
    assert refused.status_code == HTTPStatus.CONFLICT
    assert getattr(row, "name") == "Radios"  # noqa: B009


def test_each_change_moves_the_version_on(session: Session) -> None:
    """In the update itself (db/locking._next_version); a row added starts at 1."""
    radios = add(session, Category(name="Radios"))
    started = radios.edit_version
    assert started == 1
    radios.name = "Antennas"
    session.flush()
    assert radios.edit_version == started + 1


def test_a_receipt_moves_no_version(session: Session) -> None:
    """It lowers what is on order, which no edit form sets, so an
    administrator's save of the item meanwhile is not refused."""
    radios = add(session, Category(name="Radios"))
    item = add(
        session, Item(name="LiteBeam", category_id=radios.id, on_order=Decimal(5))
    )
    item.on_order = Decimal(2)
    session.flush()
    assert item.edit_version == 1
