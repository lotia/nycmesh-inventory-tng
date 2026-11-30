"""The database's rules for administrators and signing in (the initial
migration, docs/decisions/0012)."""

from datetime import UTC, datetime, timedelta
from typing import Final

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from inventory_tng.admins import accounts
from inventory_tng.models.admins import (
    USERNAME_LENGTH,
    Admin,
    AdminPassword,
    AdminSession,
    Authenticator,
    PasswordLink,
    RecoveryCode,
)
from inventory_tng.models.site_settings import SignInSettings

from helpers.rows import add, flagged_columns, history, violates

LATER: Final = datetime.now(UTC) + timedelta(days=1)
# The tables of these models with history (devices' are test_devices.py's).
ADMIN_HISTORY_TABLES: Final = frozenset(
    model.__tablename__
    for model in (Admin, AdminPassword, Authenticator, PasswordLink, RecoveryCode)
)


@pytest.fixture
def admin(session: Session) -> Admin:
    return add(session, Admin(username="ada"))


@pytest.fixture
def other(session: Session) -> Admin:
    return add(session, Admin(username="ben"))


def test_the_migration_makes_the_settings_row_with_its_defaults(
    session: Session,
) -> None:
    settings = session.scalars(select(SignInSettings)).one()
    assert (
        settings.totp_policy,
        settings.session_days,
        settings.confirm_hours,
        settings.confirm_idle_minutes,
    ) == ("required", 7, 24, 60)


@pytest.mark.parametrize(
    ("field", "value", "constraint"),
    [
        ("totp_policy", "sometimes", "ck_sign_in_settings_totp_policy"),
        ("session_days", 0, "ck_sign_in_settings_session_days"),
        ("session_days", 401, "ck_sign_in_settings_session_days"),
        ("confirm_hours", 0, "ck_sign_in_settings_confirm_hours"),
        ("confirm_hours", 7 * 24 + 1, "ck_sign_in_settings_confirm_hours"),
        ("confirm_idle_minutes", 0, "ck_sign_in_settings_confirm_idle_minutes"),
        (
            "confirm_idle_minutes",
            7 * 24 * 60 + 1,
            "ck_sign_in_settings_confirm_idle_minutes",
        ),
    ],
)
def test_the_settings_refuse_what_cannot_work(
    session: Session, field: str, value: object, constraint: str
) -> None:
    with violates(session, constraint):
        setattr(session.get_one(SignInSettings, 1), field, value)


def test_the_settings_are_one_row(session: Session) -> None:
    with violates(session, "ck_sign_in_settings_one_row"):
        session.add(SignInSettings(id=2))


def test_usernames_are_unique_ignoring_case_even_once_retired(
    session: Session, admin: Admin
) -> None:
    admin.retired_at = datetime.now(UTC)
    session.flush()
    with violates(session, "uq_admin_username"):
        session.add(Admin(username="ADA"))


@pytest.mark.parametrize(
    "username", ["", "ada lovelace", "a" * (USERNAME_LENGTH[1] + 1), "ada@home"]
)
def test_usernames_are_plain_handles(session: Session, username: str) -> None:
    with violates(session, "ck_admin_username"):
        session.add(Admin(username=username))


def test_emails_are_optional_unique_and_look_like_addresses(
    session: Session, admin: Admin
) -> None:
    admin.email = "ada@example.org"
    session.flush()
    add(session, Admin(username="carol"))
    with violates(session, "uq_admin_email"):
        session.add(Admin(username="dan", email="ADA@example.org"))
    with violates(session, "ck_admin_email"):
        session.add(Admin(username="erin", email="not an address"))


def test_an_authenticator_keeps_its_key_only_until_removed(
    session: Session, admin: Admin
) -> None:
    current = add(
        session,
        Authenticator(admin_id=admin.id, name="Pixel", sealed_key=b"K", key_version=1),
    )
    with violates(session, "ck_authenticator_key_until_retired"):
        current.retired_at = datetime.now(UTC)
    with violates(session, "uq_authenticator_name"):
        session.add(
            Authenticator(
                admin_id=admin.id, name="pixel", sealed_key=b"L", key_version=1
            )
        )
    # Another administrator may use the same name.
    other = add(session, Admin(username="ben"))
    add(
        session,
        Authenticator(admin_id=other.id, name="Pixel", sealed_key=b"M", key_version=1),
    )


def test_a_password_links_kind_says_who_made_it(
    session: Session, admin: Admin, other: Admin
) -> None:
    def link(**fields: object) -> PasswordLink:
        values = {
            "admin_id": admin.id,
            "made_by_id": other.id,
            "token_hash": b"h",
            "kind": "reset",
            "expires_at": LATER,
        } | fields
        return PasswordLink(**values)

    with violates(session, "ck_password_link_kind"):
        session.add(link(kind="other"))
    with violates(session, "ck_password_link_made_by"):
        session.add(link(kind="emailed"))
    with violates(session, "ck_password_link_recovery"):
        session.add(link(made_by_id=None, kind="recovery"))
    with violates(session, "ck_password_link_recovery"):
        session.add(link(kind="invite", recovery_token_hash=b"r"))
    with violates(session, "ck_password_link_not_made_for_oneself"):
        session.add(link(made_by_id=admin.id))
    # Opened with a handle, or neither; its handle ends after it opened.
    ends = LATER + timedelta(minutes=5)
    with violates(session, "ck_password_link_opened"):
        session.add(link(token_hash=b"1", opened_at=LATER, handle_ends_at=ends))
    with violates(session, "ck_password_link_opened"):
        session.add(link(token_hash=b"2", handle_hash=b"handle"))
    with violates(session, "ck_password_link_handle_ends"):
        session.add(link(token_hash=b"4", opened_at=LATER, handle_hash=b"h4"))
    with violates(session, "ck_password_link_handle_ends"):
        session.add(link(token_hash=b"5", handle_ends_at=ends))
    with violates(session, "ck_password_link_handle_ends"):
        session.add(
            link(
                token_hash=b"6",
                opened_at=LATER,
                handle_ends_at=LATER,
                handle_hash=b"h6",
            )
        )
    opened = {"opened_at": LATER, "handle_ends_at": ends, "handle_hash": b"handle"}
    add(session, link(kind="restore", token_hash=b"3", **opened))
    add(session, link(made_by_id=None, kind="emailed"))
    # The operator's (accounts.let_in).
    add(session, link(made_by_id=None, token_hash=b"o"))


def test_only_a_finished_password_links_hashes_are_cleared(
    session: Session, admin: Admin, other: Admin
) -> None:
    """Cleared together, and only once it was used, voided or ran out; a
    recovery link keeps its recovery token's hash."""
    now = datetime.now(UTC)

    def cleared(**fields: object) -> PasswordLink:
        values = {
            "admin_id": admin.id,
            "made_by_id": other.id,
            "kind": "reset",
            "expires_at": LATER,
            "cleared_at": now,
        } | fields
        return PasswordLink(**values)

    with violates(session, "ck_password_link_cleared"):
        session.add(cleared(token_hash=b"1", used_at=now))
    with violates(session, "ck_password_link_cleared"):
        session.add(cleared(cleared_at=None, token_hash=None))
    with violates(session, "ck_password_link_cleared_once_finished"):
        session.add(cleared())
    with violates(session, "ck_password_link_opened"):
        session.add(
            cleared(used_at=now, opened_at=now, handle_ends_at=LATER, handle_hash=b"h")
        )
    add(session, cleared(used_at=now, opened_at=now, handle_ends_at=LATER))
    add(session, cleared(voided_at=now))
    add(session, cleared(expires_at=now))
    add(
        session,
        cleared(
            made_by_id=None, kind="recovery", used_at=now, recovery_token_hash=b"r"
        ),
    )


def test_a_finished_password_link_is_cleared(
    session: Session, admin: Admin, other: Admin
) -> None:
    """Used or voided, its hashes go in the same write (Ali, 2026-11-29,
    New York time)."""
    now = datetime.now(UTC)
    for finished in ({"used_at": now}, {"voided_at": now}):
        with violates(session, "ck_password_link_finished_is_cleared"):
            session.add(
                PasswordLink(
                    admin_id=admin.id,
                    made_by_id=other.id,
                    kind="reset",
                    token_hash=b"kept",
                    expires_at=LATER,
                    **finished,
                )
            )


def test_a_recovery_code_keeps_its_hash_only_until_used_or_voided(
    session: Session, admin: Admin
) -> None:
    now = datetime.now(UTC)
    for finished in ({"used_at": now}, {"voided_at": now}):
        with violates(session, "ck_recovery_code_cleared_once_finished"):
            session.add(RecoveryCode(admin_id=admin.id, code_hash=b"kept", **finished))
        add(session, RecoveryCode(admin_id=admin.id, **finished))
    with violates(session, "ck_recovery_code_cleared_once_finished"):
        session.add(RecoveryCode(admin_id=admin.id))
    # Many cleared codes, as many NULLs are not equal.
    add(session, RecoveryCode(admin_id=admin.id, used_at=now))


def test_a_session_keeps_its_hash_only_until_it_ends(
    session: Session, admin: Admin
) -> None:
    now = datetime.now(UTC)

    def row(**fields: object) -> AdminSession:
        return AdminSession(admin_id=admin.id, expires_at=LATER, **fields)

    with violates(session, "ck_admin_session_cleared_once_ended"):
        session.add(row(token_hash=b"kept", ended_at=now))
    with violates(session, "ck_admin_session_cleared_once_ended"):
        session.add(row())
    add(session, row(ended_at=now))
    add(session, row(ended_at=now))


def test_history_holds_no_secret(session: Session, admin: Admin, other: Admin) -> None:
    password = add(session, AdminPassword(id=admin.id, password_hash="$argon2id$x"))
    password.password_hash = "$argon2id$y"
    authenticator = add(
        session,
        Authenticator(
            admin_id=admin.id, name="Pixel", sealed_key=b"KEY", key_version=1
        ),
    )
    code = add(session, RecoveryCode(admin_id=admin.id, code_hash=b"code"))
    code.used_at, code.code_hash = datetime.now(UTC), None
    add(
        session,
        PasswordLink(
            admin_id=admin.id,
            made_by_id=other.id,
            token_hash=b"token",
            kind="reset",
            expires_at=LATER,
        ),
    )
    accounts.retire(authenticator, datetime.now(UTC))
    session.flush()
    link = session.scalars(select(PasswordLink)).one()
    accounts.clear_password_link(session, link, datetime.now(UTC), "voided")
    session.flush()
    # Which those are is test_history.py's to pin; each of these tables'
    # has rows here. A session has no history at all.
    for table, columns in flagged_columns("secret").items():
        if table not in ADMIN_HISTORY_TABLES:
            continue
        rows = history(session, table)
        assert rows, table
        for row in rows:
            for image in (row.old_row, row.new_row):
                assert image is None or not set(columns) & set(image), table
    # A password change is still recorded, without the hash.
    changes = history(session, "admin_password")
    assert [row.action for row in changes] == ["insert", "update"]
    assert changes[-1].new_row is not None
    assert changes[-1].new_row["id"] == admin.id
    # So is a link's hashes being cleared.
    cleared = history(session, "password_link")[-1]
    assert cleared.action == "update"
    assert cleared.new_row is not None
    assert cleared.new_row["cleared_at"] is not None


@pytest.mark.usefixtures("admin")
def test_history_records_the_rest_of_each_row(session: Session) -> None:
    session.get_one(SignInSettings, 1).totp_policy = "optional"
    session.flush()
    (added,) = history(session, "admin")
    assert added.new_row is not None
    assert added.new_row["username"] == "ada"
    changed = history(session, "sign_in_settings")[-1]
    assert changed.new_row is not None
    assert changed.new_row["totp_policy"] == "optional"


def test_a_code_accepted_is_not_history(session: Session, admin: Admin) -> None:
    authenticator = add(
        session,
        Authenticator(
            admin_id=admin.id, name="Pixel", sealed_key=b"KEY", key_version=1
        ),
    )
    authenticator.last_step = 12345
    session.flush()
    assert [row.action for row in history(session, "authenticator")] == ["insert"]
