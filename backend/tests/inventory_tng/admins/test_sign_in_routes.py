"""Administrators signing in (docs/decisions/0012): setup, the one sign-in
form, sessions, a new authenticator and confirming sensitive actions."""

import itertools
import math
import re
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Final, NoReturn

import pytest
from argon2 import PasswordHasher
from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import select
from sqlalchemy.orm import Session
from structlog.testing import capture_logs

from inventory_tng.admins import (
    accounts,
    authenticator_totp,
    guards,
    mail_messages,
    paths,
    sign_in_routes,
)
from inventory_tng.admins.accounts import (
    PASSWORDS_DIFFER,
    password_problems,
    username_problem,
)
from inventory_tng.admins.forms import NOT_THE_TOKEN, code_mismatch
from inventory_tng.core.masking import Masker
from inventory_tng.core.settings import RateLimits
from inventory_tng.models.admins import (
    AUTHENTICATOR_NAME_LENGTH,
    Admin,
    AdminSession,
    Authenticator,
    RecoveryCode,
)
from inventory_tng.models.labels import LABEL_ALPHABET
from inventory_tng.models.site_settings import PASSWORD_MIN_DEFAULT, SignInSettings
from inventory_tng.web.forms import name_up_to
from inventory_tng.web.navigation import retired_holding
from inventory_tng.web.typed_emails import NOT_AN_EMAIL, PLAIN_ONLY

from helpers.client_apps import app_of
from helpers.mail import SentMail
from helpers.markup import hidden_fields, read, shown_by_show_passwords, text
from helpers.other_digits import in_arabic_indic
from helpers.sign_in import (
    PASSWORD,
    TIME_STEP,
    TOTP_KEYS,
    app_clock,
    code,
    confirmed_long_ago,
    new_admin,
    opened,
    policy,
    recovery_codes,
    sign_in_with,
)
from helpers.stock import at_retired_van

TOKEN: Final = "t" * 40
NOW: Final = datetime(2026, 11, 2, 12, tzinfo=UTC)


@pytest.fixture
def client(make_client: Callable[..., TestClient]) -> TestClient:
    return make_client(setup_token=TOKEN)


def alert(response: Response) -> str:
    """The words of the page's first alert, if it has one."""
    alerts = read(response.text).all("*", role="alert")
    return alerts[0].text if alerts else ""


def hidden_key(response: Response) -> str:
    key = dict(hidden_fields(response.text))["key"]
    assert re.fullmatch("[A-Z2-7]{32}", key)
    return key


# Setup


def setup_form(key: str, **fields: str) -> dict[str, str]:
    return {
        "token": TOKEN,
        "username": "ada",
        "password": PASSWORD,
        "password_again": PASSWORD,
        "authenticator_name": "Phone",
        "key": key,
        "code": code(key),
    } | fields


def test_setup_makes_the_first_admin_signed_in_with_recovery_codes(
    client: TestClient, session: Session
) -> None:
    key = hidden_key(client.get(paths.SETUP))
    with app_clock() as at:
        form = setup_form(key, code=code(key, at))
        response = client.post(paths.SETUP, data=form)
    assert response.status_code == HTTPStatus.OK
    codes = recovery_codes(response.text)
    assert len(codes) == accounts.RECOVERY_CODES
    assert response.headers["cache-control"] == "no-store"
    admin = session.scalars(select(Admin)).one()
    assert admin.username == "ada"
    (authenticator,) = session.scalars(select(Authenticator)).all()
    assert opened(authenticator) == key
    # Signed in: the cookie opens the administrator pages.
    assert client.get(paths.HOME).status_code == HTTPStatus.OK
    # And setup is gone for good.
    assert client.get(paths.SETUP).status_code == HTTPStatus.NOT_FOUND
    assert (
        client.post(paths.SETUP, data=setup_form(key)).status_code
        == HTTPStatus.NOT_FOUND
    )


def test_setup_asks_for_the_shortest_password_the_settings_say(
    client: TestClient, session: Session
) -> None:
    """At least password_min_characters, read as the page is asked for:
    one shorter is refused, one that long is not (inventory-tng-0iix)."""
    accounts.sign_in_settings(session).password_min_characters = 20
    session.commit()
    shown = client.get(paths.SETUP)
    assert read(shown.text).one("input", name="password").get("minlength") == "20"
    key = hidden_key(shown)
    short = "s" * 19
    refused = client.post(
        paths.SETUP, data=setup_form(key, password=short, password_again=short)
    )
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert "Use at least 20 characters." in text(refused)
    enough = "e" * 20
    with app_clock() as at:
        form = setup_form(
            key, password=enough, password_again=enough, code=code(key, at)
        )
        assert client.post(paths.SETUP, data=form).status_code == HTTPStatus.OK


def test_setup_offers_to_show_both_passwords_typed(client: TestClient) -> None:
    """A Show passwords button beside the two boxes the first password is
    typed in, showing both (Ali, 2026-11-29, New York time)."""
    page = client.get(paths.SETUP).text
    assert shown_by_show_passwords(page) == {
        paths.SETUP: ["password", "password_again"]
    }


def test_setup_is_off_without_a_token(
    make_app: Callable[..., FastAPI],
) -> None:
    with TestClient(make_app()) as client:
        assert "Setup is off" in client.get(paths.SETUP).text
        refused = client.post(paths.SETUP, data=setup_form("A" * 32))
        assert refused.status_code == HTTPStatus.FORBIDDEN


def test_setup_refuses_a_wrong_token_then_too_many(client: TestClient) -> None:
    key = hidden_key(client.get(paths.SETUP))
    wrong = client.post(paths.SETUP, data=setup_form(key, token="x" * 40))
    assert wrong.status_code == HTTPStatus.BAD_REQUEST
    assert str(NOT_THE_TOKEN) in text(wrong)
    # The form keeps the key, so the app need not be set up again.
    assert hidden_key(wrong) == key
    for _ in range(9):
        client.post(paths.SETUP, data=setup_form(key, token="x" * 40))
    limited = client.post(paths.SETUP, data=setup_form(key))
    assert limited.status_code == HTTPStatus.TOO_MANY_REQUESTS


@pytest.mark.parametrize(
    ("fields", "problem"),
    [
        ({"username": "ada lovelace"}, username_problem("ada lovelace")),
        (
            {"password": "short", "password_again": "short"},
            password_problems("short", "short", PASSWORD_MIN_DEFAULT)["password"],
        ),
        ({"password_again": PASSWORD + "!"}, PASSWORDS_DIFFER),
        ({"email": "not an address"}, NOT_AN_EMAIL),
        ({"email": "jürgen@example.com"}, PLAIN_ONLY),
        ({"code": "000000"}, code_mismatch()),
        ({"code": ""}, code_mismatch()),
    ],
)
def test_setup_says_what_is_wrong(
    client: TestClient, session: Session, fields: dict[str, str], problem: str
) -> None:
    key = hidden_key(client.get(paths.SETUP))
    form = setup_form(key, **fields)
    if form["code"] == "000000" and code(key) == "000000":
        form["code"] = "111111"
    response = client.post(paths.SETUP, data=form)
    assert response.status_code == HTTPStatus.BAD_REQUEST
    assert str(problem) in text(response)
    assert hidden_key(response) == key
    assert session.scalars(select(Admin)).first() is None


def test_setup_without_totp_while_it_is_optional(
    client: TestClient, session: Session
) -> None:
    policy(session, "optional")
    key = hidden_key(client.get(paths.SETUP))
    response = client.post(paths.SETUP, data=setup_form(key, code=""))
    assert response.status_code == HTTPStatus.SEE_OTHER
    assert response.headers["location"] == paths.HOME
    assert session.scalars(select(Authenticator)).first() is None
    assert client.get(paths.HOME).status_code == HTTPStatus.OK


def test_setup_refuses_once_any_admin_exists_even_retired(
    client: TestClient, session: Session
) -> None:
    admin, _ = new_admin(session)
    admin.retired_at = NOW
    session.flush()
    assert client.get(paths.SETUP).status_code == HTTPStatus.NOT_FOUND
    with pytest.raises(accounts.TokenRefused):
        accounts.create_first_admin(
            session,
            username="eve",
            email=None,
            password=PASSWORD,
            authenticator_name="",
            totp_key="",
            step=None,
            user_agent=None,
            now=NOW,
            keys=TOTP_KEYS,
        )


# Signing in


def test_signing_in_with_all_three(client: TestClient, session: Session) -> None:
    _, key = new_admin(session)
    response = sign_in_with(client, key=key, next="/admin?x=1")
    assert response.status_code == HTTPStatus.SEE_OTHER
    assert response.headers["location"] == "/admin?x=1"
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie
    assert "Secure" in cookie
    assert "SameSite=lax" in cookie
    page = client.get(paths.HOME)
    assert page.status_code == HTTPStatus.OK
    assert read(page.text).all("strong", "ada")


def test_every_refusal_says_the_same(client: TestClient, session: Session) -> None:
    _, key = new_admin(session)
    refusals = [
        sign_in_with(client, "nobody", key=key),
        sign_in_with(client, password="wrong password here", key=key),
        sign_in_with(client, code="000000" if code(key) != "000000" else "111111"),
        sign_in_with(client),
    ]
    assert {response.status_code for response in refusals} == {HTTPStatus.BAD_REQUEST}
    assert {alert(response) for response in refusals} == {
        str(sign_in_routes.DID_NOT_MATCH)
    }
    assert guards.COOKIE not in client.cookies


def test_an_unknown_name_is_checked_against_a_password_all_the_same(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    checked: list[str] = []
    verify = PasswordHasher.verify

    def spy(hasher: PasswordHasher, hash: str, password: str) -> bool:
        checked.append(hash)
        return verify(hasher, hash, password)

    monkeypatch.setattr(PasswordHasher, "verify", spy)
    with pytest.raises(accounts.SignInRefused):
        accounts.sign_in(
            session,
            "nobody",
            PASSWORD,
            "",
            address="192.0.2.1",
            user_agent=None,
            now=NOW,
            keys=TOTP_KEYS,
            limits=RateLimits(),
        )
    assert len(checked) == 1


def test_a_code_works_once(client: TestClient, session: Session) -> None:
    _, key = new_admin(session)
    with app_clock() as at:
        once = code(key, at)
        assert sign_in_with(client, code=once).status_code == HTTPStatus.SEE_OTHER
        client.cookies.clear()
        assert sign_in_with(client, code=once).status_code == HTTPStatus.BAD_REQUEST


@pytest.mark.helper
def test_a_sign_in_held_up_past_a_time_step_still_signs_in(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The tests' sign-in does not depend on how long its request takes: a
    clock read a minute after the code was made, as on a busy machine, is
    held at the code's moment (app_clock; inventory-tng-tuie). The app's
    own window is tested on its clock in test_authenticator_totp.py."""
    _, key = new_admin(session)
    monkeypatch.setattr(
        guards, "_now", lambda: datetime.now(UTC) + timedelta(minutes=1)
    )
    assert sign_in_with(client, key=key).status_code == HTTPStatus.SEE_OTHER


@pytest.mark.helper
def test_forms_held_up_past_a_time_step_still_take_their_codes(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """So do setup, a new authenticator and confirming (inventory-tng-1101)."""
    monkeypatch.setattr(
        guards, "_now", lambda: datetime.now(UTC) + timedelta(minutes=1)
    )
    key = hidden_key(client.get(paths.SETUP))
    with app_clock() as at:
        form = setup_form(key, code=code(key, at))
        assert client.post(paths.SETUP, data=form).status_code == HTTPStatus.OK
    new_key = authenticator_totp.new_totp_key()
    with app_clock() as at:
        form = {
            "authenticator_name": "Laptop",
            "key": new_key,
            "code": code(new_key, at),
        }
        assert (
            client.post(paths.NEW_AUTHENTICATOR, data=form).status_code
            == HTTPStatus.SEE_OTHER
        )
    confirmed_long_ago(session)
    with app_clock() as at:
        confirm = {
            guards.CONFIRM_FIELD: code(key, at + TIME_STEP),
            "next": paths.HOME,
        }
        assert (
            client.post(paths.CONFIRM, data=confirm).status_code == HTTPStatus.SEE_OTHER
        )


def second_factor(session: Session, admin_id: int, typed: str) -> str | None:
    authenticators = accounts.locked_authenticators(session, admin_id)
    return accounts.check_second_factor(
        session, TOTP_KEYS, admin_id, authenticators, typed, NOW
    )


def test_an_earlier_code_is_refused_after_a_later_one(session: Session) -> None:
    admin, key = new_admin(session)
    assert key is not None
    later = second_factor(session, admin.id, code(key, NOW))
    assert later == "totp"
    earlier = code(key, NOW - timedelta(seconds=30))
    assert second_factor(session, admin.id, earlier) is None


def test_a_recovery_code_signs_in_once(client: TestClient, session: Session) -> None:
    admin, _ = new_admin(session)
    codes = accounts.make_recovery_codes(session, admin.id, NOW)
    with capture_logs() as logs:
        used = sign_in_with(client, code=codes[0].lower().replace("-", " "))
    assert used.status_code == HTTPStatus.SEE_OTHER
    assert any(line["event"] == "recovery code used" for line in logs)
    # Its hash went as it was used; used_at keeps it to one use.
    (used_code,) = session.scalars(
        select(RecoveryCode).where(RecoveryCode.used_at.is_not(None))
    )
    assert used_code.code_hash is None
    client.cookies.clear()
    assert sign_in_with(client, code=codes[0]).status_code == HTTPStatus.BAD_REQUEST
    assert sign_in_with(client, code=codes[1]).status_code == HTTPStatus.SEE_OTHER


def test_a_recovery_code_and_a_totp_code_typed_in_other_digits_are_taken(
    session: Session,
) -> None:
    """Digits of any script read as 0-9 in the code field, as the scan page
    reads them (inventory-tng-1sb9)."""
    admin, key = new_admin(session)
    codes = accounts.make_recovery_codes(session, admin.id, NOW)
    # Nearly every code has one of LABEL_ALPHABET's eight digits.
    with_digits = next(c for c in codes if any(ch.isdigit() for ch in c))
    assert second_factor(session, admin.id, in_arabic_indic(with_digits)) == (
        "recovery"
    )
    assert second_factor(session, admin.id, in_arabic_indic(code(key, NOW))) == "totp"


def test_a_recovery_code_used_is_told(
    make_client: Callable[..., TestClient], session: Session, sent_mail: SentMail
) -> None:
    client = make_client(mailer=sent_mail)
    admin, _ = new_admin(session, email="ada@example.org")
    codes = accounts.make_recovery_codes(session, admin.id, datetime.now(UTC))
    assert sign_in_with(client, code=codes[0]).status_code == HTTPStatus.SEE_OTHER
    (message,) = sent_mail
    assert message.kind == "recovery_code_used"
    assert mail_messages.codes_left(9) in message.body


def test_recovery_codes_are_long_and_easy_to_read(session: Session) -> None:
    """About 98 bits each, so their SHA-256 in a stolen database cannot be
    guessed back, from the label alphabet, which has no 0/O or 1/I/L."""
    admin, _ = new_admin(session)
    codes = accounts.make_recovery_codes(session, admin.id, NOW)
    assert len(set(codes)) == accounts.RECOVERY_CODES
    bits = math.log2(len(LABEL_ALPHABET)) * accounts.RECOVERY_CODE_LENGTH
    assert bits > 96  # noqa: PLR2004 - too many to guess back, as above
    for shown in codes:
        assert len(shown.replace("-", "")) == accounts.RECOVERY_CODE_LENGTH


def test_new_recovery_codes_void_the_old(session: Session) -> None:
    admin, _ = new_admin(session)
    old = accounts.make_recovery_codes(session, admin.id, NOW)
    accounts.make_recovery_codes(session, admin.id, NOW)
    assert second_factor(session, admin.id, old[0]) is None
    current = session.scalars(
        select(RecoveryCode).where(RecoveryCode.voided_at.is_(None))
    ).all()
    assert len(current) == accounts.RECOVERY_CODES
    voided = session.scalars(
        select(RecoveryCode.code_hash).where(RecoveryCode.voided_at.is_not(None))
    ).all()
    assert voided == [None] * accounts.RECOVERY_CODES


def test_without_totp_the_password_is_enough(
    client: TestClient, session: Session
) -> None:
    policy(session, "optional")
    new_admin(session, totp=False)
    assert sign_in_with(client).status_code == HTTPStatus.SEE_OTHER
    assert client.get(paths.HOME).status_code == HTTPStatus.OK


def test_required_totp_sends_an_admin_without_it_to_set_it_up(
    client: TestClient, session: Session
) -> None:
    new_admin(session, totp=False)
    assert sign_in_with(client).status_code == HTTPStatus.SEE_OTHER
    home = client.get(paths.HOME)
    assert home.headers["location"] == paths.NEW_AUTHENTICATOR
    form = client.get(paths.NEW_AUTHENTICATOR)
    assert "needs an authenticator app" in form.text
    key = hidden_key(form)
    with app_clock() as at:
        saved = client.post(
            paths.NEW_AUTHENTICATOR,
            data={"authenticator_name": "Phone", "key": key, "code": code(key, at)},
        )
    assert str(guards.RECOVERY_CODES_TITLE) in saved.text
    assert client.get(paths.HOME).status_code == HTTPStatus.OK


def test_a_sensitive_form_sends_one_without_required_totp_to_set_it_up_first(
    client: TestClient, session: Session
) -> None:
    """The guard on every administrator router (app.py) runs before the
    form's confirmation, so no code is asked for, or spent, first."""
    new_admin(session, totp=False)
    assert sign_in_with(client).status_code == HTTPStatus.SEE_OTHER
    confirmed_long_ago(session)
    sent = client.post(f"{paths.ACCOUNT}/sessions/end-others")
    assert sent.status_code == HTTPStatus.SEE_OTHER
    assert sent.headers["location"] == paths.NEW_AUTHENTICATOR


def from_many_addresses(
    make_client: Callable[..., TestClient], client: TestClient
) -> Iterator[TestClient]:
    """Clients of the same app, each from an address of its own."""
    for n in itertools.count(10):
        yield make_client(app_of(client), address=f"192.0.2.{n}")


def test_wrong_passwords_never_lock_an_admin_out(
    client: TestClient, session: Session, make_client: Callable[..., TestClient]
) -> None:
    """From many addresses, as an attacker would: only the address is
    limited, never the account."""
    _, key = new_admin(session)
    clients = from_many_addresses(make_client, client)
    for _ in range(20):
        sign_in_with(next(clients), password="wrong password here")
    assert sign_in_with(next(clients), key=key).status_code == HTTPStatus.SEE_OTHER


def test_wrong_codes_after_a_right_password_are_limited(
    client: TestClient, session: Session, make_client: Callable[..., TestClient]
) -> None:
    _, key = new_admin(session)
    wrong = "000000" if code(key) != "000000" else "111111"
    clients = from_many_addresses(make_client, client)
    for _ in range(10):
        sign_in_with(next(clients), code=wrong)
    limited = sign_in_with(next(clients), key=key)
    assert limited.status_code == HTTPStatus.TOO_MANY_REQUESTS
    assert str(guards.TOO_MANY) in alert(limited)


def test_every_attempt_counts_against_its_address(
    client: TestClient, session: Session
) -> None:
    """Counted before checking, so a burst cannot all slip under it."""
    _, key = new_admin(session)
    for _ in range(10):
        sign_in_with(client, "nobody")
    assert sign_in_with(client, key=key).status_code == HTTPStatus.TOO_MANY_REQUESTS


def test_the_limit_per_address_is_a_setting(
    make_client: Callable[..., TestClient],
    session: Session,
) -> None:
    _, key = new_admin(session)
    client = make_client(rate_limits=RateLimits(per_address=3))
    for _ in range(3):
        sign_in_with(client, "nobody")
    assert sign_in_with(client, key=key).status_code == HTTPStatus.TOO_MANY_REQUESTS


@pytest.mark.parametrize("target", ["//example.org/x", "https://example.org", "x"])
def test_sign_in_only_goes_on_to_this_site(
    client: TestClient, session: Session, target: str
) -> None:
    _, key = new_admin(session)
    response = sign_in_with(client, key=key, next=target)
    assert response.headers["location"] == paths.HOME


def test_a_page_sends_someone_signed_out_to_sign_in_and_back(
    make_client_without_database: Callable[..., TestClient],
) -> None:
    response = make_client_without_database().get("/admin?page=2")
    assert response.headers["location"] == "/admin/sign-in?next=/admin%3Fpage%3D2"


def signed_in_row(client: TestClient, session: Session) -> AdminSession:
    _, key = new_admin(session)
    sign_in_with(client, key=key)
    return session.scalars(select(AdminSession)).one()


def test_signing_out_ends_the_session(client: TestClient, session: Session) -> None:
    row = signed_in_row(client, session)
    cookie = client.cookies[guards.COOKIE]
    assert client.post(paths.SIGN_OUT).headers["location"] == paths.SIGN_IN
    assert row.ended_at is not None
    assert row.token_hash is None
    client.cookies.set(guards.COOKIE, cookie)
    assert client.get(paths.HOME).status_code == HTTPStatus.SEE_OTHER


def test_a_session_ends_when_it_expires(client: TestClient, session: Session) -> None:
    row = signed_in_row(client, session)
    row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    session.flush()
    assert client.get(paths.HOME).status_code == HTTPStatus.SEE_OTHER


def test_sessions_ended_lose_their_hashes(session: Session) -> None:
    admin, _ = new_admin(session)
    kept, _ = accounts.start_session(session, admin.id, None, NOW)
    ended, _ = accounts.start_session(session, admin.id, None, NOW)
    assert accounts.end_sessions(session, admin.id, NOW, keep=kept.id) == 1
    session.refresh(ended)
    assert (ended.ended_at, ended.token_hash) == (NOW, None)
    assert kept.token_hash is not None


def test_signing_out_a_session_already_ended_changes_nothing(
    session: Session,
) -> None:
    """Ended by another's sign-in after the guard found it: it keeps its
    end, as of its own time."""
    ada, _ = new_admin(session)
    ben, _ = new_admin(session, "ben")
    run_out, _ = accounts.start_session(session, ben.id, None, NOW)
    run_out.expires_at = NOW - timedelta(seconds=1)
    session.flush()
    accounts.start_session(session, ada.id, None, NOW)
    accounts.end_session(session, run_out, NOW)
    session.refresh(run_out)
    assert run_out.ended_at == run_out.expires_at


def test_a_sign_in_clears_every_administrators_run_out_sessions(
    session: Session,
) -> None:
    """Ended as of their own time, whoever signs in, so a session nobody
    ends keeps its hash only until someone signs in."""
    ada, _ = new_admin(session)
    ben, _ = new_admin(session, "ben")
    run_out, _ = accounts.start_session(session, ben.id, None, NOW)
    live, _ = accounts.start_session(session, ben.id, None, NOW)
    run_out.expires_at = NOW - timedelta(seconds=1)
    session.flush()
    accounts.start_session(session, ada.id, None, NOW)
    session.refresh(run_out)
    assert (run_out.ended_at, run_out.token_hash) == (run_out.expires_at, None)
    assert (live.ended_at, live.token_hash is not None) == (None, True)


def test_a_retired_admin_is_signed_out_and_cannot_sign_in(
    client: TestClient, session: Session
) -> None:
    row = signed_in_row(client, session)
    session.get_one(Admin, row.admin_id).retired_at = datetime.now(UTC)
    session.flush()
    assert client.get(paths.HOME).status_code == HTTPStatus.SEE_OTHER
    assert sign_in_with(client).status_code == HTTPStatus.BAD_REQUEST


def test_the_session_length_comes_from_the_settings(
    client: TestClient, session: Session
) -> None:
    session.get_one(SignInSettings, 1).session_days = 30
    row = signed_in_row(client, session)
    assert row.expires_at - row.created_at > timedelta(days=29)


# Confirming sensitive actions


@pytest.mark.parametrize(
    ("confirmed", "last_sensitive", "open_"),
    [
        (None, None, False),
        (NOW - timedelta(minutes=59), None, True),
        (NOW - timedelta(minutes=61), None, False),
        # Busy all day: still asked once confirm_hours have passed.
        (NOW - timedelta(hours=23), NOW - timedelta(minutes=5), True),
        (NOW - timedelta(hours=24), NOW - timedelta(minutes=5), False),
        # Idle since the last sensitive action.
        (NOW - timedelta(hours=3), NOW - timedelta(minutes=61), False),
    ],
)
def test_the_confirmation_window(
    session: Session,
    confirmed: datetime | None,
    last_sensitive: datetime | None,
    open_: bool,
) -> None:
    row = AdminSession(confirmed_at=confirmed, last_sensitive_at=last_sensitive)
    settings = session.get_one(SignInSettings, 1)
    assert accounts.confirmation_open(row, settings, NOW) is open_


def test_a_sensitive_page_asks_for_a_code_then_carries_on(
    client: TestClient, session: Session
) -> None:
    signed_in_row(client, session)
    authenticator = session.scalars(select(Authenticator)).one()
    key = opened(authenticator)
    # Signing in counts as confirming, so it goes straight through...
    assert client.get(paths.NEW_AUTHENTICATOR).status_code == HTTPStatus.OK
    # ...until the window closes. That does not sign anyone out.
    confirmed_long_ago(session)
    asked = client.get(paths.NEW_AUTHENTICATOR)
    assert asked.headers["location"] == (
        "/admin/confirm?next=/admin/authenticators/new"
    )
    assert client.get(paths.HOME).status_code == HTTPStatus.OK
    assert (
        "authenticator, or a recovery code"
        in client.get(asked.headers["location"]).text
    )
    # A wrong code is refused; the next step's code goes on.
    wrong = client.post(
        paths.CONFIRM, data={guards.CONFIRM_FIELD: "12345", "next": "/x"}
    )
    assert wrong.status_code == HTTPStatus.BAD_REQUEST
    with app_clock() as at:
        later = code(key, at + TIME_STEP)
        done = client.post(
            paths.CONFIRM,
            data={guards.CONFIRM_FIELD: later, "next": paths.NEW_AUTHENTICATOR},
        )
    assert done.headers["location"] == paths.NEW_AUTHENTICATOR
    assert client.get(paths.NEW_AUTHENTICATOR).status_code == HTTPStatus.OK


def test_a_form_asked_to_confirm_shows_the_navigations_badge(
    client: TestClient, session: Session
) -> None:
    """The page is drawn once the request's session has closed, so its
    badge is read as the form is held up (guards.ConfirmHere)."""
    signed_in_row(client, session)
    at_retired_van(session)
    confirmed_long_ago(session)
    held = client.post(paths.NEW_AUTHENTICATOR, data={"authenticator_name": "x"})
    assert held.status_code == HTTPStatus.FORBIDDEN
    assert f": {retired_holding(1)}" in text(held)


def test_without_totp_the_password_confirms(
    client: TestClient, session: Session
) -> None:
    policy(session, "optional")
    new_admin(session, totp=False)
    sign_in_with(client)
    row = session.scalars(select(AdminSession)).one()
    confirmed_long_ago(session)
    assert "Your password" in client.get(paths.CONFIRM).text
    wrong = client.post(paths.CONFIRM, data={guards.CONFIRM_FIELD: "nope"})
    assert alert(wrong) == guards.NOT_YOUR_PASSWORD
    assert (
        client.post(paths.CONFIRM, data={guards.CONFIRM_FIELD: PASSWORD}).status_code
        == HTTPStatus.SEE_OTHER
    )
    assert row.confirmed_at is not None
    assert row.confirmed_at > datetime.now(UTC) - timedelta(minutes=1)


def test_a_second_authenticator_needs_its_own_name(
    client: TestClient, session: Session
) -> None:
    signed_in_row(client, session)
    key = hidden_key(client.get(paths.NEW_AUTHENTICATOR))
    taken = client.post(
        paths.NEW_AUTHENTICATOR,
        data={"authenticator_name": "phone", "key": key, "code": code(key)},
    )
    assert str(guards.NAME_TAKEN) in text(taken)
    with app_clock() as at:
        added = client.post(
            paths.NEW_AUTHENTICATOR,
            data={"authenticator_name": "Laptop", "key": key, "code": code(key, at)},
        )
    # Not the first, so no new recovery codes.
    assert added.headers["location"] == paths.HOME
    authenticators = session.scalars(select(Authenticator)).all()
    assert len(authenticators) == 2  # noqa: PLR2004 - the first and Laptop


def test_a_new_authenticator_needs_a_name(client: TestClient, session: Session) -> None:
    signed_in_row(client, session)
    key = hidden_key(client.get(paths.NEW_AUTHENTICATOR))
    with app_clock() as at:
        blank = client.post(
            paths.NEW_AUTHENTICATOR,
            data={"authenticator_name": " ", "key": key, "code": code(key, at)},
        )
    assert blank.status_code == HTTPStatus.BAD_REQUEST
    assert name_up_to(AUTHENTICATOR_NAME_LENGTH[1]) in text(blank)
    assert len(session.scalars(select(Authenticator)).all()) == 1


def test_a_name_taken_meanwhile_is_refused_by_its_index(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Free when looked at, taken by the time it is added."""
    signed_in_row(client, session)
    monkeypatch.setattr(accounts, "authenticator_named", lambda *_: False)
    key = hidden_key(client.get(paths.NEW_AUTHENTICATOR))
    with app_clock() as at:
        taken = client.post(
            paths.NEW_AUTHENTICATOR,
            data={"authenticator_name": "phone", "key": key, "code": code(key, at)},
        )
    assert taken.status_code == HTTPStatus.BAD_REQUEST
    assert str(guards.NAME_TAKEN) in text(taken)
    assert len(session.scalars(select(Authenticator)).all()) == 1


# Cross-site requests


def test_a_cross_site_sign_in_is_refused(client: TestClient, session: Session) -> None:
    _, key = new_admin(session)
    response = client.post(
        paths.SIGN_IN,
        data={"username": "ada", "password": PASSWORD, "code": code(key)},
        headers={"sec-fetch-site": "cross-site"},
    )
    assert response.status_code == HTTPStatus.FORBIDDEN
    assert guards.COOKIE not in client.cookies


def test_signing_in_logs_ids_the_masker_keeps(
    client: TestClient, session: Session
) -> None:
    _, key = new_admin(session)
    with capture_logs() as logs:
        sign_in_with(client, key=key)
    (line,) = [line for line in logs if line["event"] == "signed in"]
    kept = Masker().fields(line)
    assert kept["admin_id"] == line["admin_id"]
    assert kept["sign_in_id"] == line["sign_in_id"]
    assert "ada" not in str(line)


def test_losing_the_race_to_set_up_shows_not_found(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Someone else finished first while this one waited for the lock, which
    create_first_admin refuses (test_setup_refuses_once_any_admin_exists)."""
    key = hidden_key(client.get(paths.SETUP))

    def lost(*_args: object, **_kwargs: object) -> NoReturn:
        raise accounts.TokenRefused("closed")

    monkeypatch.setattr(accounts, "create_first_admin", lost)
    assert (
        client.post(paths.SETUP, data=setup_form(key)).status_code
        == HTTPStatus.NOT_FOUND
    )


def test_viewing_a_sensitive_page_keeps_nothing_open(
    client: TestClient, session: Session
) -> None:
    row = signed_in_row(client, session)
    client.get(paths.NEW_AUTHENTICATOR)
    assert row.last_sensitive_at is None


def test_a_rate_limited_confirmation_says_so(
    client: TestClient, session: Session
) -> None:
    signed_in_row(client, session)
    for _ in range(10):
        client.post(paths.CONFIRM, data={guards.CONFIRM_FIELD: "nope"})
    limited = client.post(paths.CONFIRM, data={guards.CONFIRM_FIELD: "nope"})
    assert limited.status_code == HTTPStatus.TOO_MANY_REQUESTS
    assert str(guards.TOO_MANY) in alert(limited)


def test_the_limit_per_account_is_a_setting(
    make_client: Callable[..., TestClient],
    session: Session,
) -> None:
    """The code typed to sign in counts, then two wrong ones."""
    client = make_client(rate_limits=RateLimits(per_account=3))
    signed_in_row(client, session)
    for _ in range(2):
        client.post(paths.CONFIRM, data={guards.CONFIRM_FIELD: "nope"})
    limited = client.post(paths.CONFIRM, data={guards.CONFIRM_FIELD: "nope"})
    assert limited.status_code == HTTPStatus.TOO_MANY_REQUESTS


def test_the_cookie_lasts_as_long_as_the_session(
    client: TestClient, session: Session
) -> None:
    _, key = new_admin(session)
    response = sign_in_with(client, key=key)
    row = session.scalars(select(AdminSession)).one()
    expires = row.expires_at.astimezone(UTC).strftime("%a, %d %b %Y %H:%M:%S GMT")
    assert f"expires={expires}" in response.headers["set-cookie"]


def test_a_session_unseen_a_while_is_marked_seen(
    admin_client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On the side pool, in a transaction of its own (db/sessions.record_last_seen)."""
    seen: list[tuple[object, int]] = []
    monkeypatch.setattr(
        guards,
        "record_last_seen",
        lambda database, _model, row_id, _now: seen.append((database, row_id)),
    )
    (row,) = session.scalars(select(AdminSession)).all()
    row.last_seen_at = datetime.now(UTC) - accounts.SEEN_EVERY - timedelta(seconds=1)
    session.flush()
    admin_client.get(paths.HOME)
    app = app_of(admin_client)
    assert seen == [(app.state.db, row.id)]
