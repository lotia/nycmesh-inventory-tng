"""Server-rendered pages (docs/decisions/0002): their templates, and how a
page or a redirect is sent."""

from collections.abc import Mapping
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final, NoReturn, cast
from urllib.parse import urlencode

from babel.support import LazyProxy
from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from jinja2 import StrictUndefined
from sqlalchemy.orm import object_session
from starlette.exceptions import HTTPException
from starlette.types import Scope

from inventory_tng.admins import activity
from inventory_tng.catalogue.units.amount_rules import counted_whole
from inventory_tng.core.db.errors import Gone
from inventory_tng.core.local_time import show, show_day
from inventory_tng.core.mail import can_send_mail
from inventory_tng.core.phrases import BRAND, joined, lazy_gettext, number
from inventory_tng.models.admins import Admin
from inventory_tng.web.decimal_separator import decimal_separator
from inventory_tng.web.form_problems import count_shown
from inventory_tng.web.formatting import (
    amount,
    box_amount,
    keyboard,
    plain_amount,
    printed_length,
)
from inventory_tng.web.forms import read_amount
from inventory_tng.web.navigation import sections, sections_without_badges
from inventory_tng.web.template_phrases import install
from inventory_tng.web.text_limits import most_characters

templates = Jinja2Templates(directory=Path(__file__).parent.parent / "templates")
# A name a template is not given is an error, not an empty string, so a
# renamed context key fails the page's test instead of leaving a blank;
# every route passes every name its template reads.
templates.env.undefined = StrictUndefined
install(templates.env)
# The app's name, the same in every language (phrases.BRAND).
cast(dict[str, Any], templates.env.globals)["BRAND"] = BRAND
# {{ moment | when(zone) }}: a stored UTC time as people read it
# (docs/decisions/0013); {{ moment | day(zone) }}, its day alone ("14 Nov").
templates.env.filters["when"] = show
templates.env.filters["day"] = show_day
# {{ size | number }}: a number as people read it, ungrouped ("1000").
templates.env.filters["number"] = number
# {{ names | joined }}: names as the locale lists them ("A, B and C").
templates.env.filters["joined"] = joined
# {{ most_characters("name") }}: a box's longest text, for the page's script.
cast(dict[str, Any], templates.env.globals)["most_characters"] = most_characters

# Where a response's Content-Security-Policy nonce is kept, in the
# request's state (web/security_headers.py).
NONCE: Final = "csp_nonce"


def csp_nonce(request: Request) -> str | None:
    """This response's nonce; None where the policy needs none, as outside
    development."""
    return request.scope.get("state", {}).get(NONCE)


cast(dict[str, Any], templates.env.globals)["csp_nonce"] = csp_nonce

# Where the administrator a request is signed in as is kept, in its state:
# what an error page's masthead shows, read without the database.
_SIGNED_IN_AS: Final = "signed_in_as"


@dataclass(frozen=True)
class SignedInAs:
    """What the masthead reads of the administrator signed in (_masthead.html),
    as plain values: an ORM row may be detached or expired by the time an
    error page is drawn, and reading it would query the database."""

    username: str


def remember_signed_in(request: Request, username: str) -> None:
    """Keep, for an error page later in this request, who the sign-in guard
    found (admins/guards.signed_in)."""
    request.scope.setdefault("state", {})[_SIGNED_IN_AS] = SignedInAs(username)


def signed_in_as(request: Request) -> SignedInAs | None:
    """Who this request was found signed in as; None if nothing checked."""
    return request.scope.get("state", {}).get(_SIGNED_IN_AS)


# {{ quantity | amount }}: a quantity as people read it ("1234.5"); a
# number box takes {{ quantity | box_amount(decimal) }} ("1234.5", or
# "1234,5"), in the page's decimal separator (page()), and a field the
# page writes itself, such as a hidden one, {{ quantity | plain_amount }},
# as the form reads each back. {{ typed | read_amount(decimal) }} is what a
# box's text reads as, or None.
templates.env.filters["amount"] = amount
templates.env.filters["box_amount"] = box_amount
templates.env.filters["plain_amount"] = plain_amount
templates.env.filters["read_amount"] = read_amount
templates.env.filters["printed_length"] = printed_length
templates.env.filters["keyboard"] = keyboard
# {% if item.unit | counted_whole %}: an item counted each, not measured.
templates.env.filters["counted_whole"] = counted_whole


# What a page says after a change, by the ?notice= it was sent back with
# (redirect(..., notice=)). A fixed list: a link can only show one of these.
# Each module adds its own with add_notices(); this view can't be changed.
# Words are looked up by key only in notice_named().
_NOTICES: Final[dict[str, str | LazyProxy]] = {}
NOTICES: Final = MappingProxyType(_NOTICES)
# Where on a page a notice is said: by the heading of the section with this
# id (_notice.html), which the redirect also scrolls to; without one, under
# the page's title. A fixed list, which a test checks against the templates'
# sections both ways.
NOTICE_SECTIONS: Final = frozenset(
    {
        "adjust",
        "aliases",
        "authenticators",
        "count",
        "email",
        "holding",
        "mail",
        "open-packages",
        "packages",
        "password",
        "reasons",
        "recovery-codes",
        "retired",
        "scan-page",
        "sessions",
        "sign-in",
        "time-zone",
    }
)


def add_notices(notices: Mapping[str, str | LazyProxy]) -> None:
    """Adds a module's notices to NOTICES. A key another module has
    already added is refused: one key with two pages' words would have
    whichever module was imported last speak for both."""
    taken = _NOTICES.keys() & notices.keys()
    if taken:
        raise ValueError(f"notice already added: {', '.join(sorted(taken))}")
    _NOTICES.update(notices)


def notice_named(key: str) -> str | LazyProxy | None:
    """The words of the notice `key` (a ?notice=), or None if it names
    none of NOTICES."""
    return NOTICES.get(key)


# What the layout (admin_base.html, _masthead.html, _notice.html) shows
# only when a page gives it: the way back, an alert under the title, the
# administrator signed in, where the logo goes if not home, and the path a
# notice's change is undone from, with the undo button's words if not its
# own.
LAYOUT_NAMES: Final = (
    "back_link",
    "alert",
    "admin",
    "brand_home",
    "undo",
    "undo_words",
)


def page(
    request: Request,
    template: str,
    context: Mapping[str, Any],
    status_code: int = HTTPStatus.OK,
) -> HTMLResponse:
    """A page, never cached: some show secrets once, and all show what only
    the person signed in may see. Forms read `problems` and `values`. A page
    for an administrator (`admin`) has the navigation, unless the context
    gives its `sections`, read already. A form refused as a whole may
    say so in `problem`. Each page has its number boxes'
    decimal separator as `decimal` (web/decimal_separator.py), which its
    <html data-decimal> tells its scripts. The forms' own problems it shows
    are counted (form_problems.count_shown). One that answers a form's POST,
    as a refusal does, is `settle_on_load`: its taps wait a moment as it
    loads (admin_base.html; docs/decisions/0019, Double taps)."""
    full = page_context(request, context)
    count_shown(template, full)
    return templates.TemplateResponse(
        request,
        template,
        full,
        status_code=status_code,
        headers={"Cache-Control": "no-store"},
    )


def page_context(request: Request, context: Mapping[str, Any]) -> dict[str, Any]:
    """`context` with what page() gives every page besides: the layout's
    optional names (LAYOUT_NAMES), None unless the context gives them; the
    forms' problems and values; the notice the address names; the decimal
    separator; whether the server can send mail (`mail_on`); and an
    administrator's navigation, and how many changes to administrators
    others made since they last opened the administrators page
    (`unseen_changes`, activity.unseen), unless the context gives it, as
    Home does. A None in the context
    leaves any of these defaults as it is."""
    notice = notice_named(request.query_params.get("notice", ""))
    section = request.query_params.get("section", "")
    defaults = dict.fromkeys(LAYOUT_NAMES) | {
        "problems": {},
        "values": {},
        "notice": notice,
        "decimal": decimal_separator(request),
        "settle_on_load": request.method == "POST",
        "mail_on": can_send_mail(request),
        "unseen_changes": 0,
        # Only its section's heading says it (_notice.html), if there is one.
        "notice_section": section if notice and section in NOTICE_SECTIONS else None,
    }
    full = defaults | {
        key: value
        for key, value in context.items()
        if value is not None or key not in defaults
    }
    admin = full.get("admin")
    if admin is not None and full.get("sections") is None:
        full["sections"] = sections(admin)
    # Read in the session that loaded them, as the badges are; an error
    # page's administrator is plain values (SignedInAs), and reads nothing.
    if (
        context.get("unseen_changes") is None
        and isinstance(admin, Admin)
        and (session := object_session(admin)) is not None
    ):
        full["unseen_changes"] = activity.unseen(session, admin.id)
    return full


def not_found() -> NoReturn:
    """There is no such page, or nothing here by that id: answered as
    install() says."""
    raise HTTPException(status_code=HTTPStatus.NOT_FOUND)


def redirect(
    path: str, *, notice: str | None = None, section: str | None = None, **query: str
) -> RedirectResponse:
    """After a form, so reloading does not send it again; `notice`, one of
    NOTICES, is said on the page it goes to, by the heading of `section` if
    given (one of NOTICE_SECTIONS), which the browser scrolls to."""
    if notice is not None:
        if notice not in NOTICES:
            raise ValueError(f"no such notice: {notice}")
        query["notice"] = notice
    if section is not None:
        if notice is None or section not in NOTICE_SECTIONS:
            raise ValueError(f"no notice for section {section!r}")
        query["section"] = section
    if query:
        path += ("&" if "?" in path else "?") + urlencode(query)
    if section is not None:
        path += f"#{section}"
    return RedirectResponse(path, status_code=HTTPStatus.SEE_OTHER)


# What a page answering an error says, by status code: 400 for any other
# client error, 500 for any server error.
DID_NOT_WORK: Final = lazy_gettext("That didn't work")
NOT_TAKEN: Final = lazy_gettext(
    "The inventory could not take that as it was sent. Go back and try again."
)
TOO_MUCH: Final = lazy_gettext("Too much at once")
TOO_LARGE: Final = lazy_gettext(
    "What was sent was too large for the inventory to take. Send less at "
    "once, or go back and try again."
)
NOT_FOUND: Final = lazy_gettext("Not found")
NOTHING_HERE: Final = lazy_gettext(
    "There is nothing here. The link may be old, or mistyped."
)
NOT_HERE: Final = lazy_gettext("Not here")
NOT_AT_THIS_ADDRESS: Final = lazy_gettext("That can't be done at this address.")
WENT_WRONG: Final = lazy_gettext("Something went wrong")
COULD_NOT_DO: Final = lazy_gettext(
    "The inventory could not do that. Try again; if it happens again, "
    "tell whoever looks after it."
)
ERRORS: Final = {
    HTTPStatus.BAD_REQUEST: (DID_NOT_WORK, NOT_TAKEN),
    HTTPStatus.NOT_FOUND: (NOT_FOUND, NOTHING_HERE),
    HTTPStatus.METHOD_NOT_ALLOWED: (NOT_HERE, NOT_AT_THIS_ADDRESS),
    HTTPStatus.CONTENT_TOO_LARGE: (TOO_MUCH, TOO_LARGE),
    HTTPStatus.INTERNAL_SERVER_ERROR: (WENT_WRONG, COULD_NOT_DO),
}


class ErrorPages:
    """How an error is answered: on a page, with a page of the app's own
    (error.html) and a way on; under `api`, with FastAPI's JSON."""

    def __init__(self, *, api: str, scan: str, admin: str) -> None:
        self.api, self.scan, self.admin = api, scan, admin

    def _under(self, request: Request, prefix: str) -> bool:
        """Whether the path, behind any proxy's prefix, is `prefix` or in it."""
        path = request.url.path.removeprefix(request.scope.get("root_path", ""))
        return path == prefix or path.startswith(prefix + "/")

    def in_api(self, request: Request) -> bool:
        return self._under(request, self.api)

    def page(self, request: Request, status: int) -> Response:
        title, words = (
            ERRORS.get(status)
            or ERRORS[
                HTTPStatus.BAD_REQUEST
                if status < HTTPStatus.INTERNAL_SERVER_ERROR
                else HTTPStatus.INTERNAL_SERVER_ERROR
            ]
        )
        under_admin = self._under(request, self.admin)
        context: dict[str, Any] = {
            "title": title,
            "words": words,
            "scan": self.scan,
            # The logo goes where this person most likely came from.
            "brand_home": self.admin if under_admin else self.scan,
        }
        # Under the administrator pages, signed in as this request found:
        # their masthead, with no badges, as the database is not read here.
        # A mistyped address checked no sign-in, so its page stays plain.
        admin = signed_in_as(request)
        if under_admin and admin is not None:
            context |= {"admin": admin, "sections": sections_without_badges()}
        return page(request, "error.html", context, status)

    def failed(self, scope: Scope) -> Response:
        """A request that raised (request_logging.RequestLogging)."""
        request = Request(scope)
        if self.in_api(request):
            return JSONResponse(
                {"detail": "Internal Server Error"}, HTTPStatus.INTERNAL_SERVER_ERROR
            )
        return self.page(request, HTTPStatus.INTERNAL_SERVER_ERROR)

    def install(self, app: FastAPI) -> None:
        @app.exception_handler(Gone)
        async def gone(request: Request, _error: Gone) -> Response:
            """What a change was for is not as the page found it any more:
            there is nothing here by that id, as there would be on a fresh
            look."""
            return await http_error(
                request, HTTPException(status_code=HTTPStatus.NOT_FOUND)
            )

        @app.exception_handler(HTTPException)
        async def http_error(request: Request, error: HTTPException) -> Response:
            # Below 400 (a 304, say) is no error page's to answer.
            if self.in_api(request) or error.status_code < HTTPStatus.BAD_REQUEST:
                return await http_exception_handler(request, error)
            answer = self.page(request, error.status_code)
            answer.headers.update(error.headers or {})
            return answer
