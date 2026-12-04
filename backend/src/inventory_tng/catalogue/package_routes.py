"""An item's packages, on its page (item_page.item_page): added,
renamed or resized while none of it has moved, retired and brought back,
whether its opened ones are followed, and its too-short length and minimum
sealed. A package's amount typed in a unit its item has left since is
asked again in the new one (inventory-tng-74f3)."""

from collections.abc import Mapping
from functools import partial
from http import HTTPStatus
from typing import Annotated, Final

from fastapi import APIRouter, Form, Request
from fastapi.responses import Response

from inventory_tng.admins.guards import AdminSignedIn
from inventory_tng.catalogue import forms, items
from inventory_tng.catalogue.answered_reading_rules import decided, deciding
from inventory_tng.catalogue.item_page import (
    SHORT_UNDER_SIZE,
    ItemForm,
    item_page,
    package_form,
    short_end_to_set,
)
from inventory_tng.catalogue.items_routes import TRACKING, item_changed
from inventory_tng.catalogue.loose_notice import loose_query
from inventory_tng.catalogue.paths import ITEMS
from inventory_tng.catalogue.queries import package_of_item
from inventory_tng.catalogue.units import changes
from inventory_tng.core.db.errors import refusal
from inventory_tng.core.db.locking import stale_as_read, stale_since
from inventory_tng.core.db.sessions import DbSession
from inventory_tng.core.phrases import Separator, Words, lazy_gettext
from inventory_tng.models.catalogue import Item
from inventory_tng.stock.forms import now_counted_in
from inventory_tng.stock.open_packages import open_packages
from inventory_tng.web.admin_pages import TextForm, now
from inventory_tng.web.decimal_separator import decimal_separator
from inventory_tng.web.forms import (
    ALERTS,
    CHANGED,
    RETIRED,
    RULES,
    WHOLE_UNITS,
    form_version,
    unit_free_problem,
)
from inventory_tng.web.pages import add_notices, not_found, redirect

router = APIRouter(include_in_schema=False)

PACKAGE_ADDED: Final = lazy_gettext("Package added.")
PACKAGE_RETIRED: Final = lazy_gettext("Package retired.")
PACKAGE_SAVED: Final = lazy_gettext("Package saved.")
PACKAGE_RESTORED: Final = lazy_gettext("Package brought back.")
PACKAGE_TRACKING: Final = lazy_gettext("Saved: how its opened packages are followed.")
PACKAGE_SETTINGS: Final = lazy_gettext(
    "Saved: when an open one is a short end, and how many sealed to keep."
)
add_notices(
    {
        "package_added": PACKAGE_ADDED,
        "package_retired": PACKAGE_RETIRED,
        "package_saved": PACKAGE_SAVED,
        "package_restored": PACKAGE_RESTORED,
        "package_tracking": PACKAGE_TRACKING,
        "package_settings": PACKAGE_SETTINGS,
    }
)

# The unit a package form showed its amount in, the item's to add one or
# the package's for its too-short length, compared as it is saved
# (changes.require_unit_shown); the package's for its size, to say a
# form refused as changed since was so as its unit changed.
UNIT_SHOWN: Final = "unit_shown"


def _asked_in_unit_now(
    problems: dict[str, Words],
    form: Mapping[str, str],
    box: str,
    unit: str,
    *,
    required: Words | None = None,
    separator: Separator,
) -> None:
    """A package form drawn again, for whatever reason, its amount in `box`
    typed in a unit other than `unit`, the one it is in now: said beside
    it, so the number is checked, not saved again in the new unit as the
    form now shows it. Anything else wrong with it in any unit is said
    after, so both are fixed at once; what depends on the unit is not, as
    the number is to be typed again in the new one (inventory-tng-hhlr)."""
    if form.get(UNIT_SHOWN, "") == unit:
        return
    problems[box] = now_counted_in(
        unit,
        unit_free_problem(
            form.get(box, ""), positive=True, required=required, separator=separator
        ),
    )


@router.post(f"{ITEMS}/{{item_id}}/packages")
def add_package(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    item_id: int,
    form: TextForm,
    package_name: Annotated[str, Form()] = "",
    size: Annotated[str, Form()] = "",
) -> Response:
    found = session.get(Item, item_id)
    if found is None:
        return not_found()
    typed = forms.typed_name(session, package_name, form)
    name = typed.name
    separator = decimal_separator(request)
    parsed, problems = forms.package_fields(found, typed, size, separator=separator)
    if parsed is not None and not problems:
        package, broken = refusal(
            session,
            deciding(
                session,
                typed,
                signed,
                lambda: items.add_package(
                    session, found, name, parsed, shown_unit=form.get(UNIT_SHOWN, "")
                ),
            ),
            "unique",
            RETIRED,
            items.READ_ALIKE,
            items.PACKAGE_WHOLE,
            changes.UNIT_CHANGED,
            item_id=item_id,
        )
        if broken == RETIRED:
            return item_page(request, session, signed, found, alert=RULES[RETIRED])
        if package is not None:
            decided(session, typed, item_package_id=package.id)
            session.commit()
            return redirect(
                f"{ITEMS}/{item_id}", notice="package_added", section="packages"
            )
        if broken == items.PACKAGE_WHOLE:  # Its item made each meanwhile.
            problems["size"] = WHOLE_UNITS
        elif broken == changes.UNIT_CHANGED:  # Asked again in its unit now.
            problems["size"] = now_counted_in(found.unit)
        else:
            problems["package_name"] = (
                forms.read_alike(session, typed)
                if broken == items.READ_ALIKE
                else forms.PACKAGE_TAKEN
            )
    _asked_in_unit_now(
        problems,
        form,
        "size",
        found.unit,
        required=forms.size_required(found.unit),
        separator=separator,
    )
    values = {**form, "size": size}
    return item_page(
        request,
        session,
        signed,
        found,
        problems=problems,
        values=values,
        form_sent_back=ItemForm.NEW_PACKAGE,
    )


@router.post(f"{ITEMS}/{{item_id}}/packages/{{package_id}}")
def save_package(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    item_id: int,
    package_id: int,
    form: TextForm,
    package_name: Annotated[str, Form()] = "",
    size: Annotated[str, Form()] = "",
    package_version: Annotated[str, Form()] = "",
) -> Response:
    """A package renamed, or resized while none of it has moved."""
    package = package_of_item(session, item_id, package_id)
    if package is None:
        return not_found()
    found = session.get_one(Item, item_id)
    typed = forms.typed_name(session, package_name, form)
    name = typed.name
    separator = decimal_separator(request)
    # Read once the form is known not to be shown as it is now, so a
    # number with the other separator is counted refused only when said so.
    read = partial(
        forms.package_fields,
        found,
        typed,
        size,
        kept=package.size,
        stored_name=package.name,
        separator=separator,
    )
    # Beside the fields of the package it was sent for.
    values = {**form, "size": size, "package_version": package_version}
    seen = form_version(package_version)
    # Changed since it was shown: said before what is wrong with what was
    # typed, so the admin learns it once (inventory-tng-hnta). Not found
    # if retired, as the save would be; both checked again as it saves.
    # Not locked: the save's answers read names again first, locking their
    # items before this package (deciding, items.reread), as a stock save
    # holds them (stock/ledger.py).
    if package.retired_at is not None:
        return not_found()
    if stale_as_read(package, seen):
        if form.get(UNIT_SHOWN, package.unit) == package.unit or (
            not changes.only_unit_changed(session, package, seen)
        ):
            return item_page(request, session, signed, found, alert=RULES[CHANGED])
        # Only its item's unit switched, which moves its packages' versions
        # (inventory-tng-74f3): asked again in the new unit, as the other
        # package forms ask, keeping what was typed, at the version as
        # read, which only_unit_changed's history covers; a change after
        # it is refused as the form is sent again.
        _, problems = read()
        _asked_in_unit_now(
            problems,
            form,
            "size",
            package.unit,
            required=forms.size_required(package.unit),
            separator=separator,
        )
        return item_page(
            request,
            session,
            signed,
            found,
            problems=problems,
            values=values | {"package_version": str(package.edit_version)},
            form_sent_back=package_form(package_id),
            status_code=HTTPStatus.CONFLICT,
        )
    parsed, problems = read()
    if parsed is not None and not problems:
        _, broken = refusal(
            session,
            deciding(
                session,
                typed,
                signed,
                lambda: items.save_package(session, package, name, parsed, seen=seen),
            ),
            items.READ_ALIKE,
            "unique",
            *items.SIZE_FIXED_RULES.values(),
            SHORT_UNDER_SIZE,
            items.PACKAGE_WHOLE,
            *ALERTS,
            item_package_id=package_id,
        )
        # Its size field is gone once fixed: said above the page, as for a
        # form that went stale.
        if broken in {*ALERTS, *items.SIZE_FIXED_RULES.values()}:
            return item_page(request, session, signed, found, alert=RULES[broken])
        if broken is None:
            decided(session, typed, item_package_id=package_id)
            session.commit()
            return redirect(
                f"{ITEMS}/{item_id}", notice="package_saved", section="packages"
            )
        if broken == "unique":
            problems["package_name"] = forms.PACKAGE_TAKEN
        elif broken == items.READ_ALIKE:
            problems["package_name"] = forms.read_alike(session, typed)
        else:  # SHORT_UNDER_SIZE, or PACKAGE_WHOLE: its item made each.
            problems["size"] = RULES[broken]
    return item_page(
        request,
        session,
        signed,
        found,
        problems=problems,
        values=values,
        form_sent_back=package_form(package_id),
    )


@router.post(f"{ITEMS}/{{item_id}}/packages/{{package_id}}/restore")
def restore_package(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    item_id: int,
    package_id: int,
) -> Response:
    package = package_of_item(session, item_id, package_id)
    if package is None:
        return not_found()
    _, broken = refusal(
        session,
        lambda: items.restore_package(session, package),
        RETIRED,
        items.PACKAGE_WHOLE,
        item_package_id=package_id,
    )
    found = session.get_one(Item, item_id)
    if broken is None:
        session.commit()
        to_set = short_end_to_set(session, found, package_id)
        short = {"short": str(package_id)} if to_set else {}
        return redirect(
            f"{ITEMS}/{item_id}", notice="package_restored", section="packages", **short
        )
    # Nor holding a fraction, to an item counted each: it has no box to
    # change while retired, so a new package is added instead (Ali,
    # 2026-11-23, inventory-tng-fa5i).
    if broken == items.PACKAGE_WHOLE:
        return item_page(request, session, signed, found, held_back=package)
    return item_page(request, session, signed, found, alert=RULES[RETIRED])


@router.post(f"{ITEMS}/{{item_id}}/packages/{{package_id}}/retire")
def retire_package(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    item_id: int,
    package_id: int,
) -> Response:
    package = package_of_item(session, item_id, package_id)
    if package is None:
        return not_found()
    return item_changed(
        request,
        session,
        signed,
        item_id,
        lambda: items.retire_package(session, package, now()),
        "package_retired",
        undo=str(package_id),
    )


@router.post(f"{ITEMS}/{{item_id}}/packages/{{package_id}}/tracking")
def track_package(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    item_id: int,
    package_id: int,
    track: Annotated[str, Form()] = "",
) -> Response:
    """A package's own "track each opened package", or as its item says.
    No longer followed, what is left on its open packages is made loose
    (open_packages.unfollowing)."""
    package = package_of_item(session, item_id, package_id)
    if package is None or track not in TRACKING:
        return not_found()
    done, broken = refusal(
        session,
        lambda: open_packages.unfollowing(
            session,
            signed.admin.id,
            now(),
            lambda: items.track_package(session, package, TRACKING[track]),
            package_ids=() if TRACKING[track] else [package_id],
        ),
        RETIRED,
        CHANGED,
        item_package_id=package_id,
    )
    if done is None:
        assert broken is not None  # refusal() returns one or the other.
        found = session.get_one(Item, item_id)
        return item_page(request, session, signed, found, alert=RULES[broken])
    session.commit()
    return redirect(
        f"{ITEMS}/{item_id}",
        notice="package_tracking",
        section="packages",
        **loose_query(done[1]),
    )


@router.post(f"{ITEMS}/{{item_id}}/packages/{{package_id}}/settings")
def package_settings(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    item_id: int,
    package_id: int,
    form: TextForm,
) -> Response:
    """A package's too-short-to-use length and minimum sealed, each blank
    for none; the length kept as it is where the page has no box for it
    (_short_shown), so none is sent. Refused if the package changed since
    the form was shown (inventory-tng-ddg4)."""
    short_below = form.get("short_below")
    minimum_sealed = form.get("minimum_sealed", "")
    package_version = form.get("package_version", "")
    package = package_of_item(session, item_id, package_id)
    if package is None:
        return not_found()
    found = session.get_one(Item, item_id)
    seen = form_version(package_version)
    if changes.only_unit_changed(session, package, seen):
        # Only its item's unit switched, which moves its packages' versions
        # (inventory-tng-74f3) but nothing this form shows: saved at the
        # version as read, before the history that covers it, so a change
        # after it is still refused, and only that counted as stale. A
        # length typed in the unit left is asked again in the new one, as
        # below.
        seen = package.edit_version
    # Changed since it was shown: said before what is wrong with what was
    # typed (inventory-tng-ryjv). Not found if retired, as the save would
    # be, though retiring it changed it too.
    stale = stale_since(session, package, seen)
    if package.retired_at is not None:
        return not_found()
    if stale:
        return item_page(request, session, signed, found, alert=RULES[CHANGED])
    separator = decimal_separator(request)
    short, minimum, problems = forms.package_settings_fields(
        package, found.unit, short_below, minimum_sealed, separator=separator
    )
    values = {"minimum_sealed": minimum_sealed, "package_version": str(seen)}
    if short_below is not None:
        values["short_below"] = short_below
    if not problems:
        _, broken = refusal(
            session,
            lambda: items.package_settings(
                session,
                package,
                short,
                minimum,
                shown_unit=form.get(UNIT_SHOWN, ""),
                keep_short=short_below is None,
                seen=seen,
            ),
            *ALERTS,
            SHORT_UNDER_SIZE,
            items.PACKAGE_WHOLE,
            changes.UNIT_CHANGED,
            item_package_id=package.id,
        )
        if broken in ALERTS:
            return item_page(request, session, signed, found, alert=RULES[broken])
        if not broken:
            session.commit()
            return redirect(
                f"{ITEMS}/{item_id}", notice="package_settings", section="packages"
            )
        # Resized meanwhile to no more than it, its item made each, or its
        # unit changed: said beside it, as above.
        problems["short_below"] = {
            items.PACKAGE_WHOLE: WHOLE_UNITS,
            changes.UNIT_CHANGED: now_counted_in(package.unit),
        }.get(broken, forms.SHORTER_THAN_WHOLE)
    if short_below and short_below.strip():  # A length typed, in a unit.
        _asked_in_unit_now(
            problems, form, "short_below", package.unit, separator=separator
        )
    return item_page(
        request,
        session,
        signed,
        found,
        problems=problems,
        values=values,
        form_sent_back=package_form(package_id),
    )
