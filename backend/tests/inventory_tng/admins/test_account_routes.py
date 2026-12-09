"""An administrator's own account page (docs/decisions/0012)."""

import re
from collections.abc import Callable
from datetime import UTC, datetime
from http import HTTPStatus
from typing import Final

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from structlog.testing import capture_logs

from inventory_tng.admins import (
    accounts,
    authenticator_totp,
    guards,
    mail_messages,
    paths,
)
from inventory_tng.admins.account_routes import (
    AUTHENTICATOR_RENAMED,
    CODES_NEED_TOTP,
    EMAIL_TAKEN,
)
from inventory_tng.admins.guards import NAME_TAKEN
from inventory_tng.models.admins import (
    AUTHENTICATOR_NAME_LENGTH,
    Admin,
    AdminPassword,
    AdminSession,
    Authenticator,
    PasswordLink,
)
from inventory_tng.models.site_settings import PASSWORD_MIN_DEFAULT
from inventory_tng.web.typed_emails import PLAIN_ONLY

from helpers.mail import SentMail
from helpers.markup import (
    box_values,
    button,
    described_and_invalid,
    forms,
    links,
    read,
    shown_by_show_passwords,
    text,
    words_on,
)
from helpers.sign_in import (
    PASSWORD,
    TIME_STEP,
    TOTP_KEYS,
    app_clock,
    code,
    codes_with_left,
    confirmed_long_ago,
    new_admin,
    other_session,
    password_link,
    policy,
    recovery_codes,
    sign_in_with,
    single_use,
)

ACCOUNT: Final = paths.ACCOUNT
NEW_PASSWORD: Final = "a different long passphrase"


@pytest.fixture
def client(make_client: Callable[..., TestClient]) -> TestClient:
    return make_client()


@pytest.fixture
def ada(client: TestClient, session: Session) -> tuple[Admin, str]:
    """Ada, signed in with a fresh code: the window is open."""
    admin, key = new_admin(session)
    assert key is not None
    sign_in_with(client, key=key)
    return admin, key


def this_row(session: Session) -> AdminSession:
    """The one session still going."""
    return session.scalars(
        select(AdminSession).where(AdminSession.ended_at.is_(None))
    ).one()


@pytest.mark.usefixtures("ada")
def test_the_page_shows_the_account(
    client: TestClient,
) -> None:
    page = client.get(ACCOUNT).text
    assert "Phone" in page
    assert "(this one)" in page
    # Times in the site's zone, New York's by default.
    assert re.search(r"\d{4}-\d\d-\d\d \d\d:\d\d E[SD]T", page)
    # It starts with links, each to a section on the page (docs/decisions/0019).
    read_page = read(page)
    jumps = [
        href.removeprefix("#")
        for item in read_page.all("li")
        for _, href in links(item)
        if href.startswith("#")
    ]
    assert jumps == [
        "email",
        "password",
        "authenticators",
        "recovery-codes",
        "sessions",
    ]
    for section in jumps:
        assert read_page.one("section", id=section)


def test_changing_the_email(
    client: TestClient,
    ada: tuple[Admin, str],
) -> None:
    admin, _ = ada
    done = client.post(f"{ACCOUNT}/email", data={"email": "ada@example.org"})
    assert done.headers["location"] == f"{ACCOUNT}?notice=email&section=email#email"
    assert admin.email == "ada@example.org"
    assert (
        client.post(f"{ACCOUNT}/email", data={"email": ""}).status_code
        == HTTPStatus.SEE_OTHER
    )
    assert admin.email is None


def test_an_email_is_stored_as_email_validator_spells_it_and_only_in_ascii(
    client: TestClient,
    ada: tuple[Admin, str],
) -> None:
    admin, _ = ada
    client.post(f"{ACCOUNT}/email", data={"email": " Ada@EXAMPLE.org "})
    assert admin.email == "Ada@example.org"
    refused = client.post(f"{ACCOUNT}/email", data={"email": "jürgen@example.com"})
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert str(PLAIN_ONLY) in text(refused)
    assert admin.email == "Ada@example.org"


@pytest.mark.usefixtures("ada")
def test_an_email_another_admin_uses_is_refused(
    client: TestClient,
    session: Session,
) -> None:
    session.add(Admin(username="ben", email="ben@example.org"))
    session.flush()
    refused = client.post(f"{ACCOUNT}/email", data={"email": "BEN@example.org"})
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert str(EMAIL_TAKEN) in text(refused)


def test_changing_the_password_ends_the_other_sessions(
    client: TestClient,
    session: Session,
    ada: tuple[Admin, str],
) -> None:
    admin, _ = ada
    mine = this_row(session)
    other = other_session(session, admin)
    form = {"password": NEW_PASSWORD, "password_again": NEW_PASSWORD}
    done = client.post(f"{ACCOUNT}/password", data=form)
    assert (
        done.headers["location"]
        == f"{ACCOUNT}?notice=password&section=password#password"
    )
    assert other.ended_at is not None
    assert mine.ended_at is None
    stored = session.get_one(AdminPassword, admin.id)
    assert accounts.check_password(session, admin.id, NEW_PASSWORD)
    assert stored.changed_at is not None


@pytest.mark.usefixtures("ada")
def test_the_password_form_offers_to_show_both_passwords_typed(
    client: TestClient,
) -> None:
    """A Show passwords button beside the two boxes a new password is typed
    in, showing both, and on no other form of the page (Ali, 2026-11-29,
    New York time)."""
    page = client.get(ACCOUNT).text
    assert shown_by_show_passwords(page) == {
        f"{ACCOUNT}/password": ["password", "password_again"]
    }


@pytest.mark.usefixtures("ada")
def test_a_short_password_is_refused(
    client: TestClient,
) -> None:
    form = {"password": "short", "password_again": "short"}
    refused = client.post(f"{ACCOUNT}/password", data=form)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    problem = accounts.password_problems("short", "short", PASSWORD_MIN_DEFAULT)[
        "password"
    ]
    assert str(problem) in text(refused)


@pytest.mark.usefixtures("ada")
def test_the_page_drawn_at_a_refused_form_goes_back_to_itself(
    client: TestClient,
) -> None:
    """Drawn again at the password form's address, which answers only POST,
    the new recovery codes form carries the account page's own address as
    its way back, which answers GET (inventory-tng-v57l)."""
    form = {"password": "short", "password_again": "short"}
    refused = client.post(f"{ACCOUNT}/password", data=form)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert box_values(refused.text, "back") == [ACCOUNT]
    assert client.get(ACCOUNT).status_code == HTTPStatus.OK


@pytest.mark.parametrize("shortest", [8, PASSWORD_MIN_DEFAULT, 40])
def test_the_shortest_password_is_the_setting_as_it_is_now(
    client: TestClient,
    session: Session,
    ada: tuple[Admin, str],
    shortest: int,
) -> None:
    """Read on each request, not at start-up: the box's minlength, its hint
    and the check follow a change at once (inventory-tng-0iix). Committed,
    so the refused save's rollback keeps it."""
    accounts.sign_in_settings(session).password_min_characters = shortest
    session.commit()
    page = read(client.get(ACCOUNT).text)
    assert page.one("input", name="password").get("minlength") == str(shortest)
    assert f"at least {shortest} characters" in page.text
    short = "x" * (shortest - 1)
    form = {"password": short, "password_again": short}
    refused = client.post(f"{ACCOUNT}/password", data=form)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert f"Use at least {shortest} characters." in text(refused)
    enough = "y" * shortest
    form = {"password": enough, "password_again": enough}
    done = client.post(f"{ACCOUNT}/password", data=form)
    assert done.status_code == HTTPStatus.SEE_OTHER
    assert accounts.check_password(session, ada[0].id, enough)


# A character the browser counts twice, as two UTF-16 units (inventory-tng-6jpe).
EMOJI: Final = "\N{GRINNING FACE}"


def test_an_emoji_password_is_counted_in_characters(
    client: TestClient, session: Session, ada: tuple[Admin, str]
) -> None:
    """The server counts characters, as the box's minlength does not: one
    an emoji short passes the box but is refused, and one long enough is
    saved."""
    shortest = 10
    accounts.sign_in_settings(session).password_min_characters = shortest
    session.commit()
    box = read(client.get(ACCOUNT).text).one("input", name="password")
    assert box.get("minlength") == str(shortest)
    short = EMOJI * (shortest - 1)
    form = {"password": short, "password_again": short}
    refused = client.post(f"{ACCOUNT}/password", data=form)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert f"Use at least {shortest} characters." in text(refused)
    marked = read(refused.text).one("input", name="password")
    assert described_and_invalid(marked)[1] == "true"
    enough = EMOJI * shortest
    form = {"password": enough, "password_again": enough}
    done = client.post(f"{ACCOUNT}/password", data=form)
    assert done.status_code == HTTPStatus.SEE_OTHER
    assert accounts.check_password(session, ada[0].id, enough)


def test_a_password_set_before_the_shortest_was_raised_still_signs_in(
    make_client: Callable[..., TestClient], session: Session
) -> None:
    """The setting applies when a password is saved (Ali, 2026-11-29, New
    York time): one already set keeps working."""
    _, key = new_admin(session)
    accounts.sign_in_settings(session).password_min_characters = len(PASSWORD) + 1
    session.flush()
    signed_in = sign_in_with(make_client(), key=key)
    assert signed_in.status_code == HTTPStatus.SEE_OTHER
    assert "inventory_admin" in signed_in.cookies


def test_renaming_an_authenticator(
    client: TestClient,
    session: Session,
    ada: tuple[Admin, str],
) -> None:
    (authenticator,) = accounts.authenticators(session, ada[0].id)
    path = f"{ACCOUNT}/authenticators/{authenticator.id}/name"
    renamed = client.post(path, data={"authenticator_name": "Pixel"})
    assert renamed.status_code == HTTPStatus.SEE_OTHER
    assert authenticator.name == "Pixel"
    # Its own words, not the item page's about an alias (inventory-tng-80j6).
    page = read(client.get(renamed.headers["location"]).text)
    (said,) = page.all("p", role="status")
    assert said.text == str(AUTHENTICATOR_RENAMED)
    blank = client.post(path, data={"authenticator_name": " "})
    assert blank.status_code == HTTPStatus.BAD_REQUEST


def test_an_authenticator_keeps_a_name_of_its_own(
    client: TestClient,
    session: Session,
    ada: tuple[Admin, str],
) -> None:
    admin, _ = ada
    (first,) = accounts.authenticators(session, admin.id)
    accounts.add_authenticator(
        session, TOTP_KEYS, admin.id, "Spare", authenticator_totp.new_totp_key(), 0
    )
    path = f"{ACCOUNT}/authenticators/{first.id}/name"
    refused = client.post(path, data={"authenticator_name": "Spare"})
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert str(NAME_TAKEN) in text(refused)


def test_a_refused_authenticator_rename_is_tied_to_its_problem(
    client: TestClient,
    session: Session,
    ada: tuple[Admin, str],
) -> None:
    """Its problem follows its form, so its box is described by it and
    marked invalid; as first shown, neither (Ali, 2026-11-26,
    inventory-tng-l361)."""
    (authenticator,) = accounts.authenticators(session, ada[0].id)
    path = f"{ACCOUNT}/authenticators/{authenticator.id}/name"

    def tied(page: str) -> tuple[str | None, str | None]:
        return described_and_invalid(read(page).one("form", action=path).one("input"))

    assert tied(client.get(ACCOUNT).text) == (None, None)
    refused = client.post(path, data={"authenticator_name": " "})
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    problem = f"authenticator_{authenticator.id}-problem"
    assert tied(refused.text) == (problem, "true")
    said = read(refused.text).one("*", id=problem).text
    assert said == str(accounts.authenticator_name_problem(""))


def test_a_refused_authenticator_rename_keeps_the_name_typed(
    client: TestClient,
    session: Session,
    ada: tuple[Admin, str],
) -> None:
    """Refused, its box holds what was typed, and the other's its stored
    name (inventory-tng-jlsi). Spare is committed, so the route's rollback
    of the refused rename keeps it."""
    admin, _ = ada
    (first,) = accounts.authenticators(session, admin.id)
    spare = accounts.add_authenticator(
        session, TOTP_KEYS, admin.id, "Spare", authenticator_totp.new_totp_key(), 0
    )
    session.commit()
    path = f"{ACCOUNT}/authenticators/{first.id}/name"

    def names(page: str) -> list[list[str | None]]:
        whole = read(page)
        return [
            box_values(
                whole.one("form", action=f"{ACCOUNT}/authenticators/{each}/name"),
                "authenticator_name",
            )
            for each in (first.id, spare.id)
        ]

    for typed in ("Spare", "x" * (AUTHENTICATOR_NAME_LENGTH[1] + 1)):
        refused = client.post(path, data={"authenticator_name": typed})
        assert refused.status_code == HTTPStatus.BAD_REQUEST
        assert names(refused.text) == [[typed], ["Spare"]]


def test_recovery_codes_need_an_authenticator(
    client: TestClient, session: Session
) -> None:
    policy(session, "optional")
    admin, _ = new_admin(session, totp=False)
    sign_in_with(client)
    form = single_use(**{guards.CONFIRM_FIELD: PASSWORD})
    refused = client.post(f"{ACCOUNT}/recovery-codes", data=form)
    # Sent from a page shown before its last authenticator went: refused,
    # with nothing made, and said by the authenticators, as the page now has
    # no recovery codes section.
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert str(CODES_NEED_TOTP) in text(refused)
    assert not accounts.has_recovery_codes(session, admin.id)


@pytest.mark.usefixtures("ada")
def test_another_admins_authenticator_is_not_found(
    client: TestClient,
    session: Session,
) -> None:
    ben, _ = new_admin(session, "ben")
    (theirs,) = accounts.authenticators(session, ben.id)
    for action, form in (("name", {"authenticator_name": "Mine"}), ("remove", {})):
        path = f"{ACCOUNT}/authenticators/{theirs.id}/{action}"
        assert client.post(path, data=form).status_code == HTTPStatus.NOT_FOUND
    remove = f"{ACCOUNT}/authenticators/{theirs.id}/remove"
    assert client.get(remove).status_code == HTTPStatus.NOT_FOUND
    assert theirs.name == "Phone"
    assert theirs.retired_at is None


def test_the_last_authenticator_stays_while_totp_is_required(
    client: TestClient,
    session: Session,
    ada: tuple[Admin, str],
) -> None:
    (authenticator,) = accounts.authenticators(session, ada[0].id)
    path = f"{ACCOUNT}/authenticators/{authenticator.id}/remove"
    # Not asked to confirm what would be refused.
    for refused in (client.get(path), client.post(path)):
        assert refused.status_code == HTTPStatus.BAD_REQUEST
        assert "TOTP is required here" in text(refused)
    assert authenticator.retired_at is None


def test_removing_one_of_two_wipes_its_key_after_a_confirmation(
    client: TestClient,
    session: Session,
    ada: tuple[Admin, str],
) -> None:
    admin, _ = ada
    spare = accounts.add_authenticator(
        session, TOTP_KEYS, admin.id, "Spare", authenticator_totp.new_totp_key(), 0
    )
    path = f"{ACCOUNT}/authenticators/{spare.id}/remove"
    assert ("get", path) in forms(client.get(ACCOUNT).text)
    asked = client.get(path)
    assert asked.status_code == HTTPStatus.OK
    words = words_on(asked.text)
    assert "Remove Spare?" in words
    assert "Once removed, Spare's codes no longer sign you in" in words
    assert "recovery codes" not in words  # Only the last one takes them.
    assert "danger" in button(asked.text, "Remove").classes
    assert ("Keep it", f"{ACCOUNT}#authenticators") in links(asked.text)
    assert not box_values(asked.text, guards.CONFIRM_FIELD)  # Typed lately.
    assert spare.retired_at is None  # Only its button removes.
    done = client.post(path)
    assert (
        done.headers["location"]
        == f"{ACCOUNT}?notice=removed&section=authenticators#authenticators"
    )
    assert spare.retired_at is not None
    assert spare.sealed_key is None
    assert spare.key_version is None
    assert accounts.uses_totp(session, admin.id)


def test_removing_the_last_while_optional_turns_totp_off(
    client: TestClient,
    session: Session,
    ada: tuple[Admin, str],
) -> None:
    admin, _ = ada
    policy(session, "optional")
    accounts.make_recovery_codes(session, admin.id, datetime.now(UTC))
    (authenticator,) = accounts.authenticators(session, admin.id)
    path = f"{ACCOUNT}/authenticators/{authenticator.id}/remove"
    asked = words_on(client.get(path).text)
    assert "your recovery codes stop working" in asked
    assert "your password alone signs you in" in asked
    assert accounts.uses_totp(session, admin.id)  # Only its button removes.
    done = client.post(path)
    assert (
        done.headers["location"]
        == f"{ACCOUNT}?notice=totp_off&section=authenticators#authenticators"
    )
    assert not accounts.uses_totp(session, admin.id)
    assert accounts.recovery_codes_left(session, admin.id) == 0
    client.cookies.clear()
    assert sign_in_with(client).status_code == HTTPStatus.SEE_OTHER


def test_a_late_removal_asks_for_the_code_on_its_confirmation(
    client: TestClient,
    session: Session,
    ada: tuple[Admin, str],
) -> None:
    """Not on a page of its own after Remove is pressed."""
    admin, key = ada
    spare = accounts.add_authenticator(
        session, TOTP_KEYS, admin.id, "Spare", authenticator_totp.new_totp_key(), 0
    )
    confirmed_long_ago(session)
    path = f"{ACCOUNT}/authenticators/{spare.id}/remove"
    asked = client.get(path)
    assert asked.status_code == HTTPStatus.OK
    assert box_values(asked.text, guards.CONFIRM_FIELD) == [None]
    # A recovery code has letters: the full keyboard.
    assert read(asked.text).one("input", name=guards.CONFIRM_FIELD, inputmode="text")
    with app_clock() as at:
        typed = {guards.CONFIRM_FIELD: code(key, at + TIME_STEP)}
        done = client.post(path, data=typed)
    assert done.status_code == HTTPStatus.SEE_OTHER
    assert spare.retired_at is not None


def test_new_recovery_codes(
    client: TestClient,
    session: Session,
    ada: tuple[Admin, str],
) -> None:
    """With a code from the authenticator, each time, even with the window
    open."""
    asked = client.post(f"{ACCOUNT}/recovery-codes", data=single_use())
    assert asked.status_code == HTTPStatus.FORBIDDEN
    assert "or a recovery code" not in text(asked)
    # Only digits will do, so a phone shows its number keypad.
    assert read(asked.text).one("input", name=guards.CONFIRM_FIELD, inputmode="numeric")
    with app_clock() as at:
        form = single_use(**{guards.CONFIRM_FIELD: code(ada[1], at + TIME_STEP)})
        made = client.post(f"{ACCOUNT}/recovery-codes", data=form)
    codes = recovery_codes(made.text)
    assert len(codes) == accounts.RECOVERY_CODES
    assert made.headers["cache-control"] == "no-store"
    assert accounts.recovery_codes_left(session, ada[0].id) == accounts.RECOVERY_CODES


def test_a_recovery_code_does_not_make_new_ones(
    make_client: Callable[..., TestClient], session: Session, sent_mail: SentMail
) -> None:
    """One who signed in with a stolen code cannot void its owner's printed
    ones; the owner is told when new ones are made."""
    client = make_client(mailer=sent_mail)
    ada, key = new_admin(session, email="ada@example.org")
    assert key is not None
    first, second, *_ = accounts.make_recovery_codes(session, ada.id, datetime.now(UTC))
    sign_in_with(client, code=first)
    form = single_use(**{guards.CONFIRM_FIELD: second})
    refused = client.post(f"{ACCOUNT}/recovery-codes", data=form)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert accounts.recovery_codes_left(session, ada.id) == accounts.RECOVERY_CODES - 1
    with app_clock() as at:
        form = single_use(**{guards.CONFIRM_FIELD: code(key, at + TIME_STEP)})
        made = client.post(f"{ACCOUNT}/recovery-codes", data=form)
    assert made.status_code == HTTPStatus.OK
    assert "recovery_codes_made" in [m.kind for m in sent_mail]


def test_signing_in_with_one_of_few_codes_left_goes_to_make_more(
    make_client: Callable[..., TestClient], session: Session, sent_mail: SentMail
) -> None:
    client = make_client(mailer=sent_mail)
    ada, _ = new_admin(session, email="ada@example.org")
    codes = codes_with_left(session, ada.id, 4)
    signed = sign_in_with(client, code=codes[0])
    assert signed.headers["location"] == (
        f"{ACCOUNT}?notice=codes_low&section=recovery-codes#recovery-codes"
    )
    assert mail_messages.codes_running_low(3) in sent_mail[-1].body
    assert sign_in_with(make_client(address="192.0.2.91"), code=codes[1])
    assert sign_in_with(
        make_client(mailer=sent_mail, address="192.0.2.92"), code=codes[2]
    )
    assert mail_messages.codes_running_low(1) in sent_mail[-1].body
    other = make_client(mailer=sent_mail, address="192.0.2.90")
    last = sign_in_with(other, code=codes[3])
    assert "notice=codes_none" in last.headers["location"]
    assert str(mail_messages.LAST_CODE) in sent_mail[-1].body
    page = text(client.get(ACCOUNT + "?notice=codes_low&section=recovery-codes"))
    assert "few are left" in page


def test_the_owner_is_told_when_an_authenticator_comes_or_goes(
    make_client: Callable[..., TestClient], session: Session, sent_mail: SentMail
) -> None:
    """One who signed in with a stolen recovery code could add their own,
    then make new recovery codes with it: the owner hears of it."""
    client = make_client(mailer=sent_mail)
    _, key = new_admin(session, email="ada@example.org")
    sign_in_with(client, key=key)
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
    laptop = session.scalars(
        select(Authenticator).where(Authenticator.name == "Laptop")
    ).one()
    client.post(f"{ACCOUNT}/authenticators/{laptop.id}/remove")
    told = [m for m in sent_mail if m.kind == "authenticators_changed"]
    assert told == [
        mail_messages.authenticators_changed(added=True)(
            "ada@example.org", told[0].admin_id
        ),
        mail_messages.authenticators_changed(added=False)(
            "ada@example.org", told[0].admin_id
        ),
    ]
    assert told[0].subject != told[1].subject


def test_a_page_asked_for_wins_over_the_codes_reminder(
    make_client: Callable[..., TestClient], session: Session
) -> None:
    client = make_client()
    ada, _ = new_admin(session)
    left = codes_with_left(session, ada.id, 2)[0]
    signed = sign_in_with(client, code=left, next=ACCOUNT + "/x")
    assert signed.headers["location"] == ACCOUNT + "/x"


def test_ending_another_session_and_this_one(
    client: TestClient,
    session: Session,
    ada: tuple[Admin, str],
) -> None:
    admin, _ = ada
    mine = this_row(session)
    other = other_session(session, admin, "Firefox")
    assert "Firefox" in text(client.get(ACCOUNT))
    done = client.post(f"{ACCOUNT}/sessions/{other.id}/end")
    assert (
        done.headers["location"]
        == f"{ACCOUNT}?notice=session&section=sessions#sessions"
    )
    assert other.ended_at is not None
    out = client.post(f"{ACCOUNT}/sessions/{mine.id}/end")
    assert out.headers["location"] == paths.SIGN_IN
    assert client.get(ACCOUNT).status_code == HTTPStatus.SEE_OTHER


def test_signing_out_everywhere_else(
    client: TestClient,
    session: Session,
    ada: tuple[Admin, str],
) -> None:
    admin, _ = ada
    others = [other_session(session, admin) for _ in range(2)]
    client.post(f"{ACCOUNT}/sessions/end-others")
    assert all(row.ended_at is not None for row in others)
    assert this_row(session).ended_at is None


@pytest.mark.usefixtures("ada")
def test_another_admins_session_is_not_found(
    client: TestClient,
    session: Session,
) -> None:
    ben, _ = new_admin(session, "ben")
    theirs = other_session(session, ben)
    assert (
        client.post(f"{ACCOUNT}/sessions/{theirs.id}/end").status_code
        == HTTPStatus.NOT_FOUND
    )
    assert theirs.ended_at is None


# A form sent once the window has closed


def test_a_late_form_asks_for_a_code_and_keeps_what_was_typed(
    client: TestClient,
    session: Session,
    ada: tuple[Admin, str],
) -> None:
    admin, key = ada
    confirmed_long_ago(session)
    asked = client.post(f"{ACCOUNT}/email", data={"email": "ada@example.org"})
    assert asked.status_code == HTTPStatus.FORBIDDEN
    assert ("post", f"{ACCOUNT}/email") in forms(asked.text)
    assert "ada@example.org" in box_values(asked.text, "email")
    assert admin.email is None
    # A wrong code asks again, still carrying it.
    wrong = client.post(
        f"{ACCOUNT}/email",
        data={"email": "ada@example.org", guards.CONFIRM_FIELD: "nope"},
    )
    assert wrong.status_code == HTTPStatus.BAD_REQUEST
    assert "ada@example.org" in box_values(wrong.text, "email")
    with app_clock() as at:
        later = code(key, at + TIME_STEP)
        done = client.post(
            f"{ACCOUNT}/email",
            data={"email": "ada@example.org", guards.CONFIRM_FIELD: later},
        )
    assert done.headers["location"] == f"{ACCOUNT}?notice=email&section=email#email"
    assert admin.email == "ada@example.org"


@pytest.mark.usefixtures("ada")
def test_a_late_password_form_never_writes_the_password_into_the_page(
    client: TestClient,
    session: Session,
) -> None:
    confirmed_long_ago(session)
    accounts.sign_in_settings(session).password_min_characters = 12
    form = {"password": NEW_PASSWORD, "password_again": NEW_PASSWORD}
    asked = client.post(f"{ACCOUNT}/password", data=form)
    assert asked.status_code == HTTPStatus.FORBIDDEN
    assert NEW_PASSWORD not in asked.text
    # As long as the sign-in settings ask, now.
    assert read(asked.text).one("input", name="password").get("minlength") == "12"
    page = text(asked)
    assert "type the passwords you gave again" in page
    # Asked for again under their own names, empty, in the shared boxes,
    # with their Show passwords button showing both.
    for name in ("password", "password_again"):
        assert read(asked.text).one("input", name=name, type="password")
    assert shown_by_show_passwords(asked.text) == {
        f"{ACCOUNT}/password": ["password", "password_again"]
    }


SECRET_FIELDS: Final = ["current_password", "api_token", "totp_secret"]


@pytest.mark.parametrize("name", SECRET_FIELDS)
def test_a_late_form_never_carries_a_secret_into_the_page(
    client: TestClient,
    session: Session,
    ada: tuple[Admin, str],
    name: str,
) -> None:
    """A confirmed form that gains a field the log masker calls secret is
    refused, a bad request, before its value is written as a hidden field
    (inventory-tng-2qy6). Logged with the admin's id, not the field's
    name, which the browser chose."""
    admin, _ = ada
    confirmed_long_ago(session)
    form = {"email": "ada@example.org", name: "hunter2"}
    with capture_logs() as logs:
        refused = client.post(f"{ACCOUNT}/email", data=form)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert "hunter2" not in refused.text
    (line,) = [entry for entry in logs if entry["event"] == "secret field refused"]
    assert line["log_level"] == "warning"
    assert line["admin_id"] == admin.id
    assert name not in str(line)


@pytest.mark.parametrize("name", SECRET_FIELDS)
def test_a_form_with_a_secret_field_is_refused_while_the_window_is_open(
    client: TestClient,
    ada: tuple[Admin, str],
    name: str,
) -> None:
    """Refused whether or not a code is asked for, so any test of a form
    that gains a secret field, not only a late one, fails until the field
    joins guards.RETYPED."""
    admin, _ = ada
    form = {"email": "ada@example.org", name: "hunter2"}
    assert (
        client.post(f"{ACCOUNT}/email", data=form).status_code == HTTPStatus.BAD_REQUEST
    )
    assert admin.email is None


def test_a_late_new_authenticator_keeps_its_key(
    client: TestClient,
    session: Session,
    ada: tuple[Admin, str],
) -> None:
    """The QR code already scanned stays good: its key comes back."""
    new_key = authenticator_totp.new_totp_key()
    confirmed_long_ago(session)
    _, key = ada
    with app_clock() as at:
        form = {
            "authenticator_name": "Laptop",
            "key": new_key,
            "code": code(new_key, at),
        }
        asked = client.post(paths.NEW_AUTHENTICATOR, data=form)
        assert new_key in box_values(asked.text, "key")
        later = {guards.CONFIRM_FIELD: code(key, at + TIME_STEP)}
        done = client.post(paths.NEW_AUTHENTICATOR, data=form | later)
    assert done.headers["location"] == paths.HOME
    names = {a.name for a in session.scalars(select(Authenticator))}
    assert names == {"Phone", "Laptop"}


@pytest.mark.usefixtures("ada")
def test_viewing_the_account_never_asks(
    client: TestClient,
    session: Session,
) -> None:
    confirmed_long_ago(session)
    assert client.get(ACCOUNT).status_code == HTTPStatus.OK


@pytest.mark.usefixtures("ada")
def test_the_account_uses_the_site_zone(
    client: TestClient,
    session: Session,
) -> None:
    from inventory_tng.models.site_settings import SiteSettings

    session.get_one(SiteSettings, 1).time_zone = "Europe/London"
    session.flush()
    assert re.search(r"\d\d:\d\d (GMT|BST)", text(client.get(ACCOUNT)))


def test_the_old_password_stops_working(
    client: TestClient,
    session: Session,
    ada: tuple[Admin, str],
) -> None:
    form = {"password": NEW_PASSWORD, "password_again": NEW_PASSWORD}
    client.post(f"{ACCOUNT}/password", data=form)
    assert not accounts.check_password(session, ada[0].id, PASSWORD)


def test_changing_the_email_voids_password_links_and_tells_the_old_address(
    make_client: Callable[..., TestClient], session: Session, sent_mail: SentMail
) -> None:
    client = make_client(mailer=sent_mail)
    admin, key = new_admin(session, email="old@example.org")
    sign_in_with(client, key=key)
    password_link(session, admin)
    client.post(f"{ACCOUNT}/email", data={"email": "new@example.org"})
    (link,) = session.scalars(select(PasswordLink)).all()
    assert link.voided_at is not None
    assert [(m.kind, m.to) for m in sent_mail] == [("email_changed", "old@example.org")]


@pytest.mark.parametrize(
    ("email", "told"), [("ada@example.org", ["password_changed"]), (None, [])]
)
def test_a_password_changed_on_the_account_page_is_told_if_there_is_an_address(
    make_client: Callable[..., TestClient],
    session: Session,
    sent_mail: SentMail,
    email: str | None,
    told: list[str],
) -> None:
    client = make_client(mailer=sent_mail)
    _, key = new_admin(session, email=email)
    sign_in_with(client, key=key)
    form = {"password": NEW_PASSWORD, "password_again": NEW_PASSWORD}
    client.post(f"{ACCOUNT}/password", data=form)
    assert [m.kind for m in sent_mail] == told


def test_changing_the_password_voids_password_links(
    client: TestClient, session: Session, ada: tuple[Admin, str]
) -> None:
    password_link(session, ada[0])
    form = {"password": NEW_PASSWORD, "password_again": NEW_PASSWORD}
    client.post(f"{ACCOUNT}/password", data=form)
    (link,) = session.scalars(select(PasswordLink)).all()
    assert link.voided_at is not None


def test_activity_mail_is_off_until_chosen_and_asks_no_code(
    make_client: Callable[..., TestClient], session: Session
) -> None:
    """Off by default (Ali, 2026-11-29, New York time); turned on and off
    from its own section, with no code even once the window has closed:
    which mail one gets is no sensitive change."""
    client = make_client(mailer=SentMail())
    admin, key = new_admin(session)
    sign_in_with(client, key=key)
    box = read(client.get(ACCOUNT).text).one("input", name="activity_mail")
    assert "checked" not in box.attrs
    confirmed_long_ago(session)
    done = client.post(f"{ACCOUNT}/mail", data={"activity_mail": "on"})
    assert done.headers["location"] == f"{ACCOUNT}?notice=saved&section=mail#mail"
    assert admin.activity_mail
    shown = read(client.get(done.headers["location"]).text)
    assert "checked" in shown.one("input", name="activity_mail").attrs
    assert "Saved." in words_on(shown.one("section", id="mail"))
    # Unticked, the box sends nothing.
    client.post(f"{ACCOUNT}/mail", data={})
    assert not admin.activity_mail


def test_activity_mail_says_it_needs_an_email_address(
    make_client: Callable[..., TestClient], session: Session
) -> None:
    """Chosen without an address, it would never come: the section says so,
    until there is one."""
    client = make_client(mailer=SentMail())
    admin, key = new_admin(session)
    sign_in_with(client, key=key)
    needs = "Add an email address above to get this mail."
    assert needs in words_on(read(client.get(ACCOUNT).text).one("section", id="mail"))
    admin.email = "ada@example.org"
    session.flush()
    assert needs not in words_on(
        read(client.get(ACCOUNT).text).one("section", id="mail")
    )


def test_activity_mail_is_not_offered_without_mail(
    client: TestClient, session: Session, ada: tuple[Admin, str]
) -> None:
    admin, _ = ada
    page = read(client.get(ACCOUNT).text)
    assert page.all("section", id="mail") == []
    refused = client.post(f"{ACCOUNT}/mail", data={"activity_mail": "on"})
    assert refused.status_code == HTTPStatus.NOT_FOUND
    session.refresh(admin)
    assert not admin.activity_mail
