"""The administrators list's page, drawn by admins_routes.py, and how
it sorts."""

from collections.abc import Mapping
from typing import Annotated, Final

import structlog
from fastapi import Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from inventory_tng.admins import accounts, activity, queries
from inventory_tng.admins.guards import ACCOUNT_CHANGE, SignedIn, code_field
from inventory_tng.admins.paths import ADMINS
from inventory_tng.core.local_time import site_zone
from inventory_tng.core.phrases import Words
from inventory_tng.web.admin_pages import admin_page
from inventory_tng.web.listing import AskedView, Sort, Sorting, View, arranged
from inventory_tng.web.navigation import SECTION_ADMINS

log = structlog.get_logger(__name__)


# How the list of administrators sorts, each row an Admin and whether it
# uses an authenticator: by name, as it always has, or by a heading, those
# with one first (Ali, 2026-11-15, inventory-tng-qwb).
SORTING: Final = Sorting(
    "name",
    {
        "name": Sort.keyed(lambda row: row[0].username.lower()),
        "email": Sort.keyed(lambda row: row[0].email is not None, first="desc"),
        "authenticator": Sort.keyed(lambda row: row[1], first="desc"),
    },
)


def _view(asked: AskedView) -> View:
    """The list's view as its query string asks."""
    return View.read(ADMINS, SORTING, asked)


Viewed = Annotated[View, Depends(_view)]


def list_page(
    request: Request,
    session: Session,
    signed: SignedIn,
    *,
    view: View,
    problems: Mapping[str, Words] | None = None,
    values: Mapping[str, str] | None = None,
    changes: list[activity.Shown] | None = None,
) -> HTMLResponse:
    admins = queries.admins_by_username(session)
    with_totp = accounts.admins_using_totp(session)
    rows, view = arranged(
        ((a, a.id in with_totp) for a in admins if a.retired_at is None),
        view,
    )
    log.debug("admins listed", found=view.found, sort=view.by, page=view.page)
    return admin_page(
        request,
        signed,
        "admins/admins.html",
        {
            "title": SECTION_ADMINS,
            "here": ADMINS,
            "view": view,
            "current": [a for a, _ in rows],
            "retired": [a for a in admins if a.retired_at is not None],
            "with_totp": with_totp,
            "with_password": accounts.admins_with_passwords(session),
            **code_field(signed, ACCOUNT_CHANGE),
            "changes": activity.recent(session) if changes is None else changes,
            "zone": site_zone(session),
            "problems": problems,
            "values": values,
        },
    )
