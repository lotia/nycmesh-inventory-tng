"""Administrators (docs/decisions/0012): the list and what changed lately,
inviting one, resetting one's sign-in with a link, retiring, and bringing
back. Each asks for a code typed within the sign-in settings'
account_change_minutes (guards.ConfirmedAccountChange), and is recorded
for every administrator to see, and mailed to those who asked
(activity.py). Opening the list marks its changes seen.

A link is shown once, to pass on however the administrator likes; only its
hash is kept. Whoever it is for is told by mail, if they gave an address,
and an invite's or a bring-back's maker may mail them the link itself from
its page (models.admins.MAILABLE), when the server can send mail.
"""

from collections.abc import Mapping
from typing import Annotated, Final

import structlog
from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, Response
from sqlalchemy.orm import Session

from inventory_tng.admins import accounts, activity, queries
from inventory_tng.admins.forms import OWN_RESET, OWN_RETIRE, TAKEN, invite_problems
from inventory_tng.admins.guards import (
    ACCOUNT_CHANGE,
    MAIL_LINK,
    AdminSignedIn,
    ConfirmedAccountChange,
    ConfirmedLinkMail,
    SignedIn,
    changed,
    code_field,
)
from inventory_tng.admins.paths import ADMINS, PASSWORD
from inventory_tng.core.db.errors import attempt
from inventory_tng.core.db.sessions import DbSession
from inventory_tng.core.local_time import site_zone
from inventory_tng.core.mail import MailOn, Notify, can_send_mail
from inventory_tng.core.phrases import Words, gettext, lazy_gettext
from inventory_tng.models.admins import Admin, MadeByAdminKind
from inventory_tng.web.admin_pages import admin_page, now, retirement, site_link
from inventory_tng.web.forms import rule_words
from inventory_tng.web.listing import AskedView, Sort, Sorting, View, arranged
from inventory_tng.web.navigation import SECTION_ADMINS
from inventory_tng.web.pages import add_notices, not_found, redirect
from inventory_tng.web.qr_codes import qr_svg
from inventory_tng.web.single_use_forms import SingleUseKey, sent_before

log = structlog.get_logger(__name__)

router = APIRouter(include_in_schema=False)

ADMIN_RETIRED: Final = lazy_gettext(
    "Retired: they can no longer sign in, and their password, authenticators "
    "and recovery codes are removed."
)
add_notices({"admin_retired": ADMIN_RETIRED})
LINK_FINISHED: Final = lazy_gettext(
    "That link wasn't mailed: it was used, replaced or ran out. Make another "
    "here if they still need one."
)


def link_title(username: str) -> str:
    return gettext("A link for %(username)s", username=username)


def reset_title(username: str) -> str:
    return gettext("Reset %(username)s's sign-in?", username=username)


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


def _list_page(
    request: Request,
    session: Session,
    signed: SignedIn,
    *,
    view: View | None = None,
    problems: Mapping[str, Words] | None = None,
    values: Mapping[str, str] | None = None,
    changes: list[activity.Shown] | None = None,
) -> HTMLResponse:
    admins = queries.admins_by_username(session)
    with_totp = accounts.admins_using_totp(session)
    rows, view = arranged(
        ((a, a.id in with_totp) for a in admins if a.retired_at is None),
        view or View.read(ADMINS, SORTING),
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


def _admin_page(
    request: Request,
    session: Session,
    signed: SignedIn,
    other: Admin,
    problem: Words | None = None,
) -> HTMLResponse:
    return admin_page(
        request,
        signed,
        "admins/admin.html",
        {
            "title": other.username,
            "here": f"{ADMINS}/{other.id}",
            "back_link": (ADMINS, SECTION_ADMINS),
            "other": other,
            **retirement(session, other),
            "uses_totp": accounts.uses_totp(session, other.id),
            "has_password": accounts.has_password(session, other.id),
            "themselves": other.id == signed.admin.id,
            **code_field(signed, ACCOUNT_CHANGE),
            "problems": {"admin": problem} if problem else None,
        },
    )


def _link_page(
    request: Request,
    session: Session,
    signed: SignedIn,
    other: Admin,
    token: str,
    kind: MadeByAdminKind,
    *,
    brought_back: bool = False,
    mailed: bool = False,
) -> HTMLResponse:
    """The link made, to pass on; Mail it, if its maker may mail it
    (accounts.mailable_link_id), it has not been mailed, the server can
    send mail and they have an address."""
    link = site_link(request, PASSWORD, token=token)
    offered = not mailed and can_send_mail(request) and other.email is not None
    mail_id = (
        accounts.mailable_link_id(session, token, signed.admin.id) if offered else None
    )
    their_page = f"{ADMINS}/{other.id}"
    return admin_page(
        request,
        signed,
        "admins/link_made.html",
        {
            "title": link_title(other.username),
            "back_link": (ADMINS, SECTION_ADMINS),
            "other": other,
            "link": link,
            "qr": qr_svg(link),
            "kind": kind,
            "brought_back": brought_back,
            "mailed": mailed,
            "mail_to": None
            if mail_id is None
            else f"{their_page}/links/{mail_id}/mail",
            # Where a form sent again goes back to: this page has no address.
            "their_page": their_page,
            "token": token,
            **code_field(signed, MAIL_LINK),
        },
    )


def _refused(
    request: Request,
    session: Session,
    signed: SignedIn,
    refused: accounts.AdminRefused,
    own: Words,
) -> Response:
    """Not found, or their own page saying `own` (as they acted on
    themselves)."""
    if refused.reason == "not_found":
        return not_found()
    return _admin_page(request, session, signed, signed.admin, own)


@router.get(ADMINS)
def admins(
    request: Request,
    signed: AdminSignedIn,
    session: DbSession,
    asked: AskedView,
) -> Response:
    view = View.read(ADMINS, SORTING, asked)
    # The newest, and every older one not yet seen, so none is marked
    # seen unshown.
    changes = activity.recent(session, unseen_by=signed.admin.id)
    if changes:
        # Seen up to the newest shown, so every admin page stops counting
        # them, and one committed since is still counted.
        activity.mark_seen(session, signed.admin.id, changes[0].id)
        session.commit()
    return _list_page(request, session, signed, view=view, changes=changes)


@router.post(ADMINS)
def invite(
    request: Request,
    signed: ConfirmedAccountChange,
    session: DbSession,
    notify: Notify,
    username: Annotated[str, Form()] = "",
    email: Annotated[str, Form()] = "",
    single_use: SingleUseKey = "",
) -> Response:
    username, email = username.strip(), email.strip()
    problems = invite_problems(username, email)
    invited: list[tuple[Admin, str]] = []

    def make() -> None:
        invited.append(
            accounts.invite(session, username, email, signed.admin.id, now(), notify)
        )

    if not problems and (
        again := sent_before(request, session, signed, single_use, "link", ADMINS)
    ):
        return again
    try:
        if not problems and (
            broken := attempt(session, make, by_admin_id=signed.admin.id)[1]
        ):
            problems["username"] = rule_words(broken, TAKEN)
    except accounts.AdminRefused:
        return not_found()
    if problems:
        values = {"username": username, "email": email}
        return _list_page(request, session, signed, problems=problems, values=values)
    other, token = invited[0]
    changed(signed, session)
    return _link_page(request, session, signed, other, token, "invite")


@router.get(f"{ADMINS}/{{admin_id}}")
def admin(
    request: Request, signed: AdminSignedIn, session: DbSession, admin_id: int
) -> Response:
    other = session.get(Admin, admin_id)
    if other is None:
        return not_found()
    return _admin_page(request, session, signed, other)


@router.get(f"{ADMINS}/{{admin_id}}/reset")
def confirm_reset(
    request: Request, signed: AdminSignedIn, session: DbSession, admin_id: int
) -> Response:
    """Resetting can't be undone and signs them out at once: say so first."""
    other = session.get(Admin, admin_id)
    if other is None or other.retired_at is not None:
        return not_found()
    if other.id == signed.admin.id:
        return _admin_page(request, session, signed, other, OWN_RESET)
    return admin_page(
        request,
        signed,
        "admins/admin_reset.html",
        {
            "title": reset_title(other.username),
            "here": f"{ADMINS}/{admin_id}/reset",
            "keep": f"{ADMINS}/{admin_id}",
            "other": other,
            **code_field(signed, ACCOUNT_CHANGE),
        },
    )


@router.post(f"{ADMINS}/{{admin_id}}/reset")
def reset(
    request: Request,
    signed: ConfirmedAccountChange,
    session: DbSession,
    notify: Notify,
    admin_id: int,
    single_use: SingleUseKey = "",
) -> Response:
    if again := sent_before(
        request, session, signed, single_use, "link", f"{ADMINS}/{admin_id}"
    ):
        return again
    try:
        other, token, kind = accounts.reset_admin_sign_in(
            session, admin_id, signed.admin.id, now(), notify
        )
    except accounts.AdminRefused as refused:
        return _refused(request, session, signed, refused, OWN_RESET)
    changed(signed, session)
    return _link_page(request, session, signed, other, token, kind)


@router.post(f"{ADMINS}/{{admin_id}}/retire")
def retire(
    request: Request,
    signed: ConfirmedAccountChange,
    session: DbSession,
    notify: Notify,
    admin_id: int,
    single_use: SingleUseKey = "",
) -> Response:
    if again := sent_before(
        request, session, signed, single_use, "change", f"{ADMINS}/{admin_id}"
    ):
        return again
    try:
        accounts.retire_admin(session, admin_id, signed.admin.id, now(), notify)
    except accounts.AdminRefused as refused:
        return _refused(request, session, signed, refused, OWN_RETIRE)
    changed(signed, session)
    return redirect(ADMINS, notice="admin_retired", section="retired")


@router.post(f"{ADMINS}/{{admin_id}}/restore")
def restore(
    request: Request,
    signed: ConfirmedAccountChange,
    session: DbSession,
    notify: Notify,
    admin_id: int,
    single_use: SingleUseKey = "",
) -> Response:
    if again := sent_before(
        request, session, signed, single_use, "link", f"{ADMINS}/{admin_id}"
    ):
        return again
    try:
        other, token = accounts.restore_admin(
            session, admin_id, signed.admin.id, now(), notify
        )
    except accounts.AdminRefused:
        # Whatever the reason: oneself is never retired, so never found here.
        return not_found()
    changed(signed, session)
    return _link_page(
        request,
        session,
        signed,
        other,
        token,
        "restore",
        brought_back=True,
    )


@router.post(f"{ADMINS}/{{admin_id}}/links/{{link_id}}/mail")
def mail_link(
    request: Request,
    signed: ConfirmedLinkMail,
    session: DbSession,
    notify: Notify,
    mail_on: MailOn,
    admin_id: int,
    link_id: int,
    link_token: Annotated[str, Form()] = "",
    single_use: SingleUseKey = "",
) -> Response:
    """Mail the link just made to whoever it is for, from its page, which
    sends the token it shows (accounts.mail_made_link). The page again,
    saying so, so the link can still be copied."""
    if not mail_on:
        return not_found()
    if again := sent_before(
        request, session, signed, single_use, MAIL_LINK.made, f"{ADMINS}/{admin_id}"
    ):
        return again
    link = site_link(request, PASSWORD, token=link_token)
    try:
        other, kind = accounts.mail_made_link(
            session, admin_id, link_id, link_token, signed.admin.id, now(), notify, link
        )
    except accounts.AdminRefused as refused:
        if (
            refused.reason != "finished"
            or (other := session.get(Admin, admin_id)) is None
        ):
            return not_found()
        return _admin_page(request, session, signed, other, LINK_FINISHED)
    changed(signed, session)
    return _link_page(request, session, signed, other, link_token, kind, mailed=True)
