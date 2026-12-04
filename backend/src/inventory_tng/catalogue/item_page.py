"""An item's page, drawn by items_routes.py and package_routes.py."""

from collections import Counter
from collections.abc import Mapping, Sequence
from enum import StrEnum
from http import HTTPStatus
from typing import Final, NamedTuple

import structlog
from fastapi import Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from inventory_tng.admins.guards import SignedIn
from inventory_tng.catalogue import forms, items, queries
from inventory_tng.catalogue.item_name_field import name_field
from inventory_tng.catalogue.loose_notice import loose_said
from inventory_tng.catalogue.paths import ITEMS, unit_recount
from inventory_tng.catalogue.units import changes
from inventory_tng.catalogue.units.amount_rules import (
    becomes_counted_whole,
    counted_whole,
)
from inventory_tng.core.db.rule_names import RuleName
from inventory_tng.core.local_time import site_zone
from inventory_tng.core.phrases import Words, ngettext
from inventory_tng.labels import labels
from inventory_tng.labels.paths import item_labels
from inventory_tng.models.catalogue import Item, ItemPackage
from inventory_tng.models.labels import Label
from inventory_tng.models.stock import OpenPackage
from inventory_tng.stock.ledger import tracks_opened
from inventory_tng.stock.open_packages import open_packages
from inventory_tng.stock.open_packages.listing import (
    BY_OPENED,
    BY_PACKAGE,
    BY_SHOWS,
    OLDEST_FIRST,
)
from inventory_tng.stock.queries import item_total
from inventory_tng.web.admin_pages import admin_page, retirement
from inventory_tng.web.forms import RULES
from inventory_tng.web.listing import UNASKED, Asked, Sorting, View, in_order
from inventory_tng.web.navigation import SECTION_ITEMS

log = structlog.get_logger(__name__)

# The item form's answer to "Were the recorded amounts really in m?"
# (changes.UNIT_UNCONFIRMED): its button, Yes or No, and the unit it asked
# about, so an answer about another is asked again.
RECORDED: Final = "unit_recorded"
RECORDED_IN: Final = "unit_asked"
# Whether the item form showed its unit free, Reorder at read in the unit
# chosen, or fixed, read in the item's own: "yes" or "no", the save
# refused as changed since if it is no longer so
# (changes.require_fixed_as_shown).
UNIT_FREE: Final = "unit_free"


def followed_now(count: int) -> str:
    """The hint under a setting that would make what is left on `count`
    open packages, followed now, loose units if turned off (Ali,
    2026-11-24, inventory-tng-j89e)."""
    return ngettext(
        "%(num)s open package is followed now. Turning this off makes what's "
        "left on it loose units.",
        "%(num)s open packages are followed now. Turning this off makes what's "
        "left on them loose units.",
        count,
    )


# The item page's section of open packages, which its headings' links go
# back to.
OPEN_PACKAGES: Final = "open-packages"
# How an item's open packages sort: oldest first, the first reported used
# up before the rest, as they always have; or by a heading (Ali,
# 2026-11-18, inventory-tng-t150). The only list on the page that sorts,
# so its query string's sort and order are its own.
OPEN_SORTING: Final = Sorting(
    "oldest",
    {
        "oldest": OLDEST_FIRST,
        "package": BY_PACKAGE,
        "left": BY_SHOWS,
        "opened": BY_OPENED,
    },
)


class ItemForm(StrEnum):
    """Which of the item page's forms was sent back (`form_sent_back`):
    only its boxes show what was typed and are marked refused, as several
    share box names, package_name and size in every package's form and in
    Add a package (inventory-tng-1rmm). item.html compares them by name
    (`item_forms`), a package's own by `package_form`."""

    ITEM = "item"
    ALIAS = "alias"
    NEW_PACKAGE = "new_package"


# A size at or below its too-short length (models.catalogue.ItemPackage).
SHORT_UNDER_SIZE: Final[RuleName] = "ck_item_package_short_below_under_size"


def package_form(package_id: int) -> str:
    """A package's own forms, its name and size and its settings, as
    `form_sent_back` names them: one name for both, as no box either reads
    back from what was sent has a name the other's has (each sends a
    hidden unit_shown, never read back)."""
    return f"package-{package_id}"


def _short_fraction(
    session: Session,
    item: Item,
    problems: Mapping[str, Words] | None,
    values: Mapping[str, str] | None,
) -> int | None:
    """The package whose Too short to use box a switch to each refused for
    its fraction is outlined in, as the words beside the unit do not name
    it (Ali, 2026-11-23, inventory-tng-fa5i); None for any other page."""
    unit = (values or {}).get("unit", "")
    switching = becomes_counted_whole(item.unit, unit)
    if not switching or "unit" not in (problems or {}):
        return None
    package = items.fractional_package(session, item.id)
    if package is None or forms.size_has_fraction(package):
        return None
    return package.id


def _short_shown(
    item: Item,
    packages: Sequence[ItemPackage],
    short_fraction: int | None,
    problems: Mapping[str, Words] | None,
    form_sent_back: str | None,
) -> set[int]:
    """The packages whose Too short to use box the item page shows: those
    whose opened ones are followed, as it only says when an open package is
    a short end (Ali, 2026-11-23, inventory-tng-j89e); one whose box is
    to be set whole, outlined, so it can be (inventory-tng-fa5i); and one
    a resize was refused for, at or below its length, so it can be
    changed first. The value of one hidden is kept."""
    each = counted_whole(item.unit)
    resized = (problems or {}).get("size") is RULES[SHORT_UNDER_SIZE]
    return {
        package.id
        for package in packages
        if tracks_opened(item.track_opened, package.track_opened)
        or package.id == short_fraction
        or (each and forms.short_has_fraction(package))
        or (resized and form_sent_back == package_form(package.id))
    }


class FollowedNow(NamedTuple):
    """The hints of open packages followed now (followed_now): under the
    item's box, or None, and under each package's own setting, by id."""

    item: str | None
    packages: dict[int, str]


def _followed_now(
    item: Item, packages: Sequence[ItemPackage], opened: Sequence[open_packages.Shown]
) -> FollowedNow:
    """The item's hint counts only the open packages that follow its own
    setting, their package set "Same as the item"; a package's counts its
    own open ones while they are followed. None where none would be made
    loose (Ali, 2026-11-24, inventory-tng-j89e)."""
    by_package = Counter(each.row.package_id for each in opened)
    as_item = sum(
        by_package[package.id] for package in packages if package.track_opened is None
    )
    return FollowedNow(
        followed_now(as_item) if item.track_opened and as_item else None,
        {
            package.id: followed_now(by_package[package.id])
            for package in packages
            if by_package[package.id]
            and tracks_opened(item.track_opened, package.track_opened)
        },
    )


class FixedBy(NamedTuple):
    """Why an item's unit is fixed, if it is, and its labels not revoked,
    its own and its packages', read together."""

    why: changes.UnitFixed | None
    printed: Sequence[labels.Named]


def unit_fixed_by(session: Session, item: Item) -> FixedBy:
    """Why the item's unit is fixed, and its labels: labels revoked
    between the two reads fix nothing, so no hint or note says "0
    labels"."""
    why = changes.unit_fixed(session, item)
    printed = labels.current_of(session, Label.item_id == item.id)
    return FixedBy(None if why == "labelled" and not printed else why, printed)


def item_page(
    request: Request,
    session: Session,
    signed: SignedIn,
    item: Item,
    *,
    problems: Mapping[str, Words] | None = None,
    values: Mapping[str, str] | None = None,
    form_sent_back: str | None = None,
    alert: Words | None = None,
    similar: Sequence[items.Close] = (),
    undo: str | None = None,
    asked: Asked = UNASKED,
    held_back: ItemPackage | None = None,
    short_to_set: ItemPackage | None = None,
    asking_unit: bool = False,
    unit_declined: changes.UnitFixed | None = None,
    unit_declined_to: str | None = None,
    unit_example: queries.UnitChangeExample | None = None,
    fixed_by: FixedBy | None = None,
    status_code: int | None = None,
) -> HTMLResponse:
    """The item's page; its open packages sorted as `asked`, all of them.
    `values` and `problems`, those of the form `form_sent_back` names, sent
    back refused or asking more (ItemForm, package_form).
    `asking_unit`, the form sent back asks whether what was recorded was
    in its unit, Yes and No in place of Save (changes.UNIT_UNCONFIRMED).
    With `held_back`, a retired package not brought back for its size's
    fraction: said above the page, with a link to add a new package. With
    `short_to_set`, a package brought back whose Too short to use box is
    outlined, the whole numbers it may be beside it. `unit_declined`, why
    the unit is fixed when its question was answered No, to change it to
    `unit_declined_to`: labels, and the form links to revoke them; or
    stock moved or its amounts converted, and it links to the guided
    recount (units/recounts), saying what it does: `unit_example`, the
    amount the note gives as an example (queries.unit_change_example), if
    any. A retired item's No leaves it unset: its note links nothing.
    `fixed_by`, why its unit is fixed and its labels as the note read
    them, so the page says the same; read here if not given. Its status
    is `status_code`, if given, else as admin_page says."""
    here = f"{ITEMS}/{item.id}"
    packages = queries.packages_of_item(session, item.id)
    view = View.read(here, OPEN_SORTING, asked, anchor=OPEN_PACKAGES)
    opened = in_order(
        open_packages.shown(session, OpenPackage.item_id == item.id), view
    )
    log.debug("open packages listed", item_id=item.id, found=len(opened), sort=view.by)
    short_fraction = _short_fraction(session, item, problems, values)
    fixed, printed = fixed_by or unit_fixed_by(session, item)
    by_package = Counter(each.label.package_id for each in printed)
    # Only a current one's size can change.
    current = [each.id for each in packages if each.retired_at is None]
    sizes = {
        each: why
        for each, why in items.sizes_fixed(session, current).items()
        if why == "used" or by_package[each]
    }
    return admin_page(
        request,
        signed,
        "catalogue/item.html",
        {
            "title": item.name_shown,
            "here": here,
            "back_link": (ITEMS, SECTION_ITEMS),
            "item": item,
            **retirement(session, item),
            "packages": packages,
            "contains": forms.CONTAINS,
            "aliases": items.aliases(session, item.id),
            "sizes_fixed": sizes,
            "undo": undo,
            "categories": [
                c for c in queries.categories_by_name(session) if c.retired_at is None
            ],
            "units": changes.units_open(item.unit, fixed),
            "unit_fixed": fixed,
            "asking_unit": asking_unit,
            "unit_declined": unit_declined,
            "recorded": RECORDED,
            "recorded_in": RECORDED_IN,
            "unit_free": UNIT_FREE,
            "its_labels": item_labels(item.id),
            "recount_to": unit_declined_to,
            "recount_in": unit_declined_to and unit_recount(item.id, unit_declined_to),
            "unit_example": unit_example,
            # Converted before: the recount asks its packages' sizes again.
            "recount_resizes": unit_declined == "converted"
            and any(each.unit == item.unit for each in packages),
            "in_stock": item_total(session, item.id),
            "labels": printed,
            "labels_printed": len(printed),
            "package_labels_printed": by_package,
            "open_packages": opened,
            "open_view": view,
            "zone": site_zone(session),
            "problems": problems,
            "values": values,
            "form_sent_back": form_sent_back,
            "item_forms": ItemForm,
            "package_form": package_form,
            "short_fraction": short_fraction,
            "alert": alert,
            "held_back": held_back,
            "short_to_set": short_to_set,
            "set_whole": short_to_set and forms.short_to_set(short_to_set),
            "short_shown": _short_shown(
                item, packages, short_fraction, problems, form_sent_back
            ),
            "followed_now": _followed_now(item, packages, opened),
            **name_field(session, similar),
            **loose_said(request),
        },
        status_code=HTTPStatus.CONFLICT if held_back else status_code,
    )


def short_end_to_set(
    session: Session, item: Item, package_id: int | None
) -> ItemPackage | None:
    """The package, just brought back, if it is current and too short to
    use below a fraction on an item counted each: its box is outlined to
    be set whole (Ali, 2026-11-23, inventory-tng-fa5i). Read on each
    show, so a reload once it is set whole outlines nothing."""
    if package_id is None or not counted_whole(item.unit):
        return None
    package = queries.package_of_item(session, item.id, package_id)
    if package is None or package.retired_at is not None:
        return None
    if not forms.short_has_fraction(package):
        return None
    log.debug("package short end to set", item_package_id=package.id)
    return package
