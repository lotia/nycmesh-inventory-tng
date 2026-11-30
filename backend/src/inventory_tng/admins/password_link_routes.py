"""Password links (docs/decisions/0012): asked for by mail from the sign-in
page, by an administrator who gave an address; made by another
administrator who invited them, reset their sign-in or brought them back
(accounts.invite, reset_admin_sign_in, restore_admin); or, while the
operator has set RECOVERY_TOKEN, made with it at /recover for the password
and authenticators. Each opens at PASSWORD, which sets the password.

A link's token travels in its address, so it is traded on landing for a
handle in a cookie: the address shows a Continue button, whose POST opens
the link (accounts.open_password_link) and sends the browser on to the
plain PASSWORD, with no token, where the form works for the sign-in
settings' password_link_minutes. A mail scanner that follows the address
only sees the button. The address opened again in the browser that pressed
Continue goes back to the form; in any other, it says the link has been
used. Recovery opens its link at once, so its token is never in an
address.

Asking always gets the same answer, and everything that depends on whether
the account exists or has an address happens after the reply, so neither
the words nor the time taken tell anyone which accounts there are.
"""

from datetime import datetime, timedelta
from http import HTTPStatus
from typing import Annotated, Final, Literal

from fastapi import APIRouter, Cookie, Form, Request
from fastapi.responses import HTMLResponse, Response
from sqlalchemy.orm import Session

from inventory_tng.admins import accounts, mail_messages
from inventory_tng.admins.guards import TOO_MANY
from inventory_tng.admins.paths import (
    FORGOT,
    PASSWORD,
    PASSWORD_OPEN,
    RECOVER,
    SIGN_IN,
    password_url,
)
from inventory_tng.core.db.sessions import DbSession, SessionFactory, Sessions
from inventory_tng.core.local_time import site_zone
from inventory_tng.core.mail import Mailer, MailSettings, Notify, deliver
from inventory_tng.core.phrases import Words, lazy_gettext
from inventory_tng.models.admins import Admin, PasswordLink, PasswordLinkKind
from inventory_tng.web.admin_pages import now
from inventory_tng.web.browser import (
    clear_private_cookie,
    rate_key,
    set_private_cookie,
)
from inventory_tng.web.deadlines import deadline
from inventory_tng.web.pages import add_notices, not_found, page, redirect

router = APIRouter(include_in_schema=False)

# The cookie an opened link's handle is kept in, sent only to PASSWORD's
# pages. SameSite=Lax, not Strict: the link followed again from a mail,
# another site, must carry it, so the browser that pressed Continue goes
# back to its form (Ali, 2026-11-29, New York time). A POST another site starts is still
# refused (core/cross_site.py), and a GET changes nothing.
COOKIE: Final = "inventory_password_link"

ASKED: Final = lazy_gettext(
    "If that account has an email address, a link to reset its password is on "
    "its way. It works once, for an hour. If none comes, ask another "
    "administrator to reset your sign-in."
)
# Shown on the sign-in page itself, so its "sign in" links nowhere.
PASSWORD_SET_NOTICE: Final = lazy_gettext("Your password is set: sign in.")
add_notices({"password_set": PASSWORD_SET_NOTICE})

REFUSED: Final = {
    "bad_token": ("token", lazy_gettext("That isn't the recovery token.")),
    "used": ("token", lazy_gettext("That token was used already: ask for a new one.")),
    "no_admin": (
        "username",
        lazy_gettext("No current administrator has that username."),
    ),
}
FORGOT_TITLE: Final = lazy_gettext("Forgot your password?")
RECOVER_TITLE: Final = lazy_gettext("Recover an account")
# Each link's page, by what it is for: an invite sets the first password.
SET_A_NEW_PASSWORD: Final = lazy_gettext("Set a new password")
TITLES: Final[dict[PasswordLinkKind, Words]] = {
    "invite": lazy_gettext("Set a password"),
    "emailed": SET_A_NEW_PASSWORD,
    "reset": SET_A_NEW_PASSWORD,
    "restore": SET_A_NEW_PASSWORD,
    "recovery": SET_A_NEW_PASSWORD,
}
NOT_WORKING_TITLE: Final = lazy_gettext("This link doesn't work")
USED_TITLE: Final = lazy_gettext("This link has already been used")
# The log event of a link refused at its address or its Continue button.
NOT_OPENED: Final = "password link not opened"
# Why a link can't be opened: no use to anyone, or Continue pressed for it
# in another browser.
WhyNot = Literal["not_usable", "already_used"]


def _forgot_page(
    request: Request,
    *,
    notice: Words = "",
    alert: Words | None = None,
    status_code: int = HTTPStatus.OK,
) -> HTMLResponse:
    """Its notice is only its own answer, that a link is on its way, never
    one an address's ?notice= names: the form gives way to its notice, so
    one from the address would hide it. Hence "" when it has none, which,
    unlike None, page() does not fill in from the address."""
    return page(
        request,
        "admins/forgot.html",
        {
            "title": FORGOT_TITLE,
            "notice": notice,
            "alert": alert,
        },
        status_code,
    )


@router.get(FORGOT)
def forgot_form(request: Request) -> Response:
    return _forgot_page(request)


@router.post(FORGOT)
def forgot(
    request: Request,
    session: DbSession,
    sessions: Sessions,
    notify: Notify,
    config: MailSettings,
    username: Annotated[str, Form()] = "",
) -> Response:
    if config is None:
        return _forgot_page(request, status_code=HTTPStatus.NOT_FOUND)
    if not accounts.may_ask_for_reset(
        session, rate_key(request), request.app.state.settings.rate_limits
    ):
        return _forgot_page(
            request, alert=TOO_MANY, status_code=HTTPStatus.TOO_MANY_REQUESTS
        )
    site_url = config.site_url
    notify.later(lambda mailer: _email_reset(sessions, mailer, site_url, username))
    return _forgot_page(request, notice=ASKED)


def _email_reset(
    sessions: SessionFactory, mailer: Mailer, site_url: str, username: str
) -> None:
    """After the reply, in a session of its own."""
    with sessions() as session:
        found = accounts.emailed_reset(session, username, now())
        if found is None:
            return
        session.commit()
    link = password_url(site_url, found.token)
    deliver(mailer, mail_messages.reset_link(found.email, found.admin_id, link))


def _refused_page(
    request: Request, why: WhyNot, link: PasswordLink | None = None
) -> HTMLResponse:
    """Why a link doesn't open, as a 404: not usable (used, replaced, run
    out, or no such link), with the `link` if known, whose kind says whether
    asking by mail makes a new one; or used already, in another browser,
    whose form works for the minutes it was given at Continue, which a
    change to the setting since then does not move."""
    minutes = None
    if why == "already_used" and link and link.opened_at and link.handle_ends_at:
        minutes = round((link.handle_ends_at - link.opened_at) / timedelta(minutes=1))
    return page(
        request,
        "admins/password_link_refused.html",
        {
            "title": USED_TITLE if why == "already_used" else NOT_WORKING_TITLE,
            "why": why,
            "kind": None if link is None else link.kind,
            "minutes": minutes,
        },
        HTTPStatus.NOT_FOUND,
    )


def _not_open(request: Request, handle: str, how: str) -> HTMLResponse:
    """The form asked for with no opened link's handle that still works:
    logged and counted (_no_opened_link)."""
    accounts.password_form_refused(how, reason="not_open")
    return _no_opened_link(request, handle)


def _no_opened_link(request: Request, handle: str) -> HTMLResponse:
    """The link doesn't work, and any handle's cookie is removed, as it is
    no use."""
    response = _refused_page(request, "not_usable")
    if handle:
        _forget(request, response)
    return response


def _continue_page(
    request: Request,
    session: Session,
    link: PasswordLink,
    token: str,
    at: datetime,
    *,
    alert: Words | None = None,
    status_code: int = HTTPStatus.OK,
) -> HTMLResponse:
    """What the link is for, and a button that opens it in this browser,
    to press by the link's own time."""
    return page(
        request,
        "admins/password_continue.html",
        {
            "title": TITLES[link.kind],
            "link": link,
            "token": token,
            "press_by": deadline(link.expires_at, at, site_zone(session)),
            "alert": alert,
        },
        status_code,
    )


def _password_page(
    request: Request,
    session: Session,
    link: PasswordLink,
    at: datetime,
    *,
    problems: dict[str, Words] | None = None,
    alert: Words | None = None,
    status_code: int = HTTPStatus.OK,
) -> HTMLResponse:
    """The form for an opened link, to save by when its handle stops
    working."""
    assert link.handle_ends_at is not None  # Opened: found by its handle.
    settings = accounts.sign_in_settings(session)
    return page(
        request,
        "admins/password.html",
        {
            "title": TITLES[link.kind],
            "link": link,
            "save_by": deadline(link.handle_ends_at, at, site_zone(session)),
            "totp_required": settings.totp_required,
            "password_min": settings.password_min_characters,
            "problems": problems or {},
            "alert": alert,
        },
        status_code,
    )


def _opened(request: Request, response: Response, opened: accounts.OpenedLink) -> None:
    """The handle's cookie, kept to PASSWORD's pages, on the answer that
    sends the browser there. _forget removes it with the same attributes."""
    set_private_cookie(
        request,
        response,
        COOKIE,
        opened.handle,
        expires=opened.expires_at,
        path=PASSWORD,
    )


def _forget(request: Request, response: Response) -> None:
    """Remove the handle's cookie _opened set."""
    clear_private_cookie(request, response, COOKIE, path=PASSWORD)


def _back_to_form(
    found: tuple[PasswordLink, Admin] | None, handle: str, at: datetime
) -> Response | None:
    """The link its token found, opened again in the browser that pressed
    Continue for it, whose cookie still works: on to its form, at the
    address without the token. None anywhere else."""
    if found is None or not accounts.opened_with(found[0], handle, at):
        return None
    link = found[0]
    accounts.count_opening(
        "password link opened again here",
        kind=link.kind,
        outcome="reopened_here",
        admin_id=link.admin_id,
        link_id=link.id,
    )
    response = redirect(PASSWORD)
    response.headers["Cache-Control"] = "no-store"
    return response


def _why_not(link: PasswordLink, at: datetime) -> WhyNot | None:
    """Why the link its token found can't be opened, if it can't. One opened
    so long ago that its handle stopped working is no use to anyone."""
    if link.handle_ends_at is None:
        return None
    if link.handle_ends_at <= at:
        return "not_usable"
    return "already_used"


def _unopened(
    request: Request,
    found: tuple[PasswordLink, Admin] | None,
    at: datetime,
    *,
    count: bool = True,
) -> PasswordLink | HTMLResponse:
    """The link its token found, if it can still be opened, or the page
    saying why not (_why_not), its refusal logged and counted unless the
    caller counted the request already (`count`)."""
    if found is None:
        if count:
            accounts.count_opening(NOT_OPENED, kind="unknown", outcome="not_usable")
        return _refused_page(request, "not_usable")
    link = found[0]
    if (why := _why_not(link, at)) is None:
        return link
    if count:
        accounts.count_opening(
            NOT_OPENED,
            kind=link.kind,
            outcome=why,
            admin_id=link.admin_id,
            link_id=link.id,
        )
    return _refused_page(request, why, link)


@router.get(PASSWORD)
def password_form(
    request: Request,
    session: DbSession,
    token: str = "",
    handle: Annotated[str, Cookie(alias=COOKIE)] = "",
) -> Response:
    """With a token, the link's Continue page, which changes nothing, so a
    mail scanner opening it uses nothing up, or its form in the browser
    that pressed Continue for it; without, the form for the link this
    browser opened."""
    at = now()
    if not token:
        found = accounts.find_opened_link(session, handle, at)
        if found is None:
            return _not_open(request, handle, "password form not shown")
        return _password_page(request, session, found[0], at)
    found = accounts.find_password_link(session, token, at)
    if (back := _back_to_form(found, handle, at)) is not None:
        return back
    link = _unopened(request, found, at)
    if isinstance(link, HTMLResponse):
        return link
    return _continue_page(request, session, link, token, at)


@router.post(PASSWORD_OPEN)
def open_link(
    request: Request,
    session: DbSession,
    token: Annotated[str, Form()] = "",
    handle: Annotated[str, Cookie(alias=COOKIE)] = "",
) -> Response:
    """Open the link: its token stops working, and this browser gets the
    handle that does instead, then the form, at an address with no token.
    Pressed again in the browser that opened it, as from a second tab, on
    to its form."""
    at = now()
    limited = not accounts.may_use_password_link(
        session, rate_key(request), request.app.state.settings.rate_limits
    )
    # Locked until the request's session ends, so it opens once.
    found = accounts.find_password_link(session, token, at, lock=not limited)
    # Counted, but never refused: its cookie shows it is this browser's.
    if (back := _back_to_form(found, handle, at)) is not None:
        return back
    if limited:
        accounts.count_opening(
            NOT_OPENED,
            level="warning",
            kind=found[0].kind if found else "unknown",
            outcome="rate_limited",
        )
        link = _unopened(request, found, at, count=False)
        if isinstance(link, HTMLResponse):
            return link
        return _continue_page(
            request,
            session,
            link,
            token,
            at,
            alert=TOO_MANY,
            status_code=HTTPStatus.TOO_MANY_REQUESTS,
        )
    link = _unopened(request, found, at)
    if isinstance(link, HTMLResponse):
        return link
    opened = accounts.open_password_link(session, link, at)
    session.commit()
    response = redirect(PASSWORD)
    _opened(request, response, opened)
    return response


@router.post(PASSWORD)
def set_password(
    request: Request,
    session: DbSession,
    notify: Notify,
    password: Annotated[str, Form()] = "",
    password_again: Annotated[str, Form()] = "",
    handle: Annotated[str, Cookie(alias=COOKIE)] = "",
) -> Response:
    at = now()
    if not accounts.may_use_password_link(
        session, rate_key(request), request.app.state.settings.rate_limits
    ):
        accounts.password_form_refused(
            "password not set", level="warning", reason="rate_limited"
        )
        found = accounts.find_opened_link(session, handle, at)
        if found is None:
            return _no_opened_link(request, handle)
        return _password_page(
            request,
            session,
            found[0],
            at,
            alert=TOO_MANY,
            status_code=HTTPStatus.TOO_MANY_REQUESTS,
        )
    # Locked until the request's session ends, used or not.
    found = accounts.find_opened_link(session, handle, at, lock=True)
    if found is None:
        return _not_open(request, handle, "password not set")
    link, admin = found
    if problems := accounts.password_problems(
        password,
        password_again,
        accounts.sign_in_settings(session).password_min_characters,
    ):
        return _password_page(
            request,
            session,
            link,
            at,
            problems=problems,
            status_code=HTTPStatus.BAD_REQUEST,
        )
    accounts.use_password_link(session, link, password, at)
    session.commit()
    # A link that sets the first password: nothing changed to warn of.
    if link.kind not in accounts.FIRST_PASSWORD:
        notify.tell(admin.email, admin.id, mail_messages.password_changed)
    response = redirect(SIGN_IN, notice="password_set")
    _forget(request, response)
    return response


def _recover_page(
    request: Request,
    *,
    username: str = "",
    problems: dict[str, Words] | None = None,
    alert: Words | None = None,
    status_code: int = HTTPStatus.OK,
) -> HTMLResponse:
    return page(
        request,
        "admins/recover.html",
        {
            "title": RECOVER_TITLE,
            "here": RECOVER,
            "values": {"username": username},
            "problems": problems or {},
            "alert": alert,
        },
        status_code,
    )


@router.get(RECOVER)
def recover_form(request: Request) -> Response:
    if request.app.state.settings.recovery_token is None:
        return not_found()
    return _recover_page(request)


@router.post(RECOVER)
def recover(
    request: Request,
    session: DbSession,
    notify: Notify,
    token: Annotated[str, Form()] = "",
    username: Annotated[str, Form()] = "",
) -> Response:
    """Straight on to the link's form, opened already: whoever has the
    token is the one getting back in, or is with them."""
    expected = request.app.state.settings.recovery_token
    if expected is None:
        return not_found()
    try:
        opened = accounts.recover(
            session,
            expected,
            token,
            username,
            rate_key(request),
            now(),
            notify,
            request.app.state.settings.rate_limits,
        )
    except accounts.TokenRefused as refused:
        if refused.reason == "rate_limited":
            return _recover_page(
                request,
                username=username,
                alert=TOO_MANY,
                status_code=HTTPStatus.TOO_MANY_REQUESTS,
            )
        field, words = REFUSED[refused.reason]
        return _recover_page(
            request,
            username=username,
            problems={field: str(words)},
            status_code=HTTPStatus.BAD_REQUEST,
        )
    session.commit()
    response = redirect(PASSWORD)
    _opened(request, response, opened)
    return response
