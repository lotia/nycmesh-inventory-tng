"""Administrators, and signing them in."""

import base64
import contextlib
import re
import uuid
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Final

import pyotp
import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from inventory_tng.admins import (
    accounts,
    authenticator_totp,
    guards,
    paths,
    sealed_totp_keys,
)
from inventory_tng.admins.sealed_totp_keys import TotpKeys
from inventory_tng.models.admins import (
    Admin,
    AdminPassword,
    AdminSession,
    Authenticator,
    PasswordLink,
    PasswordLinkKind,
)
from inventory_tng.models.site_settings import CONFIRM_IDLE_MINUTES, SignInSettings
from inventory_tng.web.single_use_forms import FIELD

from helpers.markup import read
from helpers.rows import tag

# A recovery code as the page shows it, in groups.
_GROUP: Final = f"[A-Z0-9]{{{accounts.RECOVERY_CODE_GROUP}}}"
_MORE: Final = accounts.RECOVERY_CODE_LENGTH // accounts.RECOVERY_CODE_GROUP - 1
_RECOVERY_CODE: Final = re.compile(rf"{_GROUP}(?:-{_GROUP}){{{_MORE}}}")
PASSWORD: Final = "correct horse battery staple"


def recovery_codes(page: str) -> list[str]:
    """The recovery codes `page` lists, each an item of its own."""
    return [
        item.text
        for item in read(page).all("li")
        if _RECOVERY_CODE.fullmatch(item.text)
    ]


def raw_key() -> bytes:
    """A new key, as TotpKeys holds one."""
    return base64.b64decode(sealed_totp_keys.new_key())


# What the tests seal authenticators' keys with: version 1, given to their
# apps (conftest's make_app), and as text in TOTP_KEYS_DIR for the rest
# (conftest's no_settings_from_the_shell), as new_key() writes it.
TOTP_KEY: Final = sealed_totp_keys.new_key()
TOTP_KEYS: Final = TotpKeys({1: base64.b64decode(TOTP_KEY)})


def single_use(**form: str) -> dict[str, str]:
    """A form that makes something shown once, with the new key its page
    gives it (web/single_use_forms.py)."""
    return {FIELD: str(uuid.uuid4())} | form


def admin_named(session: Session, username: str) -> Admin:
    return session.scalars(select(Admin).where(Admin.username == username)).one()


def with_code(session: Session, by: str = "ada", **form: str) -> dict[str, str]:
    """A form that may ask for a code (guards.ConfirmedAccountChange), with
    one: the first of new recovery codes made for `by`, so each form gets
    one never used. Sent once, as single_use() is."""
    admin = admin_named(session, by)
    first = accounts.make_recovery_codes(session, admin.id, datetime.now(UTC))[0]
    return single_use(**form) | {guards.CONFIRM_FIELD: first}


def new_admin(
    session: Session,
    username: str = "ada",
    *,
    totp: bool = True,
    email: str | None = None,
    activity_mail: bool = False,
) -> tuple[Admin, str | None]:
    """An administrator with PASSWORD, and their authenticator's key;
    mailed others' changes to administrators if `activity_mail`."""
    admin = Admin(username=username, email=email, activity_mail=activity_mail)
    session.add(admin)
    session.flush()
    session.add(
        AdminPassword(id=admin.id, password_hash=accounts.hash_password(PASSWORD))
    )
    key = None
    if totp:
        key = authenticator_totp.new_totp_key()
        session.add(sealed(Authenticator(admin_id=admin.id, name="Phone"), key))
    session.flush()
    return admin, key


def signed_in_admin(session: Session, client: TestClient) -> TestClient:
    """`client` signed in as a new administrator, Ada, with the
    confirmation window open."""
    _, key = new_admin(session)
    assert sign_in_with(client, key=key).status_code == HTTPStatus.SEE_OTHER
    return client


def new_admin_id(session: Session) -> int:
    """A new administrator's id; stock.ada_id is admin_client's."""
    admin, _ = new_admin(session, f"ada-{tag()}", totp=False)
    return admin.id


def sealed(authenticator: Authenticator, key: str) -> Authenticator:
    """`authenticator`, holding `key` as the app would seal it."""
    version, sealed_key = TOTP_KEYS.seal(key, authenticator.admin_id)
    authenticator.key_version, authenticator.sealed_key = version, sealed_key
    return authenticator


def opened(authenticator: Authenticator) -> str:
    """The key `authenticator` holds, as the app reads it."""
    assert authenticator.sealed_key is not None
    assert authenticator.key_version is not None
    return TOTP_KEYS.open(
        authenticator.key_version, authenticator.sealed_key, authenticator.admin_id
    )


def code(key: str | None, at: datetime | None = None) -> str:
    assert key is not None
    return pyotp.TOTP(key).at(at or datetime.now(UTC))


def codes_with_left(session: Session, admin_id: int, left: int) -> list[str]:
    """New recovery codes, all but the last `left` used: those are returned."""
    codes = accounts.make_recovery_codes(session, admin_id, datetime.now(UTC))
    for used in codes[: len(codes) - left]:
        accounts.check_second_factor(
            session, TOTP_KEYS, admin_id, [], used, datetime.now(UTC)
        )
    return codes[len(codes) - left :]


def policy(session: Session, value: str) -> None:
    session.get_one(SignInSettings, 1).totp_policy = value
    session.flush()


# How long an authenticator shows each code.
TIME_STEP: Final = timedelta(seconds=authenticator_totp.TOTP_INTERVAL)


@contextlib.contextmanager
def app_clock() -> Generator[datetime]:
    """Hold the clock that checks codes (guards._now) at this moment, for
    the block and every thread, and give that moment: code(key, at) is the
    code shown now, code(key, at + TIME_STEP) the next one.

    Without it a code made on the wall clock can be refused when a busy
    machine holds the request up past the code's time step
    (inventory-tng-tuie)."""
    at = datetime.now(UTC)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(guards, "_now", lambda: at)
        yield at


# sign_in_with's key when no code is typed: None is a missing key.
_NO_KEY: Final = ""


def sign_in_with(
    client: TestClient,
    username: str = "ada",
    password: str = PASSWORD,
    *,
    key: str | None = _NO_KEY,
    later: bool = False,
    **form: str,
) -> Response:
    """Sign in; with `key`, typing its code (app_clock), or with later=True
    the next one, as the one now is spent."""
    data = {"username": username, "password": password} | form
    if key == _NO_KEY:
        return client.post(paths.SIGN_IN, data=data)
    assert "code" not in form, "a key or a code, not both"
    with app_clock() as at:
        typed = code(key, at + TIME_STEP if later else at)
        return client.post(paths.SIGN_IN, data=data | {"code": typed})


def password_link(
    session: Session,
    admin: Admin,
    kind: PasswordLinkKind = "emailed",
    made_by: Admin | None = None,
) -> str:
    """A password link's token, emailed unless another kind is asked for,
    with the maker its kind needs."""
    return accounts.make_password_link(
        session,
        admin.id,
        datetime.now(UTC),
        kind=kind,
        made_by_id=made_by.id if made_by else None,
        recovery_token_hash=b"token" if kind == "recovery" else None,
    )


def link_hashes(link: PasswordLink) -> tuple[bytes | None, bytes | None]:
    """A link's token and handle hashes, both None once it is cleared."""
    return link.token_hash, link.handle_hash


def token_of(link: str) -> str:
    """The token a password link carries."""
    return link.split("token=")[1]


def landing(client: TestClient, token: str) -> Response:
    """A link's address, as its owner opens it: its Continue page."""
    return client.get(paths.PASSWORD, params={"token": token})


def open_link(client: TestClient, token: str) -> Response:
    """Open a password link as a browser does: its Continue page, then the
    button, which answers with the handle's cookie and the plain page."""
    shown = landing(client, token)
    if shown.status_code != HTTPStatus.OK:
        return shown
    return client.post(
        paths.PASSWORD_OPEN, data={"token": token}, follow_redirects=False
    )


def save_password(
    client: TestClient, token: str | None, password: str, again: str | None = None
) -> Response:
    """The password sent with a link, opened first unless `token` is None,
    as when it is open already in this client."""
    if token is not None:
        opened = open_link(client, token)
        assert opened.status_code == HTTPStatus.SEE_OTHER, opened.status_code
    return client.post(
        paths.PASSWORD,
        data={
            "password": password,
            "password_again": password if again is None else again,
        },
        follow_redirects=False,
    )


def other_session(
    session: Session, admin: Admin, user_agent: str | None = None
) -> AdminSession:
    """Another session of theirs, as if signed in elsewhere."""
    return accounts.start_session(session, admin.id, user_agent, datetime.now(UTC))[0]


def code_typed_ago(session: Session, minutes: int, *, window_open: bool = True) -> None:
    """Every session's last code typed `minutes` ago, for a change to
    another administrator too, and a sensitive action done just now, so
    the window for other sensitive actions is open. Without window_open,
    nothing sensitive done since, as confirming leaves it."""
    typed = datetime.now(UTC) - timedelta(minutes=minutes)
    for row in session.scalars(select(AdminSession)):
        row.confirmed_at = row.account_confirmed_at = typed
        row.last_sensitive_at = datetime.now(UTC) if window_open else None
    session.flush()


def confirmed_long_ago(session: Session) -> None:
    """Every session's code typed longer ago than confirm_idle_minutes can
    be: the window has closed, whatever the setting."""
    code_typed_ago(session, CONFIRM_IDLE_MINUTES[1] + 1, window_open=False)
