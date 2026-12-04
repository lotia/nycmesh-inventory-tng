"""The items list and an item's page, with its aliases; its packages'
actions are in package_routes.py. Both draw the item page with
item_page.py. An item's unit is fixed once stock has moved in it or its
amounts have been converted, or while a label of it is printed and not
revoked (changes.unit_fixed): the form offers only another length, for
one in a length, and asks "Were the recorded amounts really in m?"
before it converts them (Ali, 2026-11-24, inventory-tng-y50b). Answered
No, it links to the guided recount (units/recount_routes), or, fixed
only by labels, to the item's labels, to revoke them and correct a
mistake. A package's size fixed only by labels says so too
(items.sizes_fixed). A retired item with stock left may still be taken,
never received (docs/decisions/0003)."""

from collections.abc import Callable, Mapping, Sequence
from typing import Annotated, Final

import structlog
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from sqlalchemy.orm import Session

from inventory_tng.admins.guards import AdminSignedIn, SignedIn
from inventory_tng.catalogue import forms, items, queries
from inventory_tng.catalogue.item_name_field import name_field
from inventory_tng.catalogue.item_page import (
    RECORDED,
    RECORDED_IN,
    UNIT_FREE,
    ItemForm,
    item_page,
    unit_fixed_by,
)
from inventory_tng.catalogue.items_listing import SEARCHED
from inventory_tng.catalogue.loose_notice import loose_query, loose_said
from inventory_tng.catalogue.paths import CATEGORIES, ITEMS, READINGS
from inventory_tng.catalogue.units import change_forms, changes, reading_rules
from inventory_tng.catalogue.units.amount_rules import counted_whole
from inventory_tng.catalogue.units.conversion import convertible
from inventory_tng.core.db.errors import refusal, refusal_naming_index
from inventory_tng.core.db.locking import stale_as_read
from inventory_tng.core.db.once_committed import once_committed
from inventory_tng.core.db.rule_names import RuleName
from inventory_tng.core.db.sessions import DbSession
from inventory_tng.core.phrases import Words, lazy_gettext
from inventory_tng.models.base import INTEGER_MAX, whole
from inventory_tng.models.catalogue import UNITS, Item, ItemAlias, ItemPackage
from inventory_tng.stock.open_packages import open_packages
from inventory_tng.web.admin_pages import TextForm, admin_page, now, undo_retire
from inventory_tng.web.decimal_separator import decimal_separator
from inventory_tng.web.forms import (
    ALERTS,
    CHANGED,
    RETIRED,
    RULES,
    WHOLE_UNITS,
    form_version,
)
from inventory_tng.web.listing import AskedView, Listing
from inventory_tng.web.navigation import SECTION_ITEMS
from inventory_tng.web.pages import add_notices, not_found, redirect

log = structlog.get_logger(__name__)

router = APIRouter(include_in_schema=False)

# Refused by _change_or_note, as a rule would be, to ask about close names.
CLOSE: Final = "close_names"
# The rules a change to an item may break, besides "unique", and the field
# each is shown by.
REFUSED_FIELDS: Final[dict[RuleName, str]] = {
    "item_category_current": "category_id",
    items.MINIMUM_WHOLE: "minimum",
    **dict.fromkeys(changes.UNIT_FIXED_RULES.values(), "unit"),
    changes.UNIT_CHECKS_WAITING: "unit",
    changes.UNIT_OUT_OF_RANGE: "unit",
}
SHOWN_FREE: Final = {"yes": True, "no": False}
# The refusals of a save of the item that say, as an alert above its page
# as it is now: ALERTS, and a unit fixed or freed since it was shown, by
# its cause.
ITEM_ALERTS: Final = ALERTS | changes.SINCE_SHOWN_RULES
# Those of them said above the form sent back, what was typed kept, as
# their words ask to check the unit and Reorder at and save again: all
# but a save changed since, whose form is shown afresh.
UNIT_SINCE_ALERTS: Final = changes.SINCE_SHOWN_RULES - {CHANGED}


class _AskFirst(Exception):  # noqa: N818 - control flow
    """A change whose name is close to other items': undone, to ask."""


def _change_or_note[T](
    session: Session,
    change: Callable[[], T],
    problems: dict[str, Words],
    fields: items.Fields,
    typed: forms.Typed,
    item_id: int | None = None,
    *,
    asked: list[items.Close] | None = None,
) -> tuple[T | None, str | None]:
    """Makes the change to `fields`: what it did, and None; or, if it
    breaks a unique index or one of REFUSED_FIELDS' rules, None, and the
    rule, which `problems` then says beside its field; or one of
    ITEM_ALERTS;
    or, given `asked` and every rule allowing it, CLOSE when other items'
    names or aliases are close to its (docs/decisions/0021), those items
    put in `asked`, and nothing of it kept."""

    def asking() -> T:
        done = change()
        # Renamed to its own alias, it was found by that name already.
        swapped = isinstance(done, items.Renamed) and done.swapped is not None
        if asked is not None and not swapped:
            session.flush()
            # An add returns its item; a save is of item_id's.
            made = done.id if isinstance(done, Item) else item_id or 0
            if near := items.similar(session, fields.name, made):
                asked.extend(near)
                raise _AskFirst
        return done

    try:
        done, refused = refusal_naming_index(
            session,
            asking,
            "unique",
            items.NAME_IS_ALIAS,
            items.READ_ALIKE,
            items.PACKAGES_WHOLE,
            changes.UNIT_UNCONFIRMED,
            *REFUSED_FIELDS,
            *ITEM_ALERTS,
            **({} if item_id is None else {"item_id": item_id}),
        )
    except _AskFirst:
        log.debug("close names asked about", item_id=item_id, found=len(asked or ()))
        return None, CLOSE
    broken = refused.rule if refused else None
    if refused is not None and broken in ("unique", items.NAME_IS_ALIAS):
        field, words = forms.taken(session, fields, typed, item_id, refused)
        problems[field] = words
    elif broken == items.READ_ALIKE:
        problems["name"] = forms.read_alike(session, typed)
    elif broken == items.PACKAGES_WHOLE:
        # Made a fraction after the form was checked: rare.
        fraction = forms.package_fraction(session, item_id) if item_id else None
        problems["unit"] = fraction or WHOLE_UNITS
    elif broken in REFUSED_FIELDS:
        if broken == items.MINIMUM_WHOLE:  # The form's own check let it by.
            log.warning("fractional reorder at let by the form", item_id=item_id)
        problems[REFUSED_FIELDS[broken]] = RULES[broken]
    return done, broken


TRACKING_ON: Final = lazy_gettext(
    "Their opened packages are followed now, where a package does not say otherwise."
)
TRACKING_OFF: Final = lazy_gettext(
    "Their opened packages become loose units now, where a package does not "
    "say otherwise."
)
TRACKING_NONE: Final = lazy_gettext("Tick the items to change first.")
TRACKING_SAME: Final = lazy_gettext(
    "Nothing changed: those ticked were set so already, or are retired."
)
ALIAS_ADDED: Final = lazy_gettext("Alias added.")
RENAMED: Final = lazy_gettext(
    "Renamed. The old name is kept as an alias so searches still find it; "
    "remove it below if it shouldn't be."
)
ALIAS_REMOVED: Final = lazy_gettext("Alias removed.")
add_notices(
    {
        "tracking_on": TRACKING_ON,
        "tracking_off": TRACKING_OFF,
        "tracking_none": TRACKING_NONE,
        "tracking_same": TRACKING_SAME,
        "tracking_changed": RULES[CHANGED],
        "alias_added": ALIAS_ADDED,
        "item_renamed": RENAMED,
        "alias_removed": ALIAS_REMOVED,
    }
)

# What "Same as the item", "Track" and "Don't track" send for a package,
# and "Track" and "Don't track" for the items ticked on the list.
TRACKING: Final = {"": None, "on": True, "off": False}


def _listed(
    asked: AskedView,
    q: str = "",
    show: str = "",
    pick: str = "",
    category: str = "",
) -> Listing[Item]:
    """The items list as its query string asks for it, with its filter by
    category (Ali, 2026-11-15): one not a number is none."""
    category_id = whole(category, 1, INTEGER_MAX)
    return SEARCHED.read(
        q,
        show,
        pick,
        asked,
        filters={"category": str(category_id or "")},
        where=[Item.category_id == category_id] if category_id else (),
    )


Listed = Annotated[Listing[Item], Depends(_listed)]


def _list_page(
    request: Request,
    session: Session,
    signed: SignedIn,
    *,
    listing: Listing[Item] | None = None,
    problems: Mapping[str, Words] | None = None,
    values: Mapping[str, str] | None = None,
    undo: str | None = None,
    similar: Sequence[items.Close] = (),
) -> HTMLResponse:
    listing = (listing or SEARCHED.read()).find(session)
    categories = queries.categories_by_name(session)
    return admin_page(
        request,
        signed,
        "catalogue/items.html",
        {
            "title": SECTION_ITEMS,
            "undo": undo,
            "here": ITEMS,
            "categories_path": CATEGORIES,
            "readings_path": READINGS,
            "listing": listing,
            "categories": [c for c in categories if c.retired_at is None],
            "all_categories": categories,
            "category_names": {c.id: c.name for c in categories},
            "units": UNITS,
            "problems": problems,
            "values": values,
            **name_field(session, similar),
            **loose_said(request),
        },
    )


def item_changed(
    request: Request,
    session: Session,
    signed: SignedIn,
    item_id: int,
    change: Callable[[], object],
    notice: str,
    *,
    section: str = "packages",
    **query: str,
) -> Response:
    """A change to an item's package or alias, made and committed, then the
    item page saying `notice` by `section`; refused, said above the page,
    while the item is retired."""
    _, broken = refusal(session, change, RETIRED, item_id=item_id)
    if broken:
        found = session.get_one(Item, item_id)
        return item_page(request, session, signed, found, alert=RULES[RETIRED])
    session.commit()
    return redirect(f"{ITEMS}/{item_id}", notice=notice, section=section, **query)


def deciding[T](
    session: Session, typed: forms.Typed, signed: SignedIn, change: Callable[[], T]
) -> Callable[[], T]:
    """`change`, after the answers it was asked keep as reading rules, in
    its savepoint: refused, it keeps neither."""

    def decide_then_change() -> T:
        if typed.answered:
            written = reading_rules.decide(session, typed.answered, signed.admin.id)
            typed.decided[:] = [rule.id for rule in written]
        return change()

    return decide_then_change


def decided(session: Session, typed: forms.Typed, **ids: int) -> None:
    """Log the reading rules a form wrote, once committed."""
    if typed.decided:
        once_committed(
            session,
            log.info,
            "reading rules set",
            reading_rule_ids=typed.decided,
            by="form",
            **ids,
        )


@router.get(ITEMS)
def list_items(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    listing: Listed,
    undo: str = "",
) -> Response:
    back = undo_retire(session, Item, undo, ITEMS)
    return _list_page(request, session, signed, listing=listing, undo=back)


@router.get(f"{ITEMS}/suggest")
def suggest_items(session: DbSession, listing: Listed) -> JSONResponse:
    """What the search box offers as one types (_listing.html)."""
    names = {c.id: c.name for c in queries.categories_by_name(session)}
    offered = listing.suggest(session, lambda item: names.get(item.category_id, ""))
    return JSONResponse(offered, headers={"Cache-Control": "no-store"})


@router.post(ITEMS)
def add_item(
    request: Request, signed: AdminSignedIn, session: DbSession, form: TextForm
) -> Response:
    form = forms.add_form(form)
    fields, problems, typed = forms.item_fields(
        session, form, separator=decimal_separator(request)
    )
    item = None
    if fields is not None:
        asked = None if forms.confirmed(session, form, fields) else []
        adding = deciding(session, typed, signed, lambda: items.add(session, fields))
        item, broken = _change_or_note(
            session, adding, problems, fields, typed, asked=asked
        )
        if broken == CLOSE:
            return _list_page(
                request, session, signed, values=form, similar=asked or ()
            )
    if item is None:
        return _list_page(request, session, signed, problems=problems, values=form)
    decided(session, typed, item_id=item.id)
    session.commit()
    return redirect(f"{ITEMS}/{item.id}", notice="added")


# Before the routes of one item, whose id would take "tracking".
@router.post(f"{ITEMS}/tracking")
def track_items(
    signed: AdminSignedIn,
    session: DbSession,
    listing: Listed,
    item: Annotated[list[int], Form()] = [],  # noqa: B006  FastAPI copies it.
    track: Annotated[str, Form()] = "",
) -> Response:
    """Set "track each opened package" on the items ticked, on the page
    shown, and come back to it as it was: the list's view comes in the
    form's address. Turned off, what is left on the open packages no
    longer followed is made loose (open_packages.unfollowing)."""
    back = listing.link()
    if TRACKING.get(track) is None:
        return not_found()
    if not item:
        return redirect(back, notice="tracking_none")
    done, _ = refusal(
        session,
        lambda: open_packages.unfollowing(
            session,
            signed.admin.id,
            now(),
            lambda: items.track_items(session, item, track == "on"),
            # Only turning it off can leave open packages not followed.
            item_ids=item if track == "off" else (),
        ),
        CHANGED,
    )
    if done is None:
        return redirect(back, notice="tracking_changed")
    changed, loose = done
    session.commit()
    # Ticked items set so already may still have had open packages made loose.
    if not changed and not loose:
        return redirect(back, notice="tracking_same")
    return redirect(back, notice=f"tracking_{track}", **loose_query(loose))


@router.get(f"{ITEMS}/{{item_id}}")
def item(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    item_id: int,
    asked: AskedView,
    undo: str = "",
    short: str = "",
) -> Response:
    found = session.get(Item, item_id)
    if found is None:
        return not_found()
    # A package just retired, offered back.
    back = undo_retire(session, ItemPackage, undo, f"{ITEMS}/{item_id}/packages")
    return item_page(
        request,
        session,
        signed,
        found,
        undo=back,
        asked=asked,
        short_to_set=short_end_to_set(session, found, whole(short, 1, INTEGER_MAX)),
    )


def _unit_since(
    session: Session, item: Item, form: Mapping[str, str], shown_free: bool | None
) -> Words | None:
    """The words of SINCE_SHOWN's rule when the item form, sent back for
    what was typed before its save could check (items.save), changes the
    unit fixed or freed since it was shown (`shown_free`): the page sent
    back says Reorder at's unit as it is now, so a number typed for the
    other is not saved in it unnoticed (inventory-tng-zhnd)."""
    if form.get("unit", item.unit) == item.unit:
        return None
    why = changes.unit_fixed(session, item)
    since = changes.since_shown(why, shown_free)
    if since is None:
        return None
    reason, rule = since
    log.info("unit fixed otherwise than shown", item_id=item.id, reason=reason)
    return RULES[rule]


def package_of_item(
    session: Session, item_id: int, package_id: int
) -> ItemPackage | None:
    """The package a path names, if it is of the item it names."""
    package = session.get(ItemPackage, package_id)
    return package if package is not None and package.item_id == item_id else None


def short_end_to_set(
    session: Session, item: Item, package_id: int | None
) -> ItemPackage | None:
    """The package, just brought back, if it is current and too short to
    use below a fraction on an item counted each: its box is outlined to
    be set whole (Ali, 2026-11-23, inventory-tng-fa5i). Read on each
    show, so a reload once it is set whole outlines nothing."""
    if package_id is None or not counted_whole(item.unit):
        return None
    package = package_of_item(session, item.id, package_id)
    if package is None or package.retired_at is not None:
        return None
    if not forms.short_has_fraction(package):
        return None
    log.debug("package short end to set", item_package_id=package.id)
    return package


@router.post(f"{ITEMS}/{{item_id}}")
def save_item(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    item_id: int,
    form: TextForm,
) -> Response:
    found = session.get(Item, item_id)
    if found is None:
        return not_found()
    renamed = None
    answer = form.get(RECORDED)
    seen = form_version(form.get("version", ""))
    # Changed since it was shown: said before what is wrong with what was
    # typed (inventory-tng-ryjv), and before it is read, so a number with
    # the other separator is counted refused only when said so. Not
    # locked: the save locks the places of its open packages first
    # (open_packages.unfollowing). A No saves nothing, and is answered
    # from a page drawn before a change too (_unit_declined), so checked
    # once it is.
    stale = stale_as_read(found, seen)
    if answer != "no" and stale:
        return item_page(request, session, signed, found, alert=RULES[CHANGED])
    fields, problems, typed = forms.item_fields(
        session, form, found, separator=decimal_separator(request)
    )
    shown_free = SHOWN_FREE.get(form.get(UNIT_FREE, ""))
    if answer == "no":
        if fields is not None:
            return _unit_declined(request, session, signed, found, form, fields.unit)
        if stale:
            return item_page(request, session, signed, found, alert=RULES[CHANGED])
    if fields is not None:
        recorded_in = form.get(RECORDED_IN) if answer == "yes" else None
        same = forms.same_name(session, found, form, fields, typed)
        asked = None if same else []
        loose = 0

        def saving() -> items.Renamed | None:
            nonlocal loose
            # The places first: the answers' reading rules lock the items
            # they read again FOR UPDATE, which a save at those places
            # holds after them (open_packages.unfollowing).
            renamed, loose = open_packages.unfollowing(
                session,
                signed.admin.id,
                now(),
                deciding(
                    session,
                    typed,
                    signed,
                    lambda: items.save(
                        session,
                        found,
                        fields,
                        seen=seen,
                        recorded_in=recorded_in,
                        shown_free=shown_free,
                    ),
                ),
                item_ids=() if fields.track_opened else [item_id],
            )
            return renamed

        renamed, broken = _change_or_note(
            session, saving, problems, fields, typed, item_id, asked=asked
        )
        if broken == CLOSE:
            return item_page(
                request,
                session,
                signed,
                found,
                values=form,
                form_sent_back=ItemForm.ITEM,
                similar=asked or (),
            )
        if broken in UNIT_SINCE_ALERTS:
            return item_page(
                request,
                session,
                signed,
                found,
                problems=problems,
                values=form,
                form_sent_back=ItemForm.ITEM,
                alert=RULES[broken],
            )
        if broken in ITEM_ALERTS:
            alert = RULES[broken]
            return item_page(request, session, signed, found, alert=alert)
        if broken == changes.UNIT_UNCONFIRMED and not problems:
            return item_page(
                request,
                session,
                signed,
                found,
                values=form,
                form_sent_back=ItemForm.ITEM,
                asking_unit=True,
            )
    if problems:
        return item_page(
            request,
            session,
            signed,
            found,
            problems=problems,
            values=form,
            form_sent_back=ItemForm.ITEM,
            alert=_unit_since(session, found, form, shown_free),
        )
    decided(session, typed, item_id=item_id)
    session.commit()
    said = loose_query(loose)
    if renamed is None:
        return redirect(f"{ITEMS}/{item_id}", notice="saved", **said)
    return redirect(
        f"{ITEMS}/{item_id}", notice="item_renamed", section="aliases", **said
    )


def _unit_declined(
    request: Request,
    session: Session,
    signed: SignedIn,
    item: Item,
    form: Mapping[str, str],
    unit: str,
) -> Response:
    """No to "Were the recorded amounts really in m?": nothing saved, the
    form shown again in its unit as it is, saying what to do instead; for
    a retired item, which can't be changed until it is brought back, only
    that the unit is unchanged, linking nothing (Ali, 2026-11-25)."""
    # Read once: a label revoked meanwhile never makes the page's count
    # differ from the note's.
    why, printed = fixed_by = unit_fixed_by(session, item)
    if why is None or not convertible(item.unit, unit):
        # Answered on a page drawn before the item changed, its labels
        # revoked since, or about a change that is not between lengths:
        # ask afresh.
        return item_page(
            request,
            session,
            signed,
            item,
            values=form,
            form_sent_back=ItemForm.ITEM,
            fixed_by=fixed_by,
        )
    log.info("unit change declined", item_id=item.id, reason=why)
    values = {**form, "unit": item.unit}
    example = queries.unit_change_example(session, item, unit, why)
    retired = item.retired_at is not None
    problems = {
        "unit": change_forms.unit_declined_problem(
            item.unit, unit, why, example, len(printed), retired
        )
    }
    return item_page(
        request,
        session,
        signed,
        item,
        problems=problems,
        values=values,
        form_sent_back=ItemForm.ITEM,
        unit_declined=None if retired else why,
        unit_declined_to=unit,
        unit_example=example,
        fixed_by=fixed_by,
    )


@router.post(f"{ITEMS}/{{item_id}}/retire")
def retire_item(session: DbSession, item_id: int) -> Response:
    found = session.get(Item, item_id)
    if found is None:
        return not_found()
    items.retire(session, found, now())
    session.commit()
    return redirect(ITEMS, notice="retired", undo=str(item_id))


@router.post(f"{ITEMS}/{{item_id}}/restore")
def restore_item(
    request: Request, signed: AdminSignedIn, session: DbSession, item_id: int
) -> Response:
    found = session.get(Item, item_id)
    if found is None:
        return not_found()
    # Its name and codes are its own still: unique, retired ones too.
    _, broken = refusal(
        session,
        lambda: items.restore(session, found),
        "item_category_current",
        item_id=item_id,
    )
    # Beside the name: the category list shows only current categories.
    if broken:
        problem = RULES[broken]
        return item_page(request, session, signed, found, problems={"name": problem})
    session.commit()
    return redirect(f"{ITEMS}/{item_id}", notice="restored")


@router.post(f"{ITEMS}/{{item_id}}/aliases")
def add_alias(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    item_id: int,
    form: TextForm,
    alias_name: Annotated[str, Form()] = "",
) -> Response:
    """Another name the item is found by, spelt as its name would be."""
    found = session.get(Item, item_id)
    if found is None:
        return not_found()
    typed = forms.typed_name(session, alias_name, form)
    name = typed.name
    problem = forms.item_name_problem(typed, item_id)
    if problem is None:
        alias, broken = refusal(
            session,
            deciding(
                session, typed, signed, lambda: items.add_alias(session, found, name)
            ),
            items.READ_ALIKE,
            "unique",
            items.ALIAS_IS_NAME,
            RETIRED,
            item_id=item_id,
        )
        if broken == RETIRED:
            return item_page(request, session, signed, found, alert=RULES[RETIRED])
        if alias is not None:
            decided(session, typed, item_alias_id=alias.id)
            session.commit()
            return redirect(
                f"{ITEMS}/{item_id}", notice="alias_added", section="aliases"
            )
        problem = (
            forms.read_alike(session, typed)
            if broken == items.READ_ALIKE
            else forms.alias_problem(session, found, typed)
        )
    problems = {"alias_name": problem}
    return item_page(
        request,
        session,
        signed,
        found,
        problems=problems,
        values=form,
        form_sent_back=ItemForm.ALIAS,
    )


@router.post(f"{ITEMS}/{{item_id}}/aliases/{{alias_id}}/remove")
def remove_alias(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    item_id: int,
    alias_id: int,
) -> Response:
    """An alias removed: its name is free again."""
    alias = session.get(ItemAlias, alias_id)
    if alias is None or alias.item_id != item_id:
        return not_found()
    return item_changed(
        request,
        session,
        signed,
        item_id,
        lambda: items.remove_alias(session, alias, now()),
        "alias_removed",
        section="aliases",
    )
