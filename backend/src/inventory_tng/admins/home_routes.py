"""The administrators' home page: where everything is, how much of it, what
others changed of who may sign in that one has not seen (activity.py),
and what to put right: so nobody is locked out (docs/decisions/0012), and
stock at a retired place."""

from typing import Final, NamedTuple

from fastapi import APIRouter, Request
from fastapi.responses import Response

from inventory_tng.admins import accounts, activity
from inventory_tng.admins.guards import AdminSignedIn
from inventory_tng.admins.paths import ACCOUNT, ADMINS, HOME
from inventory_tng.catalogue.paths import CATEGORIES, ITEMS
from inventory_tng.catalogue.queries import current_count
from inventory_tng.core.db.sessions import DbSession
from inventory_tng.core.local_time import site_zone
from inventory_tng.core.mail import MailOn
from inventory_tng.core.phrases import Words, lazy_gettext
from inventory_tng.models.catalogue import Category, Item
from inventory_tng.models.places import Location
from inventory_tng.models.volunteers import Volunteer
from inventory_tng.places.paths import LOCATIONS
from inventory_tng.stock import needs_action
from inventory_tng.stock.balance import retired_places_holding_stock
from inventory_tng.stock.paths import COUNTS
from inventory_tng.volunteers.paths import VOLUNTEERS
from inventory_tng.web.admin_pages import admin_page

router = APIRouter(include_in_schema=False)

ALONE: Final = lazy_gettext(
    "You're the only administrator: if you were locked out, nobody could let "
    "you back in."
)
INVITE_ANOTHER: Final = lazy_gettext("Invite another")
NO_EMAIL: Final = lazy_gettext(
    "Your account has no email address, so you can't reset your own password."
)
ADD_ONE: Final = lazy_gettext("Add one")
HOME_TITLE: Final = lazy_gettext("Inventory")


class Advice(NamedTuple):
    """Something to put right, and where."""

    words: Words
    path: str
    action: Words


# How many current rows of each, on the home page, by its section's path.
COUNTED: Final = {
    ITEMS: Item,
    CATEGORIES: Category,
    LOCATIONS: Location,
    VOLUNTEERS: Volunteer,
}


@router.get(HOME)
def home(
    request: Request, signed: AdminSignedIn, session: DbSession, mail_on: MailOn
) -> Response:
    current = {path: current_count(session, model) for path, model in COUNTED.items()}
    # While it is so, every administrator is told.
    warnings: list[Advice] = []
    if accounts.admins_who_can_sign_in(session) == 1:
        warnings.append(Advice(ALONE, ADMINS, INVITE_ANOTHER))
    if not signed.admin.email and mail_on:
        warnings.append(Advice(NO_EMAIL, ACCOUNT, ADD_ONE))
    changes = activity.unseen_changes(session, signed.admin.id)
    return admin_page(
        request,
        signed,
        "admins/admin_home.html",
        {
            "title": HOME_TITLE,
            "current": current,
            "warnings": warnings,
            "retired_places": retired_places_holding_stock(session),
            "counts_path": COUNTS,
            # What others changed of who may sign in that this
            # administrator has not seen on the administrators page: the
            # changes every other admin page counts (Ali, 2026-11-30, New
            # York time), so those without an email hear of it too.
            "changes": changes,
            # No count line above them: they are what it counts.
            "unseen_changes": 0,
            # What waits for an administrator's decision, until it is made
            # (docs/decisions/0020): unlike changes, not cleared by
            # looking, and never mailed.
            "needs": needs_action.needs_action(session),
            "admins_path": ADMINS,
            "zone": site_zone(session),
        },
    )
