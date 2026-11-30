"""The recovery token (admins/password_link_routes.py, docs/decisions/0012): a
locked-out administrator gets back in with a settings change and a browser."""

from collections.abc import Callable
from datetime import UTC, datetime
from http import HTTPStatus
from typing import Final

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from inventory_tng.admins import accounts, paths
from inventory_tng.admins.password_link_routes import COOKIE, REFUSED
from inventory_tng.admins.paths import RECOVER
from inventory_tng.core.settings import RateLimits, Settings, SettingsError
from inventory_tng.models.admins import PasswordLink

from helpers.mail import NO_MAIL, SentMail
from helpers.markup import text
from helpers.rows import history
from helpers.sign_in import choose_password, link_hashes, new_admin, sign_in_with

TOKEN: Final = "the operator's recovery token, long enough"
NEW_PASSWORD: Final = "a long passphrase of their own"


@pytest.fixture
def client(make_client: Callable[..., TestClient], sent_mail: SentMail) -> TestClient:
    return make_client(recovery_token=TOKEN, mailer=sent_mail)


def test_a_locked_out_administrator_gets_back_in(
    client: TestClient, session: Session, sent_mail: SentMail
) -> None:
    ada, _ = new_admin(session, email="ada@example.org")
    theirs = accounts.start_session(session, ada.id, None, datetime.now(UTC))[0]
    made = client.post(RECOVER, data={"token": TOKEN, "username": "ADA"})
    assert made.status_code == HTTPStatus.SEE_OTHER
    # Opened already: no token in any address.
    assert made.headers["location"] == paths.PASSWORD
    assert COOKIE in made.cookies
    done = choose_password(client, None, NEW_PASSWORD)
    assert done.status_code == HTTPStatus.SEE_OTHER
    assert accounts.check_password(session, ada.id, NEW_PASSWORD)
    assert theirs.ended_at is not None
    assert not accounts.uses_totp(session, ada.id)
    # Signing in asks for a new authenticator, as TOTP is required.
    assert sign_in_with(client, "ada", NEW_PASSWORD).status_code == HTTPStatus.SEE_OTHER
    assert client.get(paths.HOME).headers["location"] == paths.NEW_AUTHENTICATOR
    assert "recovery_link_made" in [m.kind for m in sent_mail]
    made_row = history(session, "password_link")[0]
    assert made_row.actor == "system:recovery"
    assert made_row.new_row is not None
    assert "recovery_token_hash" not in made_row.new_row


def test_each_token_works_once(client: TestClient, session: Session) -> None:
    new_admin(session)
    assert (
        client.post(RECOVER, data={"token": TOKEN, "username": "ada"}).status_code
        == HTTPStatus.SEE_OTHER
    )
    again = client.post(RECOVER, data={"token": TOKEN, "username": "ada"})
    assert again.status_code == HTTPStatus.BAD_REQUEST
    assert str(REFUSED["used"][1]) in text(again)
    assert len(session.scalars(select(PasswordLink)).all()) == 1


def test_a_token_used_up_still_works_once(client: TestClient, session: Session) -> None:
    """Using its link clears the link's own hashes but keeps the recovery
    token's, so the token is still refused."""
    new_admin(session)
    client.post(RECOVER, data={"token": TOKEN, "username": "ada"})
    assert choose_password(client, None, NEW_PASSWORD).status_code == (
        HTTPStatus.SEE_OTHER
    )
    link = session.scalars(select(PasswordLink)).one()
    assert link_hashes(link) == (None, None)
    assert link.recovery_token_hash is not None
    again = client.post(RECOVER, data={"token": TOKEN, "username": "ada"})
    assert again.status_code == HTTPStatus.BAD_REQUEST
    assert str(REFUSED["used"][1]) in text(again)


@pytest.mark.parametrize(
    ("form", "words"),
    [
        ({"token": "not it", "username": "ada"}, REFUSED["bad_token"][1]),
        ({"token": TOKEN, "username": "ben"}, REFUSED["no_admin"][1]),
    ],
)
def test_what_is_refused(
    client: TestClient, session: Session, form: dict[str, str], words: object
) -> None:
    new_admin(session)
    refused = client.post(RECOVER, data=form)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert str(words) in text(refused)
    assert session.scalars(select(PasswordLink)).first() is None


def test_tries_are_limited(client: TestClient, session: Session) -> None:
    new_admin(session)
    statuses = [
        client.post(RECOVER, data={"token": "wrong", "username": "ada"}).status_code
        for _ in range(11)
    ]
    assert statuses[-1] == HTTPStatus.TOO_MANY_REQUESTS


def test_without_the_setting_there_is_no_page(
    make_client_without_database: Callable[..., TestClient],
) -> None:
    client = make_client_without_database()
    assert client.get(RECOVER).status_code == HTTPStatus.NOT_FOUND
    assert (
        client.post(RECOVER, data={"token": TOKEN}).status_code == HTTPStatus.NOT_FOUND
    )


def test_the_page_is_there_with_the_setting(
    make_client_without_database: Callable[..., TestClient], sent_mail: SentMail
) -> None:
    client = make_client_without_database(recovery_token=TOKEN, mailer=sent_mail)
    assert client.get(RECOVER).status_code == HTTPStatus.OK


def test_a_short_token_is_refused() -> None:
    with pytest.raises(SettingsError, match="RECOVERY_TOKEN"):
        Settings.from_environ(
            {"DATABASE_URL": "postgresql://x/y", "RECOVERY_TOKEN": "short"}
        )


def test_two_at_once_make_one_link(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both pass the used check before either writes: the unique index
    refuses the second, as "used", not as an error."""
    new_admin(session)
    now = datetime.now(UTC)
    accounts.recover(
        session, TOKEN, TOKEN, "ada", "192.0.2.91", now, NO_MAIL, RateLimits()
    )
    monkeypatch.setattr(accounts, "exists_where", lambda *_: False)
    with pytest.raises(accounts.TokenRefused) as refused:
        accounts.recover(
            session, TOKEN, TOKEN, "ada", "192.0.2.91", now, NO_MAIL, RateLimits()
        )
    assert refused.value.reason == "used"
    assert len(session.scalars(select(PasswordLink)).all()) == 1
