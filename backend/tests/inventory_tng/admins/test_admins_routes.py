"""Administrators: inviting, resetting sign-in, retiring and bringing back
(admins/admins_routes.py)."""

from collections.abc import Callable
from datetime import UTC, datetime
from http import HTTPStatus
from typing import Final, NoReturn

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import select
from sqlalchemy.orm import Session
from structlog.testing import capture_logs

from inventory_tng.admins import accounts, activity, guards, mail_messages, paths
from inventory_tng.admins.accounts import NOT_AN_EMAIL, username_problem
from inventory_tng.admins.forms import OWN_RESET, OWN_RETIRE, TAKEN
from inventory_tng.admins.paths import ADMINS
from inventory_tng.core.settings import RateLimits
from inventory_tng.models.admins import ACTIVITY_KINDS, Admin
from inventory_tng.models.site_settings import SignInSettings
from inventory_tng.web.qr_codes import qr_svg
from inventory_tng.web.single_use_forms import FIELD

from helpers.mail import NO_MAIL, SentMail
from helpers.markup import (
    addresses,
    box_values,
    button,
    forms,
    links,
    read,
    row_links,
    sorted_columns,
    text,
    words_on,
)
from helpers.sign_in import (
    admin_named,
    code_typed_ago,
    confirmed_long_ago,
    new_admin,
    reset_link,
    sign_in_with,
    single_use,
    token_of,
    with_code,
)

NEW_PASSWORD: Final = "a long passphrase of their own"


def code_boxes(page: str) -> int:
    """How many boxes on the page ask for the administrator's code."""
    return len(box_values(page, guards.CONFIRM_FIELD))


def link_on(page: str) -> str:
    return read(page).one("*", class_="key").text


def assert_sign_in_was_reset(
    session: Session, theirs: TestClient, made: Response, admin: Admin, key: str | None
) -> None:
    """Their old password, authenticator and recovery codes no longer work,
    and the link shown sets a new password; TOTP is set up again at sign-in."""
    assert made.status_code == HTTPStatus.OK
    assert made.headers["cache-control"] == "no-store"
    assert not accounts.has_password(session, admin.id)
    assert not accounts.uses_totp(session, admin.id)
    assert accounts.recovery_codes_left(session, admin.id) == 0
    assert (
        sign_in_with(theirs, admin.username, key=key).status_code
        == HTTPStatus.BAD_REQUEST
    )
    form = {
        "token": token_of(link_on(made.text)),
        "password": NEW_PASSWORD,
        "password_again": NEW_PASSWORD,
    }
    assert theirs.post(paths.RESET, data=form).status_code == HTTPStatus.SEE_OTHER
    assert (
        sign_in_with(theirs, admin.username, NEW_PASSWORD).status_code
        == HTTPStatus.SEE_OTHER
    )
    assert theirs.get(paths.HOME).headers["location"] == paths.NEW_AUTHENTICATOR


def test_inviting_an_administrator(
    make_client: Callable[..., TestClient], session: Session, sent_mail: SentMail
) -> None:
    admin_client = make_client(mailer=sent_mail)
    _, key = new_admin(session)
    sign_in_with(admin_client, key=key)
    form = {"username": "grace", "email": "grace@example.org"}
    made = admin_client.post(ADMINS, data=with_code(session, **form))
    assert made.status_code == HTTPStatus.OK
    assert made.headers["cache-control"] == "no-store"
    link = link_on(made.text)
    assert f"{paths.RESET}?token=" in link
    grace = admin_named(session, "grace")
    assert not accounts.has_password(session, grace.id)
    assert "No password yet: they choose one with the link" in text(
        admin_client.get(f"{ADMINS}/{grace.id}")
    )
    # Grace opens it, chooses a password, signs in, and is asked for an
    # authenticator, as TOTP is required.
    theirs = make_client(admin_client.app, address="192.0.2.70")
    form = {
        "token": token_of(link),
        "password": NEW_PASSWORD,
        "password_again": NEW_PASSWORD,
    }
    assert theirs.post(paths.RESET, data=form).status_code == HTTPStatus.SEE_OTHER
    assert (
        sign_in_with(theirs, "grace", NEW_PASSWORD).status_code == HTTPStatus.SEE_OTHER
    )
    assert theirs.get(paths.HOME).headers["location"] == paths.NEW_AUTHENTICATOR
    # Told they were invited; not warned that their first password "changed".
    assert [m.kind for m in sent_mail] == ["invited"]
    assert sent_mail[0] == mail_messages.invited("grace@example.org", grace.id)


def test_resetting_an_invite_replaces_its_link(
    admin_client: TestClient, session: Session
) -> None:
    me = admin_named(session, "ada")
    now = datetime.now(UTC)
    grace, first = accounts.invite(session, "grace", None, me.id, now, NO_MAIL)
    made = admin_client.post(f"{ADMINS}/{grace.id}/reset", data=with_code(session))
    assert made.status_code == HTTPStatus.OK
    # Nothing to reset: a new invite, which tells them nothing changed.
    assert "they choose their password" in text(made)
    assert accounts.find_reset_link(session, first, now) is None
    assert accounts.find_reset_link(session, token_of(link_on(made.text)), now)


def test_an_invite_by_one_who_can_no_longer_sign_in_is_not_found(
    admin_client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Their sign-in reset after the page let them in, and before invite
    took the lock: a race, which the page's own check stops otherwise, so
    invite stands in."""

    def refuse(*_args: object, **_kwargs: object) -> NoReturn:
        raise accounts.AdminRefused("not_found")

    monkeypatch.setattr(accounts, "invite", refuse)
    assert (
        admin_client.post(ADMINS, data=with_code(session, username="grace")).status_code
        == HTTPStatus.NOT_FOUND
    )


def test_an_invite_needs_a_free_username(
    admin_client: TestClient, session: Session
) -> None:
    for form, problem in (
        ({"username": "ADA"}, TAKEN),
        ({"username": "two words"}, username_problem("two words")),
        ({"username": "grace", "email": "nope"}, NOT_AN_EMAIL),
    ):
        refused = admin_client.post(ADMINS, data=with_code(session, **form))
        assert refused.status_code == HTTPStatus.BAD_REQUEST
        assert str(problem) in text(refused)


def test_resetting_another_admins_sign_in(
    make_client: Callable[..., TestClient], session: Session, sent_mail: SentMail
) -> None:
    """Everything a thief may hold stops working when the link is made, not
    when it is used, so it stays that way if the link is never used."""
    client = make_client(mailer=sent_mail)
    _, key = new_admin(session)
    sign_in_with(client, key=key)
    ben, ben_key = new_admin(session, "ben", email="ben@example.org")
    accounts.make_recovery_codes(session, ben.id, datetime.now(UTC))
    theirs = make_client(client.app, address="192.0.2.71")
    assert sign_in_with(theirs, "ben", key=ben_key).status_code == HTTPStatus.SEE_OTHER
    assert theirs.get(paths.HOME).status_code == HTTPStatus.OK
    emailed = accounts.emailed_reset(session, "ben", datetime.now(UTC))
    assert emailed is not None
    made = client.post(f"{ADMINS}/{ben.id}/reset", data=with_code(session))
    assert [m.kind for m in sent_mail] == ["reset_link_made"]
    assert theirs.get(paths.HOME).headers["location"].startswith(paths.SIGN_IN)
    now = datetime.now(UTC)
    assert accounts.current_sessions(session, ben.id, now) == []
    assert accounts.find_reset_link(session, emailed.token, now) is None
    assert_sign_in_was_reset(session, theirs, made, ben, ben_key)


def test_your_own_reset_is_on_your_account_page(
    admin_client: TestClient, session: Session
) -> None:
    me = admin_named(session, "ada")
    refused = admin_client.post(f"{ADMINS}/{me.id}/reset", data=with_code(session))
    assert str(OWN_RESET) in text(refused)


def test_resetting_another_asks_to_confirm_first(
    admin_client: TestClient, session: Session
) -> None:
    ben, _ = new_admin(session, "ben")
    path = f"{ADMINS}/{ben.id}"
    page = admin_client.get(path).text
    assert ("get", f"{path}/reset") in forms(page)
    asked = admin_client.get(f"{path}/reset")
    assert asked.status_code == HTTPStatus.OK
    words = words_on(asked.text)
    assert "Resetting ben's sign-in signs them out everywhere" in words
    assert "can't be undone" in words
    assert "danger" in button(asked.text, "Reset their sign-in").classes
    assert ("Keep it as it is", path) in links(asked.text)
    assert box_values(asked.text, "single_use")
    assert accounts.has_password(session, ben.id)  # Only its button resets.
    me = admin_named(session, "ada")
    own = admin_client.get(f"{ADMINS}/{me.id}/reset")
    assert str(OWN_RESET) in text(own)
    assert (
        admin_client.get(f"{ADMINS}/999999/reset").status_code == HTTPStatus.NOT_FOUND
    )
    accounts.retire_admin(session, ben.id, me.id, datetime.now(UTC), NO_MAIL)
    assert admin_client.get(f"{path}/reset").status_code == HTTPStatus.NOT_FOUND


def test_retiring_another_removes_their_sign_in(
    make_client: Callable[..., TestClient], session: Session, sent_mail: SentMail
) -> None:
    """Nothing to steal or crack is left on a retired account."""
    admin_client = make_client(mailer=sent_mail)
    _, key = new_admin(session)
    sign_in_with(admin_client, key=key)
    ben, _ = new_admin(session, "ben", email="ben@example.org")
    now = datetime.now(UTC)
    accounts.make_recovery_codes(session, ben.id, now)
    theirs = accounts.start_session(session, ben.id, None, now)[0]
    token = reset_link(session, ben)
    done = admin_client.post(f"{ADMINS}/{ben.id}/retire", data=with_code(session))
    assert (
        done.headers["location"]
        == f"{ADMINS}?notice=admin_retired&section=retired#retired"
    )
    assert ben.retired_at is not None
    assert theirs.ended_at is not None
    assert not accounts.has_password(session, ben.id)
    assert not accounts.uses_totp(session, ben.id)
    assert accounts.recovery_codes_left(session, ben.id) == 0
    assert accounts.find_reset_link(session, token, now) is None
    # Told, in case it was not agreed.
    assert [m.kind for m in sent_mail] == ["retired"]


def test_bringing_one_back_starts_their_sign_in_again(
    make_client: Callable[..., TestClient], session: Session, sent_mail: SentMail
) -> None:
    """Retired for a stolen password or phone, say: neither works again."""
    admin_client = make_client(mailer=sent_mail)
    _, key = new_admin(session)
    sign_in_with(admin_client, key=key)
    ben, ben_key = new_admin(session, "ben", email="ben@example.org")
    accounts.make_recovery_codes(session, ben.id, datetime.now(UTC))
    assert (
        admin_client.post(
            f"{ADMINS}/{ben.id}/retire", data=with_code(session)
        ).status_code
        == HTTPStatus.SEE_OTHER
    )
    made = admin_client.post(f"{ADMINS}/{ben.id}/restore", data=with_code(session))
    assert "Brought back. Retiring removed anything they" in text(made)
    assert "they choose their password" in text(made)
    assert ben.retired_at is None
    assert [m.kind for m in sent_mail] == ["retired", "restored"]
    theirs = make_client(admin_client.app, address="192.0.2.72")
    assert_sign_in_was_reset(session, theirs, made, ben, ben_key)


def test_an_administrator_retired_meanwhile_retires_nobody(session: Session) -> None:
    me, _ = new_admin(session)
    ben, _ = new_admin(session, "ben")
    carol, _ = new_admin(session, "carol")
    me.retired_at = datetime.now(UTC)
    session.flush()
    with pytest.raises(accounts.AdminRefused, match="not_found"):
        accounts.retire_admin(session, ben.id, me.id, datetime.now(UTC), NO_MAIL)
    assert ben.retired_at is None
    assert carol.retired_at is None


def test_retiring_or_bringing_back_one_there_is_not_is_not_found(
    admin_client: TestClient, session: Session
) -> None:
    current, _ = new_admin(session, "ben")
    assert (
        admin_client.post(
            f"{ADMINS}/999999/retire", data=with_code(session)
        ).status_code
        == HTTPStatus.NOT_FOUND
    )
    assert (
        admin_client.post(f"{ADMINS}/999999/reset", data=with_code(session)).status_code
        == HTTPStatus.NOT_FOUND
    )
    me = admin_named(session, "ada")
    assert (
        admin_client.post(
            f"{ADMINS}/{me.id}/restore", data=with_code(session)
        ).status_code
        == HTTPStatus.NOT_FOUND
    )
    # Bringing back one who is not retired finds nobody to bring back.
    assert (
        admin_client.post(
            f"{ADMINS}/{current.id}/restore", data=with_code(session)
        ).status_code
        == HTTPStatus.NOT_FOUND
    )
    assert current.retired_at is None
    assert accounts.has_password(session, current.id)


def test_nobody_retires_themselves(admin_client: TestClient, session: Session) -> None:
    me = admin_named(session, "ada")
    refused = admin_client.post(f"{ADMINS}/{me.id}/retire", data=with_code(session))
    assert str(OWN_RETIRE) in text(refused)


def test_one_who_cannot_sign_in_changes_nobody(session: Session) -> None:
    """A request already waiting from a session just cut off, as when its
    sign-in was reset, or an invite not taken up: so someone who can sign
    in always remains."""
    ada, _ = new_admin(session)
    ben, _ = new_admin(session, "ben")
    carol, _ = new_admin(session, "carol")
    now = datetime.now(UTC)
    grace, _ = accounts.invite(session, "grace", None, ada.id, now, NO_MAIL)
    with pytest.raises(accounts.AdminRefused, match="not_found"):
        accounts.retire_admin(session, ada.id, grace.id, now, NO_MAIL)
    carol.retired_at = now
    accounts.reset_admin_sign_in(session, ada.id, ben.id, now, NO_MAIL)
    with pytest.raises(accounts.AdminRefused, match="not_found"):
        accounts.retire_admin(session, ben.id, ada.id, now, NO_MAIL)
    with pytest.raises(accounts.AdminRefused, match="not_found"):
        accounts.restore_admin(session, carol.id, ada.id, now, NO_MAIL)
    with pytest.raises(accounts.AdminRefused, match="not_found"):
        accounts.invite(session, "mallory", None, ada.id, now, NO_MAIL)
    # Two resetting each other at once: the second finds itself reset.
    with (
        capture_logs() as logs,
        pytest.raises(accounts.AdminRefused, match="not_found"),
    ):
        accounts.reset_admin_sign_in(session, ben.id, ada.id, now, NO_MAIL)
    # Told apart from a stale id: a session cut off, still at work.
    assert [(e["log_level"], e["action"], e["why"]) for e in logs] == [
        ("warning", "reset", "signed_out")
    ]
    assert ben.retired_at is None
    assert accounts.has_password(session, ben.id)


def test_an_invite_not_taken_up_may_always_go(
    admin_client: TestClient, session: Session
) -> None:
    me = admin_named(session, "ada")
    grace, _ = accounts.invite(
        session, "grace", None, me.id, datetime.now(UTC), NO_MAIL
    )
    assert (
        admin_client.post(
            f"{ADMINS}/{grace.id}/retire", data=with_code(session)
        ).status_code
        == HTTPStatus.SEE_OTHER
    )


def test_changes_here_ask_for_a_fresh_code(
    admin_client: TestClient, session: Session
) -> None:
    confirmed_long_ago(session)
    asked = admin_client.post(ADMINS, data=single_use(username="grace"))
    assert asked.status_code == HTTPStatus.FORBIDDEN
    assert (
        session.scalars(select(Admin).where(Admin.username == "grace")).first() is None
    )


def test_using_one_link_voids_the_others(session: Session) -> None:
    """An emailed reset leaves no recovery link live; asking by mail did not
    void it, as anyone may ask."""
    ben, _ = new_admin(session, "ben", email="ben@example.org")
    now = datetime.now(UTC)
    recovery = reset_link(session, ben, "recovery")
    emailed = accounts.emailed_reset(session, "ben", now)
    assert emailed is not None
    assert accounts.find_reset_link(session, recovery, now) is not None
    found = accounts.find_reset_link(session, emailed.token, now)
    assert found is not None
    accounts.use_reset_link(session, found[0], NEW_PASSWORD, now)
    assert accounts.find_reset_link(session, recovery, now) is None


def test_bringing_one_back_voids_their_links(
    admin_client: TestClient, session: Session
) -> None:
    ben, _ = new_admin(session, "ben")
    now = datetime.now(UTC)
    token = reset_link(session, ben)
    ben.retired_at = now
    session.flush()
    assert (
        admin_client.post(
            f"{ADMINS}/{ben.id}/restore", data=with_code(session)
        ).status_code
        == HTTPStatus.OK
    )
    assert accounts.find_reset_link(session, token, now) is None


def test_only_a_retired_administrator_is_brought_back(session: Session) -> None:
    ada, _ = new_admin(session)
    ben, _ = new_admin(session, "ben")
    with pytest.raises(accounts.AdminRefused, match="not_found"):
        accounts.restore_admin(session, ben.id, ada.id, datetime.now(UTC), NO_MAIL)
    assert accounts.has_password(session, ben.id)


def test_changing_another_needs_a_recent_code(
    admin_client: TestClient, session: Session
) -> None:
    """Within account_change_minutes of the code (30 by default), several
    changes go ahead without one; after, each is asked for one, even with
    the window for other sensitive actions open, as a stolen session's may
    be, and nothing changes without it."""
    ben, _ = new_admin(session, "ben")
    carol, _ = new_admin(session, "carol")
    code_typed_ago(session, 29)
    assert code_boxes(admin_client.get(f"{ADMINS}/{ben.id}").text) == 0
    retire = admin_client.post(f"{ADMINS}/{ben.id}/retire", data=single_use())
    assert retire.status_code == HTTPStatus.SEE_OTHER
    assert ben.retired_at is not None
    code_typed_ago(session, 31)
    page = admin_client.get(f"{ADMINS}/{carol.id}").text
    assert code_boxes(page) == 1  # Retiring; reset asks on its page.
    assert "Your code" in words_on(page)
    asked = admin_client.get(f"{ADMINS}/{carol.id}/reset").text
    assert code_boxes(asked) == 1
    assert "it needs your code: you haven't typed one recently" in words_on(asked)
    for action in ("reset", "retire"):
        asked = admin_client.post(f"{ADMINS}/{carol.id}/{action}", data=single_use())
        assert asked.status_code == HTTPStatus.FORBIDDEN
        assert code_boxes(asked.text) == 1
    asked = admin_client.post(f"{ADMINS}/{ben.id}/restore", data=single_use())
    assert asked.status_code == HTTPStatus.FORBIDDEN
    asked = admin_client.post(ADMINS, data=single_use(username="grace"))
    assert asked.status_code == HTTPStatus.FORBIDDEN
    assert accounts.has_password(session, carol.id)
    assert carol.retired_at is None
    assert ben.retired_at is not None


def test_at_0_minutes_each_change_asks_for_a_code(
    admin_client: TestClient, session: Session
) -> None:
    session.get_one(SignInSettings, 1).account_change_minutes = 0
    ben, _ = new_admin(session, "ben")
    code_typed_ago(session, 0)
    assert code_boxes(admin_client.get(ADMINS).text)
    asked = admin_client.post(f"{ADMINS}/{ben.id}/retire", data=single_use())
    assert asked.status_code == HTTPStatus.FORBIDDEN
    assert ben.retired_at is None


def test_a_code_typed_on_one_change_covers_the_next(
    admin_client: TestClient, session: Session
) -> None:
    ben, _ = new_admin(session, "ben")
    carol, _ = new_admin(session, "carol")
    code_typed_ago(session, 31)
    form = with_code(session)
    assert (
        admin_client.post(f"{ADMINS}/{ben.id}/retire", data=form).status_code
        == HTTPStatus.SEE_OTHER
    )
    again = admin_client.post(f"{ADMINS}/{carol.id}/retire", data=single_use())
    assert again.status_code == HTTPStatus.SEE_OTHER
    assert carol.retired_at is not None
    # And an invite, within the window, needs none.
    invited = admin_client.post(ADMINS, data=single_use(username="grace"))
    assert invited.status_code == HTTPStatus.OK


def test_every_administrator_is_told_of_a_change(
    make_client: Callable[..., TestClient], session: Session, sent_mail: SentMail
) -> None:
    """By mail if they gave an address, but not the one it was done to, who
    is told in their own words; and on the administrators page."""
    client = make_client(mailer=sent_mail)
    _, key = new_admin(session, email="ada@example.org")
    sign_in_with(client, key=key)
    ben, _ = new_admin(session, "ben", email="ben@example.org")
    new_admin(session, "carol", email="carol@example.org")
    new_admin(session, "dan")
    made = client.post(f"{ADMINS}/{ben.id}/reset", data=with_code(session))
    assert made.status_code == HTTPStatus.OK
    told = {m.to: m for m in sent_mail if m.kind == "activity"}
    assert set(told) == {"ada@example.org", "carol@example.org"}
    reset = activity.WORDS["sign_in_reset"]("ada", "ben")
    assert f"{reset}." in told["carol@example.org"].body
    assert [m.to for m in sent_mail if m.kind == "reset_link_made"] == [
        "ben@example.org"
    ]
    listed = text(client.get(ADMINS))
    assert "Recent changes" in listed
    assert reset in listed


def test_since_you_last_signed_in(
    make_client: Callable[..., TestClient], session: Session
) -> None:
    """What others changed since one's previous sign-in, on the home page;
    nothing on a first sign-in, and nothing one did oneself."""
    ada, _ = new_admin(session)
    ben, ben_key = new_admin(session, "ben")
    carol, _ = new_admin(session, "carol")
    theirs = make_client(address="192.0.2.80")
    assert sign_in_with(theirs, "ben", key=ben_key).status_code == HTTPStatus.SEE_OTHER
    assert "Since you last signed in" not in text(theirs.get(paths.HOME))
    now = datetime.now(UTC)
    accounts.retire_admin(session, carol.id, ada.id, now, NO_MAIL)
    accounts.restore_admin(session, carol.id, ben.id, now, NO_MAIL)
    later = make_client(address="192.0.2.81")
    assert (
        sign_in_with(later, "ben", key=ben_key, later=True).status_code
        == HTTPStatus.SEE_OTHER
    )
    home = text(later.get(paths.HOME))
    assert "Since you last signed in" in home
    assert "ada retired carol" in home
    assert "ben brought back carol" not in home


def test_the_operators_changes_say_so(session: Session) -> None:
    ben, _ = new_admin(session, "ben")
    activity.record(session, "retired", None, ben.id, NO_MAIL)
    assert activity.recent(session)[0].words == activity.WORDS["retired"](
        str(activity.OPERATOR), "ben"
    )


def test_every_kind_of_activity_has_its_words() -> None:
    assert set(activity.WORDS) == set(ACTIVITY_KINDS)


def test_a_change_sent_again_spends_no_code(
    admin_client: TestClient, session: Session
) -> None:
    """As Back then Forward sends it, with the code already used: it says it
    was sent, and nothing is done again."""
    ben, _ = new_admin(session, "ben")
    form = with_code(session)
    assert (
        admin_client.post(f"{ADMINS}/{ben.id}/retire", data=form).status_code
        == HTTPStatus.SEE_OTHER
    )
    again = admin_client.post(f"{ADMINS}/{ben.id}/retire", data=form)
    assert again.status_code == HTTPStatus.CONFLICT
    assert "nothing was done again" in text(again)


def test_a_key_spent_by_another_form_does_not_skip_the_code(
    admin_client: TestClient, session: Session
) -> None:
    ben, _ = new_admin(session, "ben")
    carol, _ = new_admin(session, "carol")
    form = with_code(session)
    assert (
        admin_client.post(f"{ADMINS}/{ben.id}/reset", data=form).status_code
        == HTTPStatus.OK
    )
    taken = admin_client.post(f"{ADMINS}/{carol.id}/retire", data={FIELD: form[FIELD]})
    assert taken.status_code == HTTPStatus.CONFLICT
    assert carol.retired_at is None


def test_the_operators_recovery_link_is_told(session: Session) -> None:
    new_admin(session)
    token = "a recovery token the operator set, long"
    accounts.recover(
        session,
        token,
        token,
        "ada",
        "192.0.2.90",
        datetime.now(UTC),
        NO_MAIL,
        RateLimits(),
    )
    assert activity.recent(session)[0].words == activity.WORDS["recovery_link_made"](
        str(activity.OPERATOR), "ada"
    )


def test_a_change_sent_again_once_its_code_lapsed_spends_none(
    admin_client: TestClient, session: Session
) -> None:
    """Back then Forward, half an hour on: said so before a code is asked
    for, with a way back to the page it came from."""
    ben, _ = new_admin(session, "ben")
    code_typed_ago(session, 31)
    form = with_code(session)
    assert (
        admin_client.post(f"{ADMINS}/{ben.id}/retire", data=form).status_code
        == HTTPStatus.SEE_OTHER
    )
    code_typed_ago(session, 31)
    me = admin_named(session, "ada")
    left = accounts.recovery_codes_left(session, me.id)
    # The page it was on, as its form carries it
    # (single_use_forms.single_use_field).
    again = admin_client.post(
        f"{ADMINS}/{ben.id}/retire", data=form | {"back": f"{ADMINS}/{ben.id}"}
    )
    assert again.status_code == HTTPStatus.CONFLICT
    assert "nothing was done again" in text(again)
    assert f"{ADMINS}/{ben.id}" in addresses(again.text)
    assert accounts.recovery_codes_left(session, me.id) == left


def test_the_first_change_after_signing_in_asks_for_a_code(
    admin_client: TestClient, session: Session
) -> None:
    """The code typed to sign in, or for another sensitive action, does not
    count: a session stolen just after sign-in gets nothing without one."""
    ben, _ = new_admin(session, "ben")
    carol, _ = new_admin(session, "carol")
    assert code_boxes(admin_client.get(f"{ADMINS}/{ben.id}").text)
    asked = admin_client.post(f"{ADMINS}/{ben.id}/retire", data=single_use())
    assert asked.status_code == HTTPStatus.FORBIDDEN
    me = admin_named(session, "ada")
    first = accounts.make_recovery_codes(session, me.id, datetime.now(UTC))[0]
    confirmed = admin_client.post(
        paths.CONFIRM, data={guards.CONFIRM_FIELD: first, "next": ADMINS}
    )
    assert confirmed.status_code == HTTPStatus.SEE_OTHER
    asked = admin_client.post(f"{ADMINS}/{ben.id}/retire", data=single_use())
    assert asked.status_code == HTTPStatus.FORBIDDEN
    form = with_code(session)
    assert (
        admin_client.post(f"{ADMINS}/{ben.id}/retire", data=form).status_code
        == HTTPStatus.SEE_OTHER
    )
    retire_carol = admin_client.post(f"{ADMINS}/{carol.id}/retire", data=single_use())
    assert retire_carol.status_code == HTTPStatus.SEE_OTHER


def test_a_link_page_offers_a_copy_and_a_qr_code(
    admin_client: TestClient, session: Session
) -> None:
    """Passed on by hand still: one click copies it, or a phone scans it."""
    ben, _ = new_admin(session, "ben")
    made = admin_client.post(f"{ADMINS}/{ben.id}/reset", data=with_code(session))
    link = link_on(made.text)
    assert read(made.text).all("*", data_copy="link")
    # Exact markup on purpose: the page holds this very code, as drawn.
    assert str(qr_svg(link)) in made.text


def test_administrators_sort_by_each_heading_and_show_25_50_100_or_all(
    admin_client: TestClient, session: Session
) -> None:
    """By name unless a heading sorts them; pressed again, the other way
    (Ali, 2026-11-15, inventory-tng-qwb)."""
    for name, email in (("bravo", None), ("alpha", "alpha@example.org")):
        session.add(Admin(username=name, email=email))
    session.commit()
    using = accounts.admins_using_totp(session)
    rows = session.scalars(select(Admin).where(Admin.retired_at.is_(None))).all()

    def listed(**query: str) -> list[str]:
        page = admin_client.get(ADMINS, params=query).text
        return row_links(page, ADMINS)

    by_name = sorted((a.username for a in rows), key=str.lower)
    assert listed() == by_name
    assert listed(sort="name", order="desc") == by_name[::-1]
    with_email = [a.username for a in rows if a.email]
    assert listed(sort="email")[: len(with_email)] == sorted(with_email, key=str.lower)
    assert listed(sort="email", order="asc")[-len(with_email) :] == sorted(
        with_email, key=str.lower
    )
    with_totp = sorted((a.username for a in rows if a.id in using), key=str.lower)
    assert listed(sort="authenticator")[: len(with_totp)] == with_totp
    page = read(admin_client.get(ADMINS).text)
    assert sorted_columns(page) == [
        ("ascending", "Administrator", f"{ADMINS}?sort=name&order=desc")
    ]
    assert ("Authenticator", f"{ADMINS}?sort=authenticator") in links(page)
    assert read(page).one("a", "50", aria_current="page").attrs["href"] == ADMINS
    assert len(listed(per="25")) == len(rows)
