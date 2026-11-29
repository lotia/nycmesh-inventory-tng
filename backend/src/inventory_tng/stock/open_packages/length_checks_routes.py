"""Checks of what an open package really has (docs/decisions/0020,
2026-11-12): raised by a volunteer's report of what is on it now, or by a
save that took it below zero. "Needs your action" on the home page leads
here, for one item or all. Set to N writes a count of the open package,
under the administrator's name, of the difference between N and what it
showed then (at the report, or on the page, with any count or adjustment
of it since), so a cut since stays; Leave it clears the check
(inventory-tng-b1z)."""

import uuid
from collections.abc import Collection, Sequence
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Final, Literal, NamedTuple, Unpack

import structlog
from babel.support import LazyProxy
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import Response
from opentelemetry import metrics
from sqlalchemy import ColumnElement, and_, or_
from sqlalchemy.orm import Session

from inventory_tng.admins.guards import AdminSignedIn, SignedIn
from inventory_tng.core.db.errors import RuleBroken, attempt
from inventory_tng.core.db.once_committed import once_committed
from inventory_tng.core.db.sessions import DbSession
from inventory_tng.core.local_time import site_zone
from inventory_tng.core.phrases import Separator, Words, lazy, lazy_gettext
from inventory_tng.core.refusals import Fields, refusals
from inventory_tng.models.base import INTEGER_MAX, whole
from inventory_tng.models.catalogue import Item
from inventory_tng.models.stock import OpenPackage
from inventory_tng.stock import forms, ledger, moments, queries  # forms: stock/forms.py
from inventory_tng.stock.counts import counts
from inventory_tng.stock.forms import TICK_OPEN_PACKAGES
from inventory_tng.stock.only_item import OnlyItem, of_only, query
from inventory_tng.stock.open_packages import open_packages, over_recorded
from inventory_tng.stock.open_packages.listing import BY_PACKAGE, BY_SHOWS, OLDEST_FIRST
from inventory_tng.stock.paths import LENGTHS, STOCK
from inventory_tng.stock.waiting import Kind
from inventory_tng.web.admin_pages import admin_page, now
from inventory_tng.web.decimal_separator import decimal_separator
from inventory_tng.web.forms import (
    THOUSANDS,
    OtherSeparator,
    Unreadable,
    other_separator,
    read_amount,
    read_decimal,
    use_separator,
)
from inventory_tng.web.listing import AskedView, Sorting, View, arranged
from inventory_tng.web.navigation import SECTION_STOCK
from inventory_tng.web.pages import add_notices, not_found, redirect

log = structlog.get_logger(__name__)


@refusals(
    log,
    metrics.get_meter(__name__).create_counter(
        "inventory.open_packages.length_checks.refused",
        unit="{check}",
        description="Lengths set on Length checks refused, nothing set, by "
        "reason: not a length, or the form not saying what it showed",
    ),
)
def set_refused(
    event: str,
    *,
    reason: Literal["not_a_length", "not_as_shown"],
    **fields: Unpack[Fields],
) -> None: ...


router = APIRouter(include_in_schema=False)

LENGTH_SET: Final = lazy_gettext(
    "Set: a count of each writes the difference from what it showed then; "
    "cuts since stay."
)
LENGTH_LEFT: Final = lazy_gettext("Left as it shows.")
LENGTH_UNCHANGED: Final = lazy_gettext(
    "Nothing changed: it was checked meanwhile, or its place can't be counted. "
    "Look again."
)
LENGTH_BAD: Final = lazy_gettext("Type what is on it: a number, 0 or more.")
LENGTH_RELOAD: Final = lazy_gettext(
    "This page is from before the last change to how lengths are set: load it "
    "again, then set it."
)
LENGTH_NONE_SAID: Final = lazy_gettext(
    "Nobody said what is on those: type what is on each, and set it on its own."
)
add_notices(
    {
        "length_set": LENGTH_SET,
        "length_left": LENGTH_LEFT,
        "length_none": TICK_OPEN_PACKAGES,
        "length_unchanged": LENGTH_UNCHANGED,
        "length_bad": LENGTH_BAD,
        "length_reload": LENGTH_RELOAD,
        "length_none_said": LENGTH_NONE_SAID,
        # A length typed with the other decimal separator than the page's,
        # the page's named (web/forms.refused_words).
        "length_use_point": lazy(use_separator, "."),
        "length_use_comma": lazy(use_separator, ","),
        "length_thousands": THOUSANDS,
    }
)


# The notice for each other decimal separator than the page's a length
# was refused for (web/forms.other_separator).
_OTHER_SEPARATOR_NOTICES: Final[dict[OtherSeparator, str]] = {
    "thousands": "length_thousands",
    "comma": "length_use_point",
    "point": "length_use_comma",
}


def length_refused(typed: str, separator: Separator) -> str:
    """The notice a length typed in a box whose decimal separator is
    `separator` is refused with: the separator to use, if it was typed with
    the other, or thousands without one; else what to type."""
    refused = read_decimal(typed.strip(), separator)
    which = (
        other_separator(refused, separator) if isinstance(refused, Unreadable) else None
    )
    return "length_bad" if which is None else _OTHER_SEPARATOR_NOTICES[which]


# Worded for lengths and pieces alike: an open box of connectors is
# followed as a spool is (Ali, 2026-11-23, inventory-tng-uwi3).
LENGTHS_TITLE: Final = lazy_gettext("Amounts to check")

# Waiting for a check, not closed: reported by a volunteer, or gone below
# zero.
OPEN: Final = OpenPackage.closed_at.is_(None)
REPORTED: Final = OpenPackage.length_reported_at.is_not(None)
BELOW: Final = OpenPackage.below_zero_at.is_not(None)
# Gone below zero and reported used up: the confirm page shows its
# shortfall already (used_up_routes.py).
BELOW_ONLY: Final = (BELOW, ~REPORTED, OpenPackage.reported_at.is_(None))
CHECKED: Final = (or_(REPORTED, and_(*BELOW_ONLY)), OPEN)


# The kinds "Needs your action" shows, each with its own page: a package a
# volunteer reported is under the first, whether or not it went below zero
# too.
KINDS: Final = (
    Kind(
        lazy_gettext("Shows the wrong amount"),
        f"{LENGTHS}/reported",
        (REPORTED, OPEN),
    ),
    Kind(
        lazy_gettext("Went below zero"),
        f"{LENGTHS}/below-zero",
        (*BELOW_ONLY, OPEN),
    ),
)

# Cuts shown beside each, newest first.
RECENT: Final = 5


# A cut's transaction kind (models.stock.TRANSACTION_KINDS), in words, where no
# volunteer made it: the kind of save that took some of an open package. Not
# "loosen", which has no words to show (Ali, 2026-11-24, inventory-tng-j89e):
# queries.recent_cuts leaves it out.
CUT_KINDS: Final = {
    # Translators: a kind of save, a noun.
    "move": lazy_gettext("move"),
    # Translators: a kind of save, a noun.
    "receipt": lazy_gettext("receipt"),
    # Translators: a kind of save, a noun.
    "install": lazy_gettext("install"),
    # Translators: a kind of save, a noun.
    "count": lazy_gettext("count"),
    # Translators: a kind of save, a noun.
    "adjustment": lazy_gettext("adjustment"),
    # Translators: a kind of save, a noun.
    "open": lazy_gettext("open"),
    # Translators: a kind of save, a noun.
    "report": lazy_gettext("report"),
}


class Cut(NamedTuple):
    at: datetime
    quantity: Decimal
    # The unit it was recorded in.
    unit: str
    kind: str
    volunteer: str | None

    @property
    def by(self) -> Words:
        """Who made it, or, made by no volunteer, its kind in words."""
        return self.volunteer or CUT_KINDS[self.kind]


class Checked(NamedTuple):
    """An open package to check, as the page shows it, and what the
    administrator sees of its check (open_packages.check_seen)."""

    shown: open_packages.Shown
    # Who said what is really on it, if a volunteer did.
    reported_by: str | None
    cuts: list[Cut]
    seen: str


def recent_cuts(session: Session, open_ids: Collection[int]) -> dict[int, list[Cut]]:
    """What was last taken from each of these open packages, newest first,
    RECENT of each, a count's or an adjustment's too, named by its kind,
    never a move of it whole: one query, however many."""
    cuts: dict[int, list[Cut]] = {open_id: [] for open_id in open_ids}
    if not cuts:
        return cuts
    for open_id, _, *cut in queries.recent_cuts(session, list(cuts), RECENT):
        cuts[open_id].append(Cut(*cut))
    return cuts


# How those to check (open_packages.Shown) sort: as they always have, as
# open_packages.shown() lists them, the first reported used up, then the
# first opened; or by a heading (Ali, 2026-11-15, inventory-tng-qwb).
SORTING: Final = Sorting(
    "waiting",
    {
        "waiting": OLDEST_FIRST,
        "package": BY_PACKAGE,
        "shows": BY_SHOWS,
    },
)


def _checks_page(
    request: Request,
    signed: SignedIn,
    session: Session,
    only: Item | None,
    title: LazyProxy,
    where: Sequence[ColumnElement[bool]],
    view: View,
) -> Response:
    # Read first: a count or adjustment since is added to what the page
    # showed when it is set (_set).
    moment = queries.latest_transaction_id(session)
    found, view = arranged(open_packages.shown(session, *of_only(where, only)), view)
    # Only the page's own cuts and reporters.
    cuts = recent_cuts(session, [each.row.id for each in found])
    reporters = {each.row.length_reported_by_volunteer_id for each in found}
    volunteers: dict[int | None, str] = {
        volunteer.id: volunteer.name
        for volunteer in queries.volunteers_with_ids(session, reporters)
    }
    checked = [
        Checked(
            each,
            volunteers.get(each.row.length_reported_by_volunteer_id),
            cuts[each.row.id],
            open_packages.check_seen(each.row, each.unit),
        )
        for each in found
    ]
    log.debug("length checks listed", found=view.found, sort=view.by, page=view.page)
    return admin_page(
        request,
        signed,
        "stock/length_checks.html",
        {
            "title": title,
            "here": LENGTHS,
            "all_path": request.url.path,
            "back_link": (STOCK, SECTION_STOCK),
            "only": only,
            "checked": checked,
            "view": view,
            "moment": moment,
            "zone": site_zone(session),
        },
    )


def _view(request: Request, only: OnlyItem, asked: AskedView) -> View:
    """The list's item, sort, page size and page, as its query string
    asks: the page's, and each answer's, which comes back to it so
    (_back)."""
    return View.read(request.url.path, SORTING, asked, kept=query(only))


Viewed = Annotated[View, Depends(_view)]


@router.get(LENGTHS)
def length_checks_page(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    only: OnlyItem,
    view: Viewed,
) -> Response:
    """All those to check, or only one item's."""
    return _checks_page(request, signed, session, only, LENGTHS_TITLE, CHECKED, view)


@router.get(f"{LENGTHS}/{{which}}")
def kind_page(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    only: OnlyItem,
    which: str,
    view: Viewed,
) -> Response:
    """One kind's, as "Needs your action" links to it."""
    kind = next((each for each in KINDS if each.path == f"{LENGTHS}/{which}"), None)
    if kind is None:
        return not_found()
    return _checks_page(request, signed, session, only, kind.title, kind.where, view)


def _set(
    session: Session, admin_id: int, answer: Answer, places: Collection[int]
) -> bool:
    """A count of the open package by the difference between what it really
    had and what it showed then (docs/decisions/0020, amended by
    inventory-tng-b1z), so a cut since stays as saved: then is the report,
    for the figure a volunteer said, else the page (set_one). Under a key of
    its check, so sending it twice writes it once, and the check settled:
    both, if the check is still as `seen` and the package still at one of
    `places`, locked already; else neither. A count of it puts right the
    end of one recorded more than moved it is in there (over_recorded.counted).
    Whether it was set; one left below zero is asked about again."""
    open_id, seen, left, showed, as_of = answer
    # A Set's, never a Leave's.
    assert left is not None
    row = session.get_one(OpenPackage, open_id)
    key = uuid.uuid5(row.key, f"length {seen}")

    def both() -> None:
        if not open_packages.settle_check(session, open_id, seen, how="set"):
            raise RuleBroken("length_unchanged")
        # Moved since its place was locked: its place is not, so nothing
        # more is locked holding it (stock/ledger.py's lock order).
        if row.location_id not in places:
            raise RuleBroken("length_unchanged")
        # Read holding its place: a count or adjustment of it meanwhile is
        # in, never taken off twice.
        then = (
            moments.left_at(session, open_id, as_of)
            if showed is None
            else showed + moments.corrected_since(session, open_id, as_of)
        )
        counted = counts.count_open_package(session, key, admin_id, row, left, then)
        if counted is None:
            return
        over_recorded.counted(
            session,
            admin_id,
            row.location_id,
            answer.moved_by,
            counted.written,
            [(row.item_id, ledger.Form(open_package_id=open_id))],
        )
        open_packages.left_below_zero(session, row, counted.shows, now())

    return attempt(session, both, open_package_id=open_id)[1] is None


def _back(view: View, sent: str) -> View:
    """The page an answer came from, to go back to, this one or a kind's
    (`sent`), as it was: its item, sort, page size and page."""
    return replace(
        view, here=sent if sent in {kind.path for kind in KINDS} else LENGTHS
    )


class Answer(NamedTuple):
    """What to do with a check: set it to a length, or leave it (no
    length); what was seen of it; and, for a Set, what it is set against:
    what the package showed at the ledger transaction `as_of`, its report's
    (moments.left_at), or, from the page's own form (set_one), what the page
    showed, `showed`, read just after `as_of`, the page's moment."""

    open_id: int
    seen: str
    left: Decimal | None = None
    showed: Decimal | None = None
    as_of: int = 0

    @property
    def moved_by(self) -> int:
        """The moment a move must be by to come before a Set: a report is
        as of its own batch, which may be the one that recorded the move,
        so only a move before that batch came before it."""
        return self.as_of if self.showed is not None else self.as_of - 1


def _answer(
    session: Session,
    signed: SignedIn,
    answers: Sequence[Answer],
    back: View,
    *,
    unsaid: int = 0,
) -> Response:
    """Set or leave each of `answers` still as seen, and say so. Their
    places locked first, by id, as saves take places: only here, never as
    the page is shown. Then their items and them, each by id across them
    all (ledger.hold_across), and the checks of recorded more than moved a
    Set may settle (over_recorded.hold_waiting), so each answer takes only
    rows already held (inventory-tng-q0t5)."""
    open_ids = [each.open_id for each in answers]
    places = queries.places_of_open(session, open_ids)
    ledger.lock_places(session, places)
    items = ledger.hold_across(session, open_ids=open_ids)
    if setting := [each.moved_by for each in answers if each.left is not None]:
        over_recorded.hold_waiting(session, places, max(setting), items)
    set_, left_ = 0, 0
    for each in sorted(answers):
        if each.left is None:
            left_ += open_packages.settle_check(
                session, each.open_id, each.seen, how="left"
            )
        else:
            set_ += _set(session, signed.admin.id, each, places)
    once_committed(
        session,
        log.info,
        "length checks answered",
        set=set_,
        left=left_,
        admin_id=signed.admin.id,
    )
    session.commit()
    if set_:
        notice = "length_set"
    elif left_:
        notice = "length_left"
    elif unsaid:
        notice = "length_none_said"
    else:
        notice = "length_unchanged"
    return redirect(back.link(), notice=notice)


@router.post(f"{LENGTHS}/{{open_id}}/set")
def set_one(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    open_id: int,
    view: Viewed,
    left: Annotated[str, Form()] = "",
    seen: Annotated[str, Form()] = "",
    showed: Annotated[str, Form()] = "",
    as_of: Annotated[str, Form()] = "",
    page: Annotated[str, Form()] = "",
) -> Response:
    """Set one to what is typed."""
    row = session.get(OpenPackage, open_id)
    if row is None:
        return not_found()
    back = _back(view, page)
    separator = decimal_separator(request)
    length = forms.length(session, row.item_id, left, separator=separator)
    if not isinstance(length, Decimal):
        set_refused("length not set", reason="not_a_length", open_package_id=open_id)
        return redirect(back.link(), notice=length_refused(left, separator))
    # The volunteer's figure, as the box is filled, is set against what it
    # showed at the report; any other, against what the page showed.
    if row.length_reported_in_id is not None and length == row.length_reported:
        answer = Answer(open_id, seen, length, as_of=row.length_reported_in_id)
    else:
        shown, moment = read_amount(showed), whole(as_of, 0, INTEGER_MAX)
        if shown is None or moment is None:
            set_refused(
                "length not set: the form said not what it showed",
                reason="not_as_shown",
                open_package_id=open_id,
            )
            return redirect(back.link(), notice="length_reload")
        answer = Answer(open_id, seen, length, shown, moment)
    return _answer(session, signed, [answer], back)


@router.post(f"{LENGTHS}/{{open_id}}/leave")
def leave_one(
    signed: AdminSignedIn,
    session: DbSession,
    open_id: int,
    view: Viewed,
    seen: Annotated[str, Form()] = "",
    page: Annotated[str, Form()] = "",
) -> Response:
    """Leave one as it shows."""
    if session.get(OpenPackage, open_id) is None:
        return not_found()
    answer = [Answer(open_id, seen)]
    return _answer(session, signed, answer, _back(view, page))


@router.post(LENGTHS)
def answer_ticked(
    signed: AdminSignedIn,
    session: DbSession,
    view: Viewed,
    open_package: Annotated[list[str], Form()] = [],  # noqa: B006  FastAPI copies it.
    do: Annotated[str, Form()] = "",
    page: Annotated[str, Form()] = "",
) -> Response:
    """Set each ticked to what its volunteer reported, against what it
    showed at the report, or leave each. A box sends its package's id and
    what was seen of its check, "id seen"."""
    if do not in ("set", "leave"):
        return not_found()
    ticked = forms.ticked(open_package)
    back = _back(view, page)
    if not ticked:
        return redirect(back.link(), notice="length_none")
    rows = queries.open_with_ids(session, list(ticked), *CHECKED)
    answers: list[Answer] = []
    unsaid = 0
    for row in rows:
        seen = ticked[row.id]
        if do == "leave":
            answers.append(Answer(row.id, seen))
        elif row.length_reported is not None:
            # Against what it showed at the report.
            assert row.length_reported_in_id is not None  # Reported with it.
            report = row.length_reported_in_id
            answers.append(Answer(row.id, seen, row.length_reported, as_of=report))
        else:
            unsaid += 1
    return _answer(session, signed, answers, back, unsaid=unsaid)
