"""Password links: asked for by mail, or made by another administrator,
opened on their Continue page and used on the password page
(docs/decisions/0012)."""

import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from http import HTTPStatus
from http.cookies import SimpleCookie
from typing import Final

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from structlog.testing import capture_logs

from inventory_tng.admins import accounts, paths
from inventory_tng.admins.password_link_routes import (
    ASKED,
    COOKIE,
    PASSWORD_SET_NOTICE,
    TITLES,
)
from inventory_tng.models.admins import (
    Admin,
    AdminSession,
    PasswordLink,
    PasswordLinkKind,
)

from helpers.mail import NO_MAIL, SITE_MAIL, SentMail
from helpers.markup import hidden_fields, read, text
from helpers.rows import add
from helpers.sign_in import (
    TOTP_KEYS,
    choose_password,
    landing,
    link_hashes,
    new_admin,
    open_link,
    password_link,
    policy,
    sign_in_with,
    token_of,
)

NEW_PASSWORD: Final = "a brand new long passphrase"


@pytest.fixture
def client(make_client: Callable[..., TestClient], sent_mail: SentMail) -> TestClient:
    return make_client(mailer=sent_mail)


def with_email(session: Session) -> tuple[Admin, str | None]:
    return new_admin(session, email="ada@example.org")


def ask(client: TestClient, username: str = "ada", **headers: str) -> str:
    response = client.post(paths.FORGOT, data={"username": username}, headers=headers)
    assert response.status_code == HTTPStatus.OK
    return text(response)


def the_link(sent: SentMail) -> str:
    (message,) = sent
    match = re.search(r"https://\S+", message.body)
    assert match is not None
    return match.group(0)


# Emailed resets


def test_an_emailed_link_resets_the_password(
    client: TestClient, session: Session, sent_mail: SentMail
) -> None:
    admin, key = with_email(session)
    sign_in_with(client, key=key)
    signed_in = session.query(AdminSession).one()
    assert str(ASKED) in ask(client)
    link = the_link(sent_mail)
    assert link.startswith(f"{SITE_MAIL.site_url}{paths.PASSWORD}?token=")
    assert sent_mail[0].to == "ada@example.org"

    landing = client.get(link.removeprefix(SITE_MAIL.site_url))
    assert landing.status_code == HTTPStatus.OK
    done = choose_password(client, token_of(link), NEW_PASSWORD)
    assert done.headers["location"] == f"{paths.SIGN_IN}?notice=password_set"
    assert str(PASSWORD_SET_NOTICE) in text(client.get(done.headers["location"]))
    assert signed_in.ended_at is not None
    assert accounts.check_password(session, admin.id, NEW_PASSWORD)
    # The owner is told.
    assert [m.kind for m in sent_mail] == ["reset_link", "password_changed"]
    # TOTP is still asked for.
    client.cookies.clear()
    assert (
        sign_in_with(client, password=NEW_PASSWORD).status_code
        == HTTPStatus.BAD_REQUEST
    )
    again = sign_in_with(client, password=NEW_PASSWORD, key=key, later=True)
    assert again.status_code == HTTPStatus.SEE_OTHER


def test_the_answer_is_the_same_for_anyone(
    client: TestClient, session: Session, sent_mail: SentMail
) -> None:
    new_admin(session, "ben")  # No email.
    answers = {ask(client, "ben"), ask(client, "nobody")}
    with_email(session)
    answers.add(ask(client, "ada"))
    assert len(answers) == 1
    assert [m.to for m in sent_mail] == ["ada@example.org"]


def test_a_link_works_once(
    client: TestClient, session: Session, sent_mail: SentMail
) -> None:
    with_email(session)
    ask(client)
    token = token_of(the_link(sent_mail))
    assert choose_password(client, token, NEW_PASSWORD).status_code == (
        HTTPStatus.SEE_OTHER
    )
    again = choose_password(client, None, NEW_PASSWORD)
    assert again.status_code == HTTPStatus.NOT_FOUND
    assert "has been used" in text(client.get(paths.PASSWORD, params={"token": token}))


def test_a_newer_link_voids_the_older(
    client: TestClient, session: Session, sent_mail: SentMail
) -> None:
    with_email(session)
    ask(client)
    ask(client)
    older, newer = (token_of(re.findall(r"https://\S+", m.body)[0]) for m in sent_mail)
    assert landing(client, older).status_code == HTTPStatus.NOT_FOUND
    assert landing(client, newer).status_code == HTTPStatus.OK


def test_an_expired_link_does_not_work(
    client: TestClient, session: Session, sent_mail: SentMail
) -> None:
    with_email(session)
    ask(client)
    token = token_of(the_link(sent_mail))
    link = session.query(PasswordLink).one()
    assert link.expires_at - link.created_at <= timedelta(hours=1, seconds=5)
    link.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    session.flush()
    assert landing(client, token).status_code == HTTPStatus.NOT_FOUND


def test_the_link_never_comes_from_the_requests_host(
    client: TestClient, session: Session, sent_mail: SentMail
) -> None:
    """Whoever sends the request chooses its Host: a link built from it
    could send the token to their site."""
    with_email(session)
    ask(client, host="evil.example")
    assert the_link(sent_mail).startswith(SITE_MAIL.site_url)


def test_a_short_password_is_refused_and_the_link_kept(
    client: TestClient, session: Session, sent_mail: SentMail
) -> None:
    with_email(session)
    ask(client)
    token = token_of(the_link(sent_mail))
    short = choose_password(client, token, "short")
    assert short.status_code == HTTPStatus.BAD_REQUEST
    assert client.get(paths.PASSWORD).status_code == HTTPStatus.OK


def test_asking_is_rate_limited(
    client: TestClient, session: Session, sent_mail: SentMail
) -> None:
    with_email(session)
    for _ in range(10):
        ask(client, "nobody")
    limited = client.post(paths.FORGOT, data={"username": "ada"})
    assert limited.status_code == HTTPStatus.TOO_MANY_REQUESTS
    assert sent_mail == []


def test_without_mail_there_is_no_emailed_reset(
    make_app: Callable[..., FastAPI],
) -> None:
    with TestClient(make_app(), base_url="https://testserver") as client:
        assert "Forgot your password?" not in text(client.get(paths.SIGN_IN))
        assert "isn't set up here" in text(client.get(paths.FORGOT))
        refused = client.post(paths.FORGOT, data={"username": "ada"})
        assert refused.status_code == HTTPStatus.NOT_FOUND


def test_the_sign_in_page_offers_it_with_mail(
    make_client_without_database: Callable[..., TestClient], sent_mail: SentMail
) -> None:
    client = make_client_without_database(mailer=sent_mail)
    assert "Forgot your password?" in text(client.get(paths.SIGN_IN))


def test_the_forgot_page_shows_no_notice_from_the_address(
    client: TestClient,
) -> None:
    """Its notice is only its own answer: one the address names would hide
    the form, as though a link were on its way."""
    page = text(client.get(f"{paths.FORGOT}?notice=password_set"))
    assert str(PASSWORD_SET_NOTICE) not in page
    assert "Send the link" in page


# Links another administrator makes (inventory-tng-8i4.12.4 makes them from
# a page; the password page already does what each says)


def made_link(session: Session, admin: Admin) -> str:
    """A reset another administrator made, which removed the password and
    authenticators already."""
    colleague, _ = new_admin(session, "colleague")
    _, token, _ = accounts.reset_admin_sign_in(
        session, admin.id, colleague.id, datetime.now(UTC), NO_MAIL
    )
    return token


def test_a_made_link_sets_a_password_and_tells_the_owner(
    client: TestClient, session: Session, sent_mail: SentMail
) -> None:
    """Its password went when it was made, so none is "changed": told anyway."""
    admin, _ = with_email(session)
    token = made_link(session, admin)
    done = choose_password(client, token, NEW_PASSWORD)
    assert done.status_code == HTTPStatus.SEE_OTHER
    assert accounts.check_password(session, admin.id, NEW_PASSWORD)
    assert not accounts.uses_totp(session, admin.id)
    assert [m.kind for m in sent_mail] == ["password_changed"]


def test_a_made_link_asks_for_an_authenticator_only_while_required(
    client: TestClient, session: Session
) -> None:
    admin, _ = with_email(session)
    open_link(client, made_link(session, admin))
    asked = "Set up a new authenticator"
    assert asked in text(client.get(paths.PASSWORD))
    policy(session, "optional")
    assert asked not in text(client.get(paths.PASSWORD))


def test_an_authenticator_added_after_a_reset_goes_when_its_link_is_used(
    client: TestClient, session: Session
) -> None:
    """From a session cut off by the reset whose request was already under
    way: the owner must not meet a thief's authenticator at sign-in."""
    admin, _ = with_email(session)
    token = made_link(session, admin)
    accounts.add_authenticator(session, TOTP_KEYS, admin.id, "thief", "KEY", 0)
    done = choose_password(client, token, NEW_PASSWORD)
    assert done.status_code == HTTPStatus.SEE_OTHER
    assert not accounts.uses_totp(session, admin.id)


def test_asking_by_mail_never_undoes_a_reset_another_made(
    client: TestClient, session: Session, sent_mail: SentMail
) -> None:
    """With the authenticators gone too, a mailbox alone would be enough."""
    admin, _ = with_email(session)
    token = made_link(session, admin)
    ask(client)
    assert sent_mail == []
    assert landing(client, token).status_code == HTTPStatus.OK
    # One asked for just as the reset was made, so not voided by it, fails.
    emailed = password_link(session, admin)
    assert accounts.find_password_link(session, emailed, datetime.now(UTC)) is None


def test_mail_to_one_account_is_limited_whoever_asks(
    client: TestClient,
    session: Session,
    sent_mail: SentMail,
    make_client: Callable[..., TestClient],
) -> None:
    with_email(session)
    for n in range(5):
        ask(make_client(client.app, address=f"192.0.2.{10 + n}"))
    assert len(sent_mail) == accounts.EMAILED_PER_ACCOUNT.amount


def test_using_password_links_is_rate_limited(
    client: TestClient, session: Session, sent_mail: SentMail
) -> None:
    """Per address, opening and using together, counted before the link is
    looked up."""
    with_email(session)
    ask(client)
    open_link(client, token_of(the_link(sent_mail)))
    short = {"password": "short", "password_again": "short"}
    for _ in range(9):
        client.post(paths.PASSWORD, data=short)
    limited = client.post(paths.PASSWORD, data=short)
    assert limited.status_code == HTTPStatus.TOO_MANY_REQUESTS
    assert "Too many tries" in text(limited)
    # With no link open, there is no form to say it on.
    client.cookies.clear()
    gone = client.post(paths.PASSWORD, data=short)
    assert gone.status_code == HTTPStatus.NOT_FOUND


def test_opening_password_links_is_rate_limited(
    client: TestClient, session: Session
) -> None:
    admin, _ = with_email(session)
    ben, _ = new_admin(session, "ben", email="ben@example.org")
    opened = password_link(session, ben)
    open_link(client, opened)
    for _ in range(9):
        client.post(paths.PASSWORD_OPEN, data={"token": "no such token"})
    token = password_link(session, admin)
    limited = client.post(paths.PASSWORD_OPEN, data={"token": token})
    assert limited.status_code == HTTPStatus.TOO_MANY_REQUESTS
    assert COOKIE not in limited.cookies
    # Its Continue button is still there to try again.
    assert "Continue" in text(limited)
    unknown = client.post(paths.PASSWORD_OPEN, data={"token": "no such token"})
    assert unknown.status_code == HTTPStatus.NOT_FOUND
    again = client.post(paths.PASSWORD_OPEN, data={"token": opened})
    assert "This link was opened already" in text(again)


# Opening a link: its token traded for a handle in a cookie


def test_the_address_shows_only_a_continue_page(
    client: TestClient, session: Session
) -> None:
    """A mail scanner that follows it uses nothing up, nor gets a cookie."""
    admin, _ = with_email(session)
    token = password_link(session, admin)
    for _ in range(2):
        shown = landing(client, token)
        assert shown.status_code == HTTPStatus.OK
        assert "set-cookie" not in shown.headers
        assert "Continue opens this link here, on this device, once" in text(shown)
    (link,) = session.query(PasswordLink).all()
    assert link.opened_at is None


def test_opening_sends_the_browser_to_an_address_with_no_token(
    client: TestClient, session: Session
) -> None:
    admin, _ = with_email(session)
    token = password_link(session, admin)
    opened = open_link(client, token)
    assert opened.status_code == HTTPStatus.SEE_OTHER
    assert opened.headers["location"] == paths.PASSWORD
    form = client.get(paths.PASSWORD)
    assert form.status_code == HTTPStatus.OK
    assert token not in form.text
    assert "token" not in dict(hidden_fields(form.text))


def test_the_address_is_refused_once_opened(
    client: TestClient,
    session: Session,
    make_client: Callable[..., TestClient],
) -> None:
    """Opened again here, in a second tab, or by whoever it was forwarded
    to: said so, with no cookie."""
    admin, _ = with_email(session)
    token = password_link(session, admin)
    open_link(client, token)
    elsewhere = make_client(client.app)
    for browser in (client, elsewhere):
        again = landing(browser, token)
        assert again.status_code == HTTPStatus.NOT_FOUND
        assert "This link was opened already" in text(again)
        posted = browser.post(paths.PASSWORD_OPEN, data={"token": token})
        assert posted.status_code == HTTPStatus.NOT_FOUND
        assert "This link was opened already" in text(posted)
        assert COOKIE not in posted.cookies
    # Only the browser that opened it can choose the password.
    assert elsewhere.get(paths.PASSWORD).status_code == HTTPStatus.NOT_FOUND
    refused = choose_password(elsewhere, None, NEW_PASSWORD)
    assert refused.status_code == HTTPStatus.NOT_FOUND
    done = choose_password(client, None, NEW_PASSWORD)
    assert done.status_code == HTTPStatus.SEE_OTHER
    assert accounts.check_password(session, admin.id, NEW_PASSWORD)


def test_the_handles_cookie_is_kept_to_the_page(
    client: TestClient, session: Session
) -> None:
    admin, _ = with_email(session)
    before = datetime.now(UTC)
    opened = open_link(client, password_link(session, admin))
    cookie = SimpleCookie(opened.headers["set-cookie"])[COOKIE]
    assert cookie["httponly"] is True
    assert cookie["secure"] is True
    assert cookie["samesite"] == "strict"
    assert cookie["path"] == paths.PASSWORD
    expires = parsedate_to_datetime(cookie["expires"])
    assert expires <= before + accounts.HANDLE_LIFETIME + timedelta(seconds=5)
    assert expires >= before + accounts.HANDLE_LIFETIME - timedelta(seconds=5)
    # Cleared once the password is set.
    done = choose_password(client, None, NEW_PASSWORD)
    cleared = SimpleCookie(done.headers["set-cookie"])[COOKIE]
    assert cleared.value == ""
    assert cleared["path"] == paths.PASSWORD


def test_the_cookie_lasts_no_longer_than_its_link(
    client: TestClient, session: Session
) -> None:
    admin, _ = with_email(session)
    token = password_link(session, admin)
    link = session.query(PasswordLink).one()
    link.expires_at = datetime.now(UTC) + timedelta(minutes=5)
    session.flush()
    opened = open_link(client, token)
    expires = parsedate_to_datetime(
        SimpleCookie(opened.headers["set-cookie"])[COOKIE]["expires"]
    )
    assert abs(expires - link.expires_at) < timedelta(seconds=2)


def test_the_handle_stops_working_in_time(client: TestClient, session: Session) -> None:
    admin, _ = with_email(session)
    open_link(client, password_link(session, admin))
    link = session.query(PasswordLink).one()
    assert link.opened_at is not None
    link.opened_at -= accounts.HANDLE_LIFETIME + timedelta(seconds=1)
    session.flush()
    assert client.get(paths.PASSWORD).status_code == HTTPStatus.NOT_FOUND
    late = choose_password(client, None, NEW_PASSWORD)
    assert late.status_code == HTTPStatus.NOT_FOUND
    assert not accounts.check_password(session, admin.id, NEW_PASSWORD)


def test_a_link_opened_longer_ago_than_its_handle_lasts_does_not_work(
    client: TestClient, session: Session
) -> None:
    """Its address no longer says to carry on, as nothing can, and the
    cookie that no longer works is removed."""
    admin, _ = with_email(session)
    token = password_link(session, admin)
    open_link(client, token)
    link = session.query(PasswordLink).one()
    assert link.opened_at is not None
    link.opened_at -= accounts.HANDLE_LIFETIME + timedelta(seconds=1)
    session.flush()
    again = landing(client, token)
    assert again.status_code == HTTPStatus.NOT_FOUND
    assert "This link doesn't work" in text(again)
    posted = client.post(paths.PASSWORD_OPEN, data={"token": token})
    assert "This link doesn't work" in text(posted)
    form = client.get(paths.PASSWORD)
    assert form.status_code == HTTPStatus.NOT_FOUND
    cleared = SimpleCookie(form.headers["set-cookie"])[COOKIE]
    assert cleared.value == ""
    assert cleared["path"] == paths.PASSWORD
    assert COOKIE not in client.cookies


@pytest.mark.parametrize(
    ("kind", "asks_by_mail"),
    [("emailed", True), ("invite", False), ("reset", False), ("restore", False)],
)
def test_opened_already_says_who_can_make_a_new_link(
    client: TestClient,
    session: Session,
    make_client: Callable[..., TestClient],
    kind: PasswordLinkKind,
    asks_by_mail: bool,
) -> None:
    """Asking by mail replaces only an emailed link, and makes none for an
    account with no password, so only an emailed one's page offers it."""
    admin, _ = new_admin(session, "ada", email="ada@example.org")
    made_by = None if kind == "emailed" else new_admin(session, "colleague")[0]
    token = password_link(session, admin, kind, made_by=made_by)
    open_link(make_client(client.app), token)
    shown = landing(client, token)
    assert "This link was opened already" in text(shown)
    hrefs = [a.get("href") for a in read(shown.text).all("a")]
    assert (paths.FORGOT in hrefs) is asks_by_mail
    assert ("ask whoever gave you the link" in text(shown)) is not asks_by_mail


def test_a_link_voided_once_opened_stops_working(
    client: TestClient, session: Session
) -> None:
    """Another administrator resetting the account meanwhile wins."""
    admin, _ = with_email(session)
    open_link(client, password_link(session, admin))
    made_link(session, admin)
    assert choose_password(client, None, NEW_PASSWORD).status_code == (
        HTTPStatus.NOT_FOUND
    )


@pytest.mark.parametrize("kind", ["invite", "emailed", "reset", "restore"])
def test_each_kind_has_its_heading(
    client: TestClient, session: Session, kind: PasswordLinkKind
) -> None:
    admin, _ = new_admin(session, "ada", email="ada@example.org")
    made_by = None if kind == "emailed" else new_admin(session, "colleague")[0]
    token = password_link(session, admin, kind, made_by=made_by)
    title = str(TITLES[kind])
    assert read(landing(client, token).text).one("h1").text == title
    open_link(client, token)
    assert read(client.get(paths.PASSWORD).text).one("h1").text == title


def test_the_pages_are_never_cached(client: TestClient, session: Session) -> None:
    admin, _ = with_email(session)
    token = password_link(session, admin)
    pages = [landing(client, token), open_link(client, token)]
    pages += [client.get(paths.PASSWORD), landing(client, token)]
    pages.append(landing(client, "no such token"))
    for shown in pages:
        assert shown.headers["cache-control"] == "no-store", shown.url


def test_no_log_holds_the_token_or_the_handle(
    client: TestClient, session: Session
) -> None:
    """The link's id and kind are logged as it is opened, refused and used;
    never what opens it."""
    admin, _ = with_email(session)
    token = password_link(session, admin)
    with capture_logs() as logs:
        open_link(client, token)
        handle = client.cookies[COOKIE]
        landing(client, token)
        choose_password(client, None, NEW_PASSWORD)
    events = {entry["event"]: entry for entry in logs}
    link = session.query(PasswordLink).one()
    for event in (
        "password link opened",
        "password link used",
        "password link cleared",
    ):
        assert events[event]["link_id"] == link.id
        assert events[event]["kind"] == "emailed"
    assert events["password link not opened"]["outcome"] == "already_opened"
    for entry in logs:
        assert token not in repr(entry)
        assert handle not in repr(entry)


def test_another_sites_page_cannot_post_them(
    client: TestClient, session: Session
) -> None:
    admin, _ = with_email(session)
    token = password_link(session, admin)
    cross = {"sec-fetch-site": "cross-site"}
    opening = client.post(paths.PASSWORD_OPEN, data={"token": token}, headers=cross)
    assert opening.status_code == HTTPStatus.FORBIDDEN
    assert session.query(PasswordLink).one().opened_at is None
    open_link(client, token)
    form = {"password": NEW_PASSWORD, "password_again": NEW_PASSWORD}
    setting = client.post(paths.PASSWORD, data=form, headers=cross)
    assert setting.status_code == HTTPStatus.FORBIDDEN
    assert not accounts.check_password(session, admin.id, NEW_PASSWORD)


# Finished links: their hashes go, their rows stay


def test_a_used_link_keeps_its_row_but_not_its_hashes(
    client: TestClient, session: Session
) -> None:
    admin, _ = with_email(session)
    choose_password(client, password_link(session, admin), NEW_PASSWORD)
    link = session.query(PasswordLink).one()
    assert link_hashes(link) == (None, None)
    assert link.used_at is not None
    assert link.cleared_at == link.used_at
    assert link.opened_at is not None
    assert link.created_at < link.expires_at


def test_a_voided_link_keeps_its_row_but_not_its_hashes(
    client: TestClient, session: Session
) -> None:
    """Opened, then replaced by a reset another administrator made."""
    admin, _ = with_email(session)
    open_link(client, password_link(session, admin))
    made_link(session, admin)
    older, newer = session.query(PasswordLink).order_by(PasswordLink.id)
    assert link_hashes(older) == (None, None)
    assert older.voided_at is not None
    assert older.cleared_at == older.voided_at
    assert older.opened_at is not None
    assert newer.token_hash is not None


def test_an_expired_links_hashes_go_when_their_links_are_next_touched(
    session: Session,
) -> None:
    """An emailed link made voids only emailed ones, but clears the hashes
    of any link of theirs past its time and its handle's. One opened just
    before its time keeps its handle while that still lasts."""
    admin, _ = with_email(session)
    colleague, _ = new_admin(session, "colleague")
    now = datetime.now(UTC)
    unopened = run_out_link(session, admin, colleague, token_hash=b"unopened")
    opened = run_out_link(
        session,
        admin,
        colleague,
        token_hash=b"opened",
        opened_at=now - timedelta(minutes=1),
        handle_hash=b"h",
    )
    accounts.make_password_link(session, admin.id, now, kind="emailed")
    assert link_hashes(unopened) == (None, None)
    assert unopened.cleared_at == now
    assert unopened.voided_at is None
    assert link_hashes(opened) == (b"opened", b"h")
    opened.opened_at = now - accounts.HANDLE_LIFETIME
    session.flush()
    accounts.make_password_link(session, admin.id, now, kind="emailed")
    assert link_hashes(opened) == (None, None)


def run_out_link(
    session: Session, admin: Admin, made_by: Admin, **fields: object
) -> PasswordLink:
    """A reset made_by made, past its time, never opened unless fields say."""
    values = {
        "admin_id": admin.id,
        "made_by_id": made_by.id,
        "kind": "reset",
        "token_hash": b"run out",
        "expires_at": datetime.now(UTC) - timedelta(seconds=1),
    } | fields
    return add(session, PasswordLink(**values))


def test_a_link_opened_clears_one_run_out(client: TestClient, session: Session) -> None:
    admin, _ = with_email(session)
    token = password_link(session, admin)
    run_out = run_out_link(session, admin, new_admin(session, "maker")[0])
    open_link(client, token)
    assert link_hashes(run_out) == (None, None)
    assert run_out.cleared_at is not None


def test_a_reset_clears_a_run_out_link_without_voiding_it(
    session: Session,
) -> None:
    """Nothing was left of it to void: the row says it ran out."""
    admin, _ = with_email(session)
    run_out = run_out_link(session, admin, new_admin(session, "maker")[0])
    made_link(session, admin)
    assert link_hashes(run_out) == (None, None)
    assert run_out.voided_at is None
