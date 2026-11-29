"""Resetting an account with a link (docs/decisions/0012): asked for by
mail from the sign-in page, by an administrator who gave an address, or
made by another administrator who reset the account's sign-in or brought
it back (accounts.reset_admin_sign_in, accounts.restore_admin); or, while
the operator has set RECOVERY_TOKEN, made with it at /recover for the
password and authenticators.

Asking always gets the same answer, and everything that depends on whether
the account exists or has an address happens after the reply, so neither
the words nor the time taken tell anyone which accounts there are.
"""

from http import HTTPStatus
from typing import Annotated, Final

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, Response
from sqlalchemy.orm import Session

from inventory_tng.admins import accounts, mail_messages
from inventory_tng.admins.guards import TOO_MANY
from inventory_tng.admins.paths import FORGOT, RECOVER, RESET, SIGN_IN, reset_url
from inventory_tng.core.db.sessions import DbSession, SessionFactory, Sessions
from inventory_tng.core.mail import Mailer, Notify, deliver
from inventory_tng.core.phrases import Words, lazy_gettext
from inventory_tng.models.admins import ResetLink
from inventory_tng.web.admin_pages import now
from inventory_tng.web.browser import rate_key
from inventory_tng.web.pages import add_notices, not_found, page, redirect

router = APIRouter(include_in_schema=False)

ASKED: Final = lazy_gettext(
    "If that account has an email address, a link to reset its password is on "
    "its way. It works once, within the hour. If none comes, ask another "
    "administrator to reset your sign-in."
)
RESET_NOTICE: Final = lazy_gettext("Your account is reset: sign in.")
add_notices({"reset": RESET_NOTICE})

REFUSED: Final = {
    "bad_token": ("token", lazy_gettext("That isn't the recovery token.")),
    "used": ("token", lazy_gettext("That token was used already: ask for a new one.")),
    "no_admin": (
        "username",
        lazy_gettext("No current administrator has that username."),
    ),
}
FORGOT_TITLE: Final = lazy_gettext("Forgot your password?")
RESET_TITLE: Final = lazy_gettext("Reset your account")
RECOVER_TITLE: Final = lazy_gettext("Recover an account")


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
            "mail_on": request.app.state.settings.mail is not None,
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
    username: Annotated[str, Form()] = "",
) -> Response:
    config = request.app.state.settings.mail
    if config is None or not notify.on:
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
    link = reset_url(site_url, found.token)
    deliver(mailer, mail_messages.reset_link(found.email, found.admin_id, link))


def _reset_page(
    request: Request,
    session: Session,
    token: str,
    link: ResetLink | None,
    *,
    problems: dict[str, Words] | None = None,
    status_code: int = HTTPStatus.OK,
) -> HTMLResponse:
    """The form for a usable link, or, as a 404, why it is not."""
    return page(
        request,
        "admins/reset.html",
        {
            "title": RESET_TITLE,
            "token": token,
            "link": link,
            "totp_required": link is not None
            and accounts.sign_in_settings(session).totp_required,
            "problems": problems or {},
        },
        status_code if link else HTTPStatus.NOT_FOUND,
    )


@router.get(RESET)
def reset_form(request: Request, session: DbSession, token: str = "") -> Response:
    found = accounts.find_reset_link(session, token, now())
    return _reset_page(request, session, token, found[0] if found else None)


@router.post(RESET)
def reset(
    request: Request,
    session: DbSession,
    notify: Notify,
    token: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    password_again: Annotated[str, Form()] = "",
) -> Response:
    at = now()
    if not accounts.may_use_reset_link(
        session, rate_key(request), request.app.state.settings.rate_limits
    ):
        found = accounts.find_reset_link(session, token, at)
        problems = {"password": TOO_MANY}
        link = found[0] if found else None
        return _reset_page(
            request,
            session,
            token,
            link,
            problems=problems,
            status_code=HTTPStatus.TOO_MANY_REQUESTS,
        )
    # Locked until the request's session ends, used or not.
    found = accounts.find_reset_link(session, token, at, lock=True)
    if found is None:
        return _reset_page(request, session, token, None)
    link, admin = found
    if problems := accounts.password_problems(password, password_again):
        return _reset_page(
            request,
            session,
            token,
            link,
            problems=problems,
            status_code=HTTPStatus.BAD_REQUEST,
        )
    accounts.use_reset_link(session, link, password, at)
    session.commit()
    # An invite's link chooses the first password: nothing to warn about.
    if link.kind != "invite":
        notify.tell(admin.email, admin.id, mail_messages.password_changed)
    return redirect(SIGN_IN, notice="reset")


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
    """Straight on to the link's page: whoever has the token is the one
    getting back in, or is with them."""
    expected = request.app.state.settings.recovery_token
    if expected is None:
        return not_found()
    try:
        link = accounts.recover(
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
    return redirect(RESET, token=link)
