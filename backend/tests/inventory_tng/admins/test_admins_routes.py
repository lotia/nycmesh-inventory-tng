"""Administrators: inviting, resetting sign-in, retiring and bringing back
(admins/admins_routes.py, admins_list_page.py)."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Final, NoReturn

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import select
from sqlalchemy.orm import Session
from structlog.testing import capture_logs

from inventory_tng.admins import accounts, activity, guards, mail_messages, paths
from inventory_tng.admins.accounts import username_problem
from inventory_tng.admins.admins_routes import LINK_FINISHED
from inventory_tng.admins.forms import OWN_RESET, OWN_RETIRE, TAKEN
from inventory_tng.admins.paths import ADMINS
from inventory_tng.core.settings import RateLimits
from inventory_tng.models.admins import ACTIVITY_KINDS, Admin, PasswordLink
from inventory_tng.models.site_settings import SignInSettings
from inventory_tng.web.qr_codes import qr_svg
from inventory_tng.web.single_use_forms import FIELD
from inventory_tng.web.typed_emails import NOT_AN_EMAIL, PLAIN_ONLY

from helpers.client_apps import app_of
from helpers.mail import NO_MAIL, SentMail
from helpers.markup import (
    Element,
    addresses,
    box_values,
    button,
    forms,
    hidden_fields,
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
    open_link,
    password_link,
    save_password,
    sign_in_with,
    signed_in_admin,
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
    done = save_password(theirs, token_of(link_on(made.text)), NEW_PASSWORD)
    assert done.status_code == HTTPStatus.SEE_OTHER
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
    assert f"{paths.PASSWORD}?token=" in link
    grace = admin_named(session, "grace")
    assert not accounts.has_password(session, grace.id)
    assert "No password yet: they set one with the link" in text(
        admin_client.get(f"{ADMINS}/{grace.id}")
    )
    # Grace opens it, sets a password, signs in, and is asked for an
    # authenticator, as TOTP is required.
    theirs = make_client(app_of(admin_client), address="192.0.2.70")
    done = save_password(theirs, token_of(link), NEW_PASSWORD)
    assert done.status_code == HTTPStatus.SEE_OTHER
    assert (
        sign_in_with(theirs, "grace", NEW_PASSWORD).status_code == HTTPStatus.SEE_OTHER
    )
    assert theirs.get(paths.HOME).headers["location"] == paths.NEW_AUTHENTICATOR
    # Told they were invited; not warned that their first password "changed".
    assert [m.kind for m in sent_mail] == ["invited"]
    # Naming who invited them.
    assert sent_mail[0] == mail_messages.invited("ada")("grace@example.org", grace.id)
    assert sent_mail[0].body.startswith("ada, an administrator of")


def test_resetting_an_invite_replaces_its_link(
    admin_client: TestClient, session: Session
) -> None:
    me = admin_named(session, "ada")
    now = datetime.now(UTC)
    grace, first = accounts.invite(session, "grace", None, me.id, now, NO_MAIL)
    made = admin_client.post(f"{ADMINS}/{grace.id}/reset", data=with_code(session))
    assert made.status_code == HTTPStatus.OK
    # Nothing to reset: a new invite, which tells them nothing changed.
    assert "Their sign-in is reset" not in text(made)
    assert "Copy this link and share it with grace" in text(made)
    assert accounts.find_password_link(session, first, now) is None
    assert accounts.find_password_link(session, token_of(link_on(made.text)), now)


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
        ({"username": "grace", "email": "grace@bücher.example"}, PLAIN_ONLY),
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
    theirs = make_client(app_of(client), address="192.0.2.71")
    assert sign_in_with(theirs, "ben", key=ben_key).status_code == HTTPStatus.SEE_OTHER
    assert theirs.get(paths.HOME).status_code == HTTPStatus.OK
    emailed = accounts.emailed_reset(session, "ben", datetime.now(UTC))
    assert emailed is not None
    made = client.post(f"{ADMINS}/{ben.id}/reset", data=with_code(session))
    assert [m.kind for m in sent_mail] == ["reset_link_made"]
    assert theirs.get(paths.HOME).headers["location"].startswith(paths.SIGN_IN)
    now = datetime.now(UTC)
    assert accounts.current_sessions(session, ben.id, now) == []
    assert accounts.find_password_link(session, emailed.token, now) is None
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
    token = password_link(session, ben)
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
    assert accounts.find_password_link(session, token, now) is None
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
    assert "Copy this link and share it with" in text(made)
    assert ben.retired_at is None
    assert [m.kind for m in sent_mail] == ["retired", "restored"]
    theirs = make_client(app_of(admin_client), address="192.0.2.72")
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
    with pytest.raises(accounts.AdminRefused, match="not_found"):
        accounts.mail_made_link(session, ben.id, 1, "t", ada.id, now, NO_MAIL, "l")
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
    recovery = password_link(session, ben, "recovery")
    emailed = accounts.emailed_reset(session, "ben", now)
    assert emailed is not None
    assert accounts.find_password_link(session, recovery, now) is not None
    found = accounts.find_password_link(session, emailed.token, now)
    assert found is not None
    accounts.use_password_link(session, found[0], NEW_PASSWORD, now)
    assert accounts.find_password_link(session, recovery, now) is None


def test_bringing_one_back_voids_their_links(
    admin_client: TestClient, session: Session
) -> None:
    ben, _ = new_admin(session, "ben")
    now = datetime.now(UTC)
    token = password_link(session, ben)
    ben.retired_at = now
    session.flush()
    assert (
        admin_client.post(
            f"{ADMINS}/{ben.id}/restore", data=with_code(session)
        ).status_code
        == HTTPStatus.OK
    )
    assert accounts.find_password_link(session, token, now) is None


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
    """By mail if they asked and gave an address, but not the one it was
    done to, who is told in their own words whatever they asked; and on
    the administrators page."""
    client = make_client(mailer=sent_mail)
    _, key = new_admin(session, email="ada@example.org", activity_mail=True)
    sign_in_with(client, key=key)
    ben, _ = new_admin(session, "ben", email="ben@example.org")
    new_admin(session, "carol", email="carol@example.org", activity_mail=True)
    new_admin(session, "dan", activity_mail=True)
    new_admin(session, "erin", email="erin@example.org")  # Never asked.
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


def test_home_lists_what_the_line_counts(
    admin_client: TestClient, session: Session
) -> None:
    """Home's "Since you last looked" lists exactly the changes other
    pages count, and shows no count line itself (Ali, 2026-11-30, New York
    time): none of one's own, and none once the list has been opened."""
    ada = admin_named(session, "ada")
    ben, _ = new_admin(session, "ben")
    carol, _ = new_admin(session, "carol")
    assert "Since you last looked" not in text(admin_client.get(paths.HOME))
    now = datetime.now(UTC)
    accounts.retire_admin(session, carol.id, ben.id, now, NO_MAIL)
    accounts.restore_admin(session, carol.id, ada.id, now, NO_MAIL)  # Her own.
    accounts.reset_admin_sign_in(session, carol.id, ben.id, now, NO_MAIL)
    page = admin_client.get(paths.HOME)
    assert unseen_line(page) == ""
    since = read(page.text).one("section", id="since")
    assert "Since you last looked" in since.text
    listed = [li.text for li in since.all("li")]
    assert len(listed) == activity.unseen(session, ada.id)
    assert unseen_line(admin_client.get(paths.ACCOUNT)).startswith(
        f"{len(listed)} changes"
    )
    assert "ben retired carol" in listed[1]
    assert "ben reset carol's sign-in" in listed[0]
    assert "ada brought back carol" not in since.text
    admin_client.get(ADMINS)
    assert "Since you last looked" not in text(admin_client.get(paths.HOME))


def unseen_line(page: Response) -> str:
    """The line at the top of an admin page counting others' changes since
    the list was last opened, with where its link goes; "" without one."""
    found = read(page.text).all("p", class_="warning")
    lines = [p for p in found if "since you last looked" in p.text]
    return " ".join(f"{p.text} -> {links(p)[0][1]}" for p in lines)


def test_admin_pages_count_others_changes_until_the_list_is_opened(
    admin_client: TestClient, session: Session
) -> None:
    """Counted per administrator (Ali, 2026-11-29, New York time): others'
    changes since they last opened the administrators page, on every admin
    page but Home, as a plain link (Ali, 2026-11-30, New York time); their
    own are not counted, and opening the list clears it, for them alone."""
    ada = admin_named(session, "ada")
    ben, _ = new_admin(session, "ben")
    carol, _ = new_admin(session, "carol")
    now = datetime.now(UTC)
    assert activity.unseen(session, ben.id) == 0
    assert unseen_line(admin_client.get(paths.ACCOUNT)) == ""
    accounts.retire_admin(session, carol.id, ben.id, now, NO_MAIL)
    one = "1 change to administrators since you last looked. See it."
    for path in (paths.ACCOUNT, f"{ADMINS}/{carol.id}"):
        assert unseen_line(admin_client.get(path)) == f"{one} -> {ADMINS}#changes"
    accounts.restore_admin(session, carol.id, ada.id, now, NO_MAIL)  # Her own.
    accounts.reset_admin_sign_in(session, carol.id, ben.id, now, NO_MAIL)
    assert unseen_line(admin_client.get(paths.ACCOUNT)).startswith(
        "2 changes to administrators since you last looked. See them."
    )
    assert activity.unseen(session, ben.id) == 1  # Ada's restore.
    assert unseen_line(admin_client.get(ADMINS)) == ""
    assert unseen_line(admin_client.get(paths.ACCOUNT)) == ""
    assert activity.unseen(session, ben.id) == 1
    accounts.retire_admin(session, carol.id, ben.id, now, NO_MAIL)
    assert unseen_line(admin_client.get(paths.ACCOUNT)).startswith("1 change")


def test_the_list_shows_every_change_not_yet_seen_before_clearing_them(
    admin_client: TestClient, session: Session
) -> None:
    """More unseen than a page lists are all shown, so none is cleared
    unshown; once seen, the list is back to the newest."""
    ben, _ = new_admin(session, "ben")
    more = activity.SHOWN + 3
    for _ in range(more):
        activity.record(session, "retired", None, ben.id, NO_MAIL)
    listed = read(admin_client.get(ADMINS).text).one("section", id="changes")
    assert len(listed.all("li")) == more
    listed = read(admin_client.get(ADMINS).text).one("section", id="changes")
    assert len(listed.all("li")) == activity.SHOWN


def test_no_count_while_an_authenticator_must_be_set_up(
    client: TestClient, session: Session
) -> None:
    """The list would send them back to the setup page, so it is not
    linked from there."""
    ada, _ = new_admin(session, totp=False)
    ben, _ = new_admin(session, "ben")
    activity.record(session, "retired", None, ben.id, NO_MAIL)
    assert activity.unseen(session, ada.id) == 1
    sign_in_with(client)
    assert unseen_line(client.get(paths.NEW_AUTHENTICATOR)) == ""


def test_one_invited_starts_with_what_came_before_seen(session: Session) -> None:
    ada, _ = new_admin(session)
    ben, _ = new_admin(session, "ben")
    accounts.retire_admin(session, ben.id, ada.id, datetime.now(UTC), NO_MAIL)
    grace, _ = accounts.invite(
        session, "grace", None, ada.id, datetime.now(UTC), NO_MAIL
    )
    assert activity.unseen(session, grace.id) == 0
    # Ada's retire and invite.
    assert activity.unseen(session, ben.id) == len(activity.recent(session))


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


# Mailing a link from its page (Ali, 2026-11-29, New York time): an invite
# or a bring-back with an address, where the server can send mail.

MAILED_FOR: Final = "It works once, for a day after this mail was sent."


def mail_forms(page: str) -> list[Element]:
    """The forms on a link's page that mail it."""
    return [f for f in read(page).all("form") if f.attrs["action"].endswith("/mail")]


def mail_form(page: str) -> Element:
    (form,) = mail_forms(page)
    return form


def mail_it(client: TestClient, session: Session, made: Response) -> Response:
    """Mail it, as its page's form sends it, with a code."""
    form = mail_form(made.text)
    fields = dict(hidden_fields(form))
    return client.post(form.attrs["action"], data=with_code(session, **fields))


def mailing_client(
    make_client: Callable[..., TestClient],
    session: Session,
    sent_mail: SentMail | None,
) -> TestClient:
    """Signed in as Ada, mail going to `sent_mail`; none sent if None."""
    return signed_in_admin(session, make_client(mailer=sent_mail))


def invited_page(client: TestClient, session: Session) -> Response:
    form = {"username": "grace", "email": "grace@example.org"}
    return client.post(ADMINS, data=with_code(session, **form))


def finish(
    how: str,
    make_client: Callable[..., TestClient],
    client: TestClient,
    session: Session,
    made: Response,
) -> None:
    """Finish the link `made` shows: replaced, opened or ran out."""
    if how == "replaced":
        grace = admin_named(session, "grace")
        client.post(f"{ADMINS}/{grace.id}/reset", data=with_code(session))
    elif how == "opened":
        theirs = make_client(app_of(client), address="192.0.2.74")
        open_link(theirs, token_of(link_on(made.text)))
    else:
        for row in session.scalars(select(PasswordLink)):
            row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        session.flush()


def test_mailing_an_invite_from_its_page(
    make_client: Callable[..., TestClient], session: Session, sent_mail: SentMail
) -> None:
    client = mailing_client(make_client, session, sent_mail)
    made = invited_page(client, session)
    link = link_on(made.text)
    assert button(made.text, "Mail it to grace@example.org")
    grace = admin_named(session, "grace")
    with capture_logs() as logs:
        mailed = mail_it(client, session, made)
    assert mailed.status_code == HTTPStatus.OK
    assert mailed.headers["cache-control"] == "no-store"
    # The link stays, to copy, and is not offered by mail again.
    assert link_on(mailed.text) == link
    assert "Mailed to grace@example.org." in text(mailed)
    assert not mail_forms(mailed.text)
    assert [m.kind for m in sent_mail] == ["invited", "invite_link"]
    assert sent_mail[1] == mail_messages.made_link("ada", "invite", link)(
        "grace@example.org", grace.id
    )
    body = sent_mail[1].body
    assert f"\n\n{link}\n\n" in body
    assert MAILED_FOR in body
    assert body.endswith("If you don't know ada, ignore this mail.")
    # Only the mail carries the token: no log line does.
    assert token_of(link) not in repr(logs)
    assert {"event": "password link mailed", "kind": "invite"}.items() <= next(
        line for line in logs if line["event"] == "password link mailed"
    ).items()
    assert activity.recent(session)[0].words == (
        "ada mailed grace the link they made for them"
    )
    # It still works, for a day from the mail.
    (row,) = session.scalars(
        select(PasswordLink).where(PasswordLink.admin_id == grace.id)
    )
    assert row.expires_at > datetime.now(UTC) + accounts.MADE_LINK_LIFETIME - timedelta(
        minutes=1
    )
    theirs = make_client(app_of(client), address="192.0.2.73")
    done = save_password(theirs, token_of(link), NEW_PASSWORD)
    assert done.status_code == HTTPStatus.SEE_OTHER


def test_mailing_a_bring_back_from_its_page(
    make_client: Callable[..., TestClient], session: Session, sent_mail: SentMail
) -> None:
    client = mailing_client(make_client, session, sent_mail)
    ben, _ = new_admin(session, "ben", email="ben@example.org")
    ben.retired_at = datetime.now(UTC)
    session.flush()
    made = client.post(f"{ADMINS}/{ben.id}/restore", data=with_code(session))
    link = link_on(made.text)
    mailed = mail_it(client, session, made)
    assert "Mailed to ben@example.org." in text(mailed)
    assert [m.kind for m in sent_mail] == ["restored", "restore_link"]
    assert sent_mail[1].subject == sent_mail[0].subject
    assert f"\n\n{link}\n\n" in sent_mail[1].body
    assert MAILED_FOR in sent_mail[1].body
    assert sent_mail[1].body.startswith("ada, another administrator,")


@pytest.mark.parametrize(
    "case",
    ["no mail", "a reset", "a reset of one never set up", "no address"],
    ids=lambda case: case,
)
def test_mail_it_is_offered_only_for_an_invite_or_bring_back_with_an_address(
    make_client: Callable[..., TestClient], session: Session, case: str
) -> None:
    """A reset stays copy-only: one is often made as the account, and its
    mailbox, may be compromised."""
    client = mailing_client(
        make_client, session, SentMail() if case != "no mail" else None
    )
    if case == "a reset":
        ben, _ = new_admin(session, "ben", email="ben@example.org")
        made = client.post(f"{ADMINS}/{ben.id}/reset", data=with_code(session))
    elif case == "a reset of one never set up":
        # Which makes an invite (accounts._reissue): a reset still.
        invited_page(client, session)
        grace = admin_named(session, "grace")
        made = client.post(f"{ADMINS}/{grace.id}/reset", data=with_code(session))
    else:
        email = "" if case == "no address" else "grace@example.org"
        made = client.post(
            ADMINS, data=with_code(session, username="grace", email=email)
        )
    assert made.status_code == HTTPStatus.OK
    assert "Mail it" not in text(made)
    assert not mail_forms(made.text)


def test_a_resets_invite_is_not_mailed_when_sent_by_hand(
    make_client: Callable[..., TestClient], session: Session, sent_mail: SentMail
) -> None:
    """Its page offers no Mail it, and a form made by hand, with the link's
    id and token, is not found either: a reset stays copy-only."""
    client = mailing_client(make_client, session, sent_mail)
    invited_page(client, session)
    grace = admin_named(session, "grace")
    made = client.post(f"{ADMINS}/{grace.id}/reset", data=with_code(session))
    link_id = max(
        session.scalars(
            select(PasswordLink.id).where(PasswordLink.admin_id == grace.id)
        )
    )
    with capture_logs() as logs:
        sent = client.post(
            f"{ADMINS}/{grace.id}/links/{link_id}/mail",
            data=with_code(session, link_token=token_of(link_on(made.text))),
        )
    assert sent.status_code == HTTPStatus.NOT_FOUND
    assert "invite_link" not in [m.kind for m in sent_mail]
    assert session.get_one(PasswordLink, link_id).mailed_at is None
    assert any(
        {"action": "mail_link", "why": "no_such_link"}.items() <= line.items()
        for line in logs
    )


def test_without_mail_mailing_is_not_found(
    make_client: Callable[..., TestClient], session: Session
) -> None:
    """Sent anyway, as from a page shown before mail was turned off."""
    client = mailing_client(make_client, session, None)
    made = invited_page(client, session)
    grace = admin_named(session, "grace")
    (link_id,) = session.scalars(
        select(PasswordLink.id).where(PasswordLink.admin_id == grace.id)
    )
    sent = client.post(
        f"{ADMINS}/{grace.id}/links/{link_id}/mail",
        data=with_code(session, link_token=token_of(link_on(made.text))),
    )
    assert sent.status_code == HTTPStatus.NOT_FOUND


@pytest.mark.parametrize("how", ["replaced", "opened", "ran out"])
def test_a_finished_link_is_not_mailed(
    make_client: Callable[..., TestClient],
    session: Session,
    sent_mail: SentMail,
    how: str,
) -> None:
    client = mailing_client(make_client, session, sent_mail)
    made = invited_page(client, session)
    finish(how, make_client, client, session, made)
    sent_mail.clear()
    refused = mail_it(client, session, made)
    assert refused.status_code == HTTPStatus.BAD_REQUEST, how
    assert str(LINK_FINISHED) in text(refused)
    assert sent_mail == []


def test_their_page_drawn_at_a_refused_mailing_goes_back_to_itself(
    make_client: Callable[..., TestClient], session: Session, sent_mail: SentMail
) -> None:
    """Drawn again at the mailing's address, which answers only POST, their
    page's single-use form (retire) carries their page's own address as its
    way back, which answers GET (inventory-tng-v57l)."""
    client = mailing_client(make_client, session, sent_mail)
    made = invited_page(client, session)
    finish("ran out", make_client, client, session, made)
    refused = mail_it(client, session, made)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    grace = admin_named(session, "grace")
    theirs = f"{ADMINS}/{grace.id}"
    assert box_values(refused.text, "back") == [theirs]
    assert client.get(theirs).status_code == HTTPStatus.OK


def test_a_reset_sent_again_goes_back_to_their_page(
    admin_client: TestClient, session: Session
) -> None:
    """Back then Forward on a reset, the window closed: answered before a
    code is asked for, with a way back to their page, as its route says,
    not to the page asking first (inventory-tng-v57l)."""
    ben, _ = new_admin(session, "ben")
    theirs = f"{ADMINS}/{ben.id}"
    asking = admin_client.get(f"{theirs}/reset")
    assert box_values(asking.text, "back") == [theirs]
    form = with_code(session, **dict(hidden_fields(asking.text)))
    assert admin_client.post(f"{theirs}/reset", data=form).status_code == HTTPStatus.OK
    confirmed_long_ago(session)
    again = admin_client.post(f"{theirs}/reset", data=form)
    assert again.status_code == HTTPStatus.CONFLICT
    assert ("Go back", theirs) in links(again.text)
    assert admin_client.get(theirs).status_code == HTTPStatus.OK


def test_another_link_or_token_is_not_found(
    make_client: Callable[..., TestClient], session: Session, sent_mail: SentMail
) -> None:
    client = mailing_client(make_client, session, sent_mail)
    made = invited_page(client, session)
    form = mail_form(made.text)
    fields = dict(hidden_fields(form))
    action = form.attrs["action"]
    other = action.replace("/links/", "/links/9")
    for path, token in ((action, "not-its-token"), (other, fields["link_token"])):
        # Each with a key of its own (with_code).
        sent = client.post(path, data=with_code(session, link_token=token))
        assert sent.status_code == HTTPStatus.NOT_FOUND
    assert [m.kind for m in sent_mail] == ["invited"]


@pytest.mark.parametrize("window_open", [True, False])
def test_mailing_is_sent_once(
    make_client: Callable[..., TestClient],
    session: Session,
    sent_mail: SentMail,
    window_open: bool,
) -> None:
    """Sent again with the same form, as a double press or Back then
    Forward does: said so, in the mailing form's own words
    (guards.MAIL_LINK), and mailed once. With the window closed, answered
    before a code is asked for (guards._confirmed)."""
    client = mailing_client(make_client, session, sent_mail)
    made = invited_page(client, session)
    form = mail_form(made.text)
    data = with_code(session, **dict(hidden_fields(form)))
    assert client.post(form.attrs["action"], data=data).status_code == HTTPStatus.OK
    if not window_open:
        code_typed_ago(session, 31, window_open=False)
    again = client.post(form.attrs["action"], data=data)
    assert again.status_code == HTTPStatus.CONFLICT
    assert "mailed the link then. It wasn't mailed again." in text(again)
    grace = admin_named(session, "grace")
    assert ("Go back", f"{ADMINS}/{grace.id}") in links(again.text)
    assert [m.kind for m in sent_mail] == ["invited", "invite_link"]


def test_mailing_from_another_site_is_refused(
    make_client: Callable[..., TestClient], session: Session, sent_mail: SentMail
) -> None:
    client = mailing_client(make_client, session, sent_mail)
    made = invited_page(client, session)
    form = mail_form(made.text)
    sent = client.post(
        form.attrs["action"],
        data=with_code(session, **dict(hidden_fields(form))),
        headers={"sec-fetch-site": "cross-site"},
    )
    assert sent.status_code == HTTPStatus.FORBIDDEN
    assert [m.kind for m in sent_mail] == ["invited"]


def test_mailing_once_the_window_closed_asks_for_a_code_carrying_the_link(
    make_client: Callable[..., TestClient], session: Session, sent_mail: SentMail
) -> None:
    """The token is carried into the code page as the link's page showed
    it (guards.MAIL_LINK), and the mail goes once the code is typed."""
    client = mailing_client(make_client, session, sent_mail)
    made = invited_page(client, session)
    form = mail_form(made.text)
    fields = dict(hidden_fields(form))
    code_typed_ago(session, 31, window_open=False)
    asked = client.post(form.attrs["action"], data=fields)
    assert asked.status_code == HTTPStatus.FORBIDDEN
    carried = dict(hidden_fields(asked.text))
    assert carried["link_token"] == fields["link_token"]
    mailed = client.post(form.attrs["action"], data=with_code(session, **carried))
    assert "Mailed to grace@example.org." in text(mailed)
    assert [m.kind for m in sent_mail] == ["invited", "invite_link"]


def test_a_link_is_mailed_once(
    make_client: Callable[..., TestClient], session: Session, sent_mail: SentMail
) -> None:
    """Sent again as a new form, as no page offers: refused, so mailing
    can't keep a link alive by starting its day again and again."""
    client = mailing_client(make_client, session, sent_mail)
    made = invited_page(client, session)
    form = mail_form(made.text)
    fields = dict(hidden_fields(form))
    assert mail_it(client, session, made).status_code == HTTPStatus.OK
    grace = admin_named(session, "grace")
    (row,) = session.scalars(
        select(PasswordLink).where(PasswordLink.admin_id == grace.id)
    )
    mailed_until = row.expires_at
    with capture_logs() as logs:
        again = client.post(
            form.attrs["action"],
            data=with_code(session, link_token=fields["link_token"]),
        )
    assert again.status_code == HTTPStatus.NOT_FOUND
    assert [m.kind for m in sent_mail] == ["invited", "invite_link"]
    session.refresh(row)
    assert row.expires_at == mailed_until
    assert {"action": "mail_link", "why": "mailed"}.items() <= next(
        line for line in logs if line.get("action") == "mail_link"
    ).items()


def test_only_its_maker_may_mail_a_link(
    make_client: Callable[..., TestClient], session: Session, sent_mail: SentMail
) -> None:
    """Another administrator, with the link's id and token, is not found."""
    client = mailing_client(make_client, session, sent_mail)
    made = invited_page(client, session)
    form = mail_form(made.text)
    fields = dict(hidden_fields(form))
    _, ben_key = new_admin(session, "ben")
    bens = make_client(app_of(client), address="192.0.2.75", mailer=sent_mail)
    sign_in_with(bens, "ben", key=ben_key)
    sent = bens.post(
        form.attrs["action"],
        data=with_code(session, "ben", link_token=fields["link_token"]),
    )
    assert sent.status_code == HTTPStatus.NOT_FOUND
    assert [m.kind for m in sent_mail] == ["invited"]


@pytest.mark.parametrize("how", ["opened", "ran out"])
def test_a_wrong_token_is_not_found_even_for_a_finished_link(
    make_client: Callable[..., TestClient],
    session: Session,
    sent_mail: SentMail,
    how: str,
) -> None:
    """While its hash is kept, a token not its learns nothing of it."""
    client = mailing_client(make_client, session, sent_mail)
    made = invited_page(client, session)
    finish(how, make_client, client, session, made)
    sent = client.post(
        mail_form(made.text).attrs["action"],
        data=with_code(session, link_token="not-its-token"),
    )
    assert sent.status_code == HTTPStatus.NOT_FOUND, how


def test_only_mailing_a_link_may_carry_its_token(
    make_client: Callable[..., TestClient], session: Session, sent_mail: SentMail
) -> None:
    """Any other confirmed form sending link_token is refused, window open
    or not, as with any other secret field (guards._confirmed)."""
    client = mailing_client(make_client, session, sent_mail)
    ben, _ = new_admin(session, "ben", email="ben@example.org")
    sent = client.post(
        f"{ADMINS}/{ben.id}/reset", data=with_code(session, link_token="anything")
    )
    assert sent.status_code == HTTPStatus.BAD_REQUEST


def test_a_refused_invite_draws_the_list_again_as_it_was(
    admin_client: TestClient, session: Session
) -> None:
    """The invite form sends the list's view, so a username refused comes
    back above the same page, sorted as it was, and a fresh code asked for
    first sends it on; sent again, it goes back to that view too
    (inventory-tng-ue1e)."""
    for number in range(30):
        session.add(Admin(username=f"sized{number:03}"))
    session.commit()
    view = "sort=name&order=desc&per=25&page=2"
    page = admin_client.get(f"{ADMINS}?{view}").text
    assert ("post", f"{ADMINS}?{view}") in forms(page)
    taken = with_code(session, username="ADA")
    refused = admin_client.post(f"{ADMINS}?{view}", data=taken)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert str(TAKEN) in text(refused)
    assert "Page 2 of 2" in text(refused)
    assert row_links(refused.text, ADMINS) == row_links(page, ADMINS)
    assert ("post", f"{ADMINS}?{view}") in forms(refused.text)
    assert ("back", f"{ADMINS}?{view}") in hidden_fields(refused.text)
    sent = with_code(session, username="grace")
    assert admin_client.post(f"{ADMINS}?{view}", data=sent).status_code == HTTPStatus.OK
    again = admin_client.post(f"{ADMINS}?{view}", data=sent)
    assert again.status_code == HTTPStatus.CONFLICT
    assert ("Go back", f"{ADMINS}?{view}") in links(again.text)
    confirmed_long_ago(session)
    asked = admin_client.post(f"{ADMINS}?{view}", data=single_use(username="ADA"))
    assert asked.status_code == HTTPStatus.FORBIDDEN
    assert ("post", f"{ADMINS}?{view}") in forms(asked.text)
