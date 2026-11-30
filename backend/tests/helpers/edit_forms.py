"""Every edit form of a Versioned row, as shown, and a change another
administrator saves meanwhile: what the stale-form tests send, one after
the other (tests/across/test_edit_forms.py) and at once
(tests/across/test_requests_at_once.py)."""

from collections.abc import Callable
from decimal import Decimal
from typing import Final, NamedTuple

from sqlalchemy.orm import Session

from inventory_tng.catalogue.paths import CATEGORIES, ITEMS, READINGS
from inventory_tng.catalogue.units import reading_rules, units
from inventory_tng.core.db.base import Base
from inventory_tng.devices.paths import DEVICES
from inventory_tng.models.catalogue import Category, ItemPackage
from inventory_tng.models.places import Location
from inventory_tng.models.site_settings import (
    ScanSettings,
    SignInSettings,
    SiteSettings,
)
from inventory_tng.models.stock import AdjustmentReason
from inventory_tng.models.volunteers import Volunteer
from inventory_tng.places.paths import LOCATIONS
from inventory_tng.site_settings.paths import SETTINGS
from inventory_tng.volunteers.paths import VOLUNTEERS

from helpers.devices import new_device
from helpers.items import item_form, new_item
from helpers.rows import add


class Form(NamedTuple):
    """An edit form as shown: where it is sent, what it sends but its
    version, its row, and the field its version is sent in (a settings
    form's is named for it, as three share a page, and a package's as its
    item's page holds both)."""

    path: str
    sends: dict[str, str]
    row: Base
    field: str = "version"


def _item(session: Session) -> Form:
    radios = add(session, Category(name="Radios"))
    item = new_item(session, radios)
    form = item_form(radios, name="LiteBeam 5AC")
    return Form(f"{ITEMS}/{item.id}", form, item)


def _package(session: Session) -> Form:
    item = new_item(session, add(session, Category(name="Radios")))
    box = add(session, ItemPackage(item_id=item.id, name="Box", size=Decimal(4)))
    form = {"package_name": "Bag", "size": "4", "unit_shown": "each"}
    path = f"{ITEMS}/{item.id}/packages/{box.id}"
    return Form(path, form, box, "package_version")


def _package_settings(session: Session) -> Form:
    package = _package(session)
    path = f"{package.path}/settings"
    return Form(path, {"minimum_sealed": "2"}, package.row, "package_version")


def category_form(session: Session) -> Form:
    radios = add(session, Category(name="Radios"))
    return Form(f"{CATEGORIES}/{radios.id}/name", {"name": "Antennas"}, radios)


def _location(session: Session) -> Form:
    hub = add(session, Location(name="Hub", kind="store"))
    return Form(f"{LOCATIONS}/{hub.id}", {"name": "Main hub"}, hub)


def _volunteer(session: Session) -> Form:
    ada = add(session, Volunteer(name="Ada"))
    return Form(f"{VOLUNTEERS}/{ada.id}", {"name": "Ada L", "email": ""}, ada)


def _reason(session: Session) -> Form:
    reason = add(session, AdjustmentReason(name="Dropped"))
    path = f"{SETTINGS}/reasons/{reason.id}"
    return Form(path, {"name": "Dropped in the river", "action": "rename"}, reason)


def _scan(session: Session) -> Form:
    row = session.get_one(ScanSettings, 1)
    return Form(f"{SETTINGS}/scan", {"name_check_minutes": "30"}, row, "scan_version")


def _sign_in(session: Session) -> Form:
    form = {
        "totp_policy": "optional",
        "session_days": "3",
        "confirm_hours": "12",
        "confirm_idle_minutes": "30",
        "account_change_minutes": "5",
        "password_link_minutes": "5",
        "password_min_characters": "12",
    }
    row = session.get_one(SignInSettings, 1)
    return Form(f"{SETTINGS}/sign-in", form, row, "sign_in_version")


def _site(session: Session) -> Form:
    row = session.get_one(SiteSettings, 1)
    return Form(f"{SETTINGS}/site", {"time_zone": "Europe/London"}, row, "site_version")


def _reading(session: Session) -> Form:
    (rule,) = reading_rules.decide(session, {"G": units.Rule(None)}, None)
    return Form(f"{READINGS}/{rule.id}", {"reading": "none"}, rule)


def _device(session: Session) -> Form:
    device, _ = new_device(session)
    return Form(f"{DEVICES}/{device.id}", {"label": "Store tablet"}, device)


# Each form, and a change another administrator saves meanwhile: a column
# of its row and its new value.
FORMS: Final[dict[str, tuple[Callable[[Session], Form], str, object]]] = {
    "item": (_item, "notes", "Outdoor only"),
    "package": (_package, "name", "Carton"),
    "package_settings": (_package_settings, "minimum_sealed", 10),
    "category": (category_form, "name", "Wireless"),
    "location": (_location, "name", "Depot"),
    "reading": (_reading, "reading", "g"),
    "volunteer": (_volunteer, "email", "ada@example.org"),
    "device": (_device, "label", "Lost"),
    "reason": (_reason, "name", "Soaked"),
    "scan": (_scan, "name_check_minutes", 20),
    "sign_in": (_sign_in, "session_days", 5),
    "site": (_site, "time_zone", "Asia/Tokyo"),
}
