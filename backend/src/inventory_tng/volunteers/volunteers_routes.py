"""Volunteers: the names the scan page offers (docs/decisions/0004). One who
can hold stock has a custody location of their own, named for them. A
duplicate is merged into the volunteer it duplicates: it is retired, and the
ledger keeps its rows, which readers follow forward. The rules are
volunteers/volunteers.py's; this page says them in words. The list is drawn
by volunteers_list_page.py."""

from collections.abc import Mapping
from typing import Annotated, Final

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from sqlalchemy.orm import Session

from inventory_tng.admins.guards import AdminSignedIn, SignedIn
from inventory_tng.core.db.errors import attempt
from inventory_tng.core.db.locking import stale_as_read
from inventory_tng.core.db.sessions import DbSession
from inventory_tng.core.phrases import Words, gettext, lazy_gettext
from inventory_tng.models.volunteers import Volunteer
from inventory_tng.volunteers import queries, volunteers
from inventory_tng.volunteers.forms import (
    PICK_INTO,
    STILL_HOLD,
    TAKEN,
    merging,
    volunteer_problems,
)
from inventory_tng.volunteers.paths import VOLUNTEERS
from inventory_tng.volunteers.volunteers_list_page import Listed, list_page
from inventory_tng.web.admin_pages import admin_page, now, retirement, undo_retire
from inventory_tng.web.form_problems import Problem
from inventory_tng.web.forms import ALERTS, CHANGED, RULES, form_version, rule_words
from inventory_tng.web.navigation import SECTION_VOLUNTEERS
from inventory_tng.web.pages import add_notices, not_found, redirect

router = APIRouter(include_in_schema=False)

MERGED: Final = lazy_gettext("Merged. Their past records now count as the other's.")
CUSTODY_ON: Final = lazy_gettext("They can hold stock now.")
CUSTODY_OFF: Final = lazy_gettext("They no longer hold stock.")
add_notices(
    {
        "volunteer_merged": MERGED,
        "custody_on": CUSTODY_ON,
        "custody_off": CUSTODY_OFF,
    }
)


def merge_title(name: str, into: str) -> str:
    return gettext("Merge %(name)s into %(into)s?", name=name, into=into)


def _volunteer_page(
    request: Request,
    session: Session,
    signed: SignedIn,
    volunteer: Volunteer,
    *,
    problems: Mapping[str, Words] | None = None,
    values: Mapping[str, str] | None = None,
    alert: Words | None = None,
) -> HTMLResponse:
    others = queries.current_others(session, volunteer.id)
    merged_into = (
        session.get(Volunteer, volunteer.merged_into_id)
        if volunteer.merged_into_id
        else None
    )
    return admin_page(
        request,
        signed,
        "volunteers/volunteer.html",
        {
            "title": volunteer.name,
            "here": f"{VOLUNTEERS}/{volunteer.id}",
            "back_link": (VOLUNTEERS, SECTION_VOLUNTEERS),
            "volunteer": volunteer,
            **retirement(session, volunteer),
            "custody": volunteers.custody(session, volunteer.id),
            "merged_into": merged_into,
            "others": others,
            "problems": problems,
            "values": values,
            "alert": alert,
        },
    )


def _refused(
    request: Request,
    session: Session,
    signed: SignedIn,
    volunteer: Volunteer,
    problem: Words,
) -> HTMLResponse:
    """Their page again, saying why that was not done."""
    return _volunteer_page(
        request, session, signed, volunteer, problems={"volunteer": problem}
    )


@router.get(VOLUNTEERS)
def list_volunteers(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    listing: Listed,
    undo: str = "",
) -> Response:
    back = undo_retire(session, Volunteer, undo, VOLUNTEERS)
    return list_page(request, session, signed, listing=listing, undo=back)


@router.get(f"{VOLUNTEERS}/suggest")
def suggest_volunteers(session: DbSession, listing: Listed) -> JSONResponse:
    """What the search box offers as one types (_listing.html)."""
    offered = listing.suggest(session)
    return JSONResponse(offered, headers={"Cache-Control": "no-store"})


@router.post(VOLUNTEERS)
def add_volunteer(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    listing: Listed,
    name: Annotated[str, Form()] = "",
    email: Annotated[str, Form()] = "",
) -> Response:
    name, email = name.strip(), email.strip()
    problems = volunteer_problems(name, email)
    volunteer, broken = None, None
    if not problems:
        volunteer, broken = attempt(
            session, lambda: volunteers.add(session, name, email or None)
        )
    if broken:
        problems["name"] = rule_words(broken, TAKEN)
    if volunteer is None:
        values = {"name": name, "email": email}
        return list_page(
            request, session, signed, listing=listing, problems=problems, values=values
        )
    session.commit()
    return redirect(f"{VOLUNTEERS}/{volunteer.id}", notice="added")


@router.get(f"{VOLUNTEERS}/{{volunteer_id}}")
def volunteer(
    request: Request, signed: AdminSignedIn, session: DbSession, volunteer_id: int
) -> Response:
    found = session.get(Volunteer, volunteer_id)
    if found is None:
        return not_found()
    return _volunteer_page(request, session, signed, found)


@router.post(f"{VOLUNTEERS}/{{volunteer_id}}")
def save_volunteer(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    volunteer_id: int,
    name: Annotated[str, Form()] = "",
    email: Annotated[str, Form()] = "",
    version: Annotated[str, Form()] = "",
) -> Response:
    found = session.get(Volunteer, volunteer_id)
    if found is None:
        return not_found()
    seen = form_version(version)
    # Changed since it was shown: said before what is wrong with what was
    # typed (inventory-tng-ryjv). Not locked: the save locks their custody
    # location first (volunteers._lock).
    if stale_as_read(found, seen):
        return _volunteer_page(request, session, signed, found, alert=RULES[CHANGED])
    name, email = name.strip(), email.strip()
    problems = volunteer_problems(name, email)
    if not problems:
        _, broken = attempt(
            session,
            lambda: volunteers.save(session, found, name, email or None, seen=seen),
            volunteer_id=volunteer_id,
        )
        if broken in ALERTS:
            alert = RULES[broken]
            return _volunteer_page(request, session, signed, found, alert=alert)
        if broken:
            problems["name"] = rule_words(broken, TAKEN)
    if problems:
        values = {"name": name, "email": email, "version": version}
        return _volunteer_page(
            request, session, signed, found, problems=problems, values=values
        )
    session.commit()
    return redirect(f"{VOLUNTEERS}/{volunteer_id}", notice="saved")


@router.post(f"{VOLUNTEERS}/{{volunteer_id}}/custody")
def hold_stock(
    request: Request, signed: AdminSignedIn, session: DbSession, volunteer_id: int
) -> Response:
    found = session.get(Volunteer, volunteer_id)
    # A retired volunteer holds nothing.
    if found is None or found.retired_at is not None:
        return not_found()
    _, broken = attempt(
        session,
        lambda: volunteers.hold_stock(session, found),
        volunteer_id=volunteer_id,
    )
    if broken:
        return _refused(request, session, signed, found, rule_words(broken, TAKEN))
    session.commit()
    return redirect(
        f"{VOLUNTEERS}/{volunteer_id}", notice="custody_on", section="holding"
    )


@router.post(f"{VOLUNTEERS}/{{volunteer_id}}/custody/end")
def stop_holding_stock(
    request: Request, signed: AdminSignedIn, session: DbSession, volunteer_id: int
) -> Response:
    found = session.get(Volunteer, volunteer_id)
    if found is None:
        return not_found()
    _, broken = attempt(
        session,
        lambda: volunteers.stop_holding_stock(session, found, now()),
        volunteer_id=volunteer_id,
    )
    if broken:
        # location_holds_stock: the one rule ending custody can break.
        problem = STILL_HOLD
        return _refused(request, session, signed, found, problem)
    session.commit()
    return redirect(
        f"{VOLUNTEERS}/{volunteer_id}", notice="custody_off", section="holding"
    )


@router.post(f"{VOLUNTEERS}/{{volunteer_id}}/retire")
def retire_volunteer(
    request: Request, signed: AdminSignedIn, session: DbSession, volunteer_id: int
) -> Response:
    found = session.get(Volunteer, volunteer_id)
    if found is None:
        return not_found()
    _, broken = attempt(
        session,
        lambda: volunteers.retire(session, found, now()),
        volunteer_id=volunteer_id,
    )
    if broken:
        return _refused(request, session, signed, found, rule_words(broken, TAKEN))
    session.commit()
    return redirect(VOLUNTEERS, notice="retired", undo=str(volunteer_id))


@router.get(f"{VOLUNTEERS}/{{volunteer_id}}/merge")
def confirm_merge(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    volunteer_id: int,
    into_id: str = "",
) -> Response:
    """Merging can't be undone as such: say what it does first."""
    found, into = merging(session, volunteer_id, into_id)
    if found is None:
        return not_found()
    if into is None:
        return _refused(
            request, session, signed, found, Problem(PICK_INTO, "not_chosen")
        )
    return admin_page(
        request,
        signed,
        "volunteers/volunteer_merge.html",
        {
            "title": merge_title(found.name, into.name),
            "here": f"{VOLUNTEERS}/{volunteer_id}/merge",
            "keep": f"{VOLUNTEERS}/{volunteer_id}",
            "volunteer": found,
            "into": into,
        },
    )


@router.post(f"{VOLUNTEERS}/{{volunteer_id}}/merge")
def merge_volunteer(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    volunteer_id: int,
    into_id: Annotated[str, Form()] = "",
) -> Response:
    """This one is a duplicate of `into_id`: retired, pointing at it."""
    found, into = merging(session, volunteer_id, into_id)
    if found is None:
        return not_found()
    if into is None:
        return _refused(
            request, session, signed, found, Problem(PICK_INTO, "not_chosen")
        )
    _, broken = attempt(
        session,
        lambda: volunteers.merge(session, found, into.id, now()),
        volunteer_id=volunteer_id,
        into_volunteer_id=into.id,
    )
    if broken:
        return _refused(request, session, signed, found, rule_words(broken, TAKEN))
    session.commit()
    return redirect(f"{VOLUNTEERS}/{volunteer_id}", notice="volunteer_merged")


@router.post(f"{VOLUNTEERS}/{{volunteer_id}}/restore")
def restore_volunteer(
    request: Request, signed: AdminSignedIn, session: DbSession, volunteer_id: int
) -> Response:
    found = session.get(Volunteer, volunteer_id)
    if found is None:
        return not_found()
    _, broken = attempt(
        session, lambda: volunteers.restore(session, found), volunteer_id=volunteer_id
    )
    if broken:
        return _refused(request, session, signed, found, rule_words(broken, TAKEN))
    session.commit()
    return redirect(f"{VOLUNTEERS}/{volunteer_id}", notice="restored")
