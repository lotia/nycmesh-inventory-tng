"""Authenticators' keys sealed at rest (admins/sealed_totp_keys.py,
docs/decisions/0017): a copy of the database alone cannot make codes."""

import base64
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from structlog.testing import capture_logs

from inventory_tng.admins import accounts, sealed_totp_keys
from inventory_tng.admins.sealed_totp_keys import (
    TotpKeys,
    TotpKeysError,
    UnreadableKeyError,
    keys_dir,
)
from inventory_tng.app import check_totp_keys
from inventory_tng.core.db.sessions import Database, make_database
from inventory_tng.core.settings import SettingsError
from inventory_tng.models.admins import Authenticator

from helpers.mail import NO_MAIL
from helpers.rows import setting_up
from helpers.sign_in import TOTP_KEYS, code, new_admin, raw_key

KEY: Final = "JBSWY3DPEHPK3PXP"
URL: Final = "postgresql://u:p@db/x"


def keys_in(directory: Path, **files: str) -> Path:
    for name, content in files.items():
        (directory / name).write_text(content)
    return directory


def test_a_sealed_key_opens_only_for_its_administrator() -> None:
    version, one = TOTP_KEYS.seal(KEY, 1)
    _, again = TOTP_KEYS.seal(KEY, 1)
    assert KEY.encode() not in one
    assert one != again  # A fresh nonce each time.
    assert TOTP_KEYS.open(version, one, 1) == KEY
    with pytest.raises(UnreadableKeyError):
        TOTP_KEYS.open(version, one, 2)


def test_a_key_version_that_is_gone_is_unreadable() -> None:
    version, one = TOTP_KEYS.seal(KEY, 1)
    newer = TotpKeys({version + 1: raw_key()})
    with pytest.raises(UnreadableKeyError, match="not in TOTP_KEYS_DIR"):
        newer.open(version, one, 1)


def test_a_damaged_sealed_key_is_unreadable() -> None:
    """Not a ValueError from AES-GCM, which would stop the app starting."""
    version, one = TOTP_KEYS.seal(KEY, 1)
    for damaged in (b"", one[:3], one[:-1]):
        with pytest.raises(UnreadableKeyError):
            TOTP_KEYS.open(version, damaged, 1)


def test_the_newest_version_seals_and_every_version_opens(tmp_path: Path) -> None:
    first = TotpKeys.load(keys_in(tmp_path, **{"1": sealed_totp_keys.new_key()}))
    version, one = first.seal(KEY, 1)
    # A mounted Secret's hidden entries, and anything not a version, are
    # passed over: a second name for a version too, so which key it is never
    # depends on the order the directory lists them in.
    not_versions = {"..data": "", "notes": "x", "02": "x", "\u00b2": "x", "0": "x"}
    newer = 2
    both = TotpKeys.load(
        keys_in(tmp_path, **{str(newer): sealed_totp_keys.new_key()}, **not_versions)
    )
    assert both.newest == newer
    assert both.seal(KEY, 1)[0] == newer
    assert both.open(version, one, 1) == KEY


@pytest.mark.parametrize(
    "content", ["", "not base64!", base64.b64encode(b"short").decode()]
)
def test_a_file_that_is_not_a_key_is_refused_without_showing_it(
    tmp_path: Path, content: str
) -> None:
    with pytest.raises(TotpKeysError, match="version 1 is not a key") as refused:
        TotpKeys.load(keys_in(tmp_path, **{"1": content}))
    if content:
        assert content not in str(refused.value)


def test_a_version_the_database_cannot_hold_is_refused(tmp_path: Path) -> None:
    """authenticator.key_version is a smallint."""
    newest = str(sealed_totp_keys.VERSION_MAX + 1)
    with pytest.raises(TotpKeysError, match=f"version {newest} is past"):
        TotpKeys.load(keys_in(tmp_path, **{newest: sealed_totp_keys.new_key()}))


def test_a_missing_or_empty_directory_is_refused(tmp_path: Path) -> None:
    with pytest.raises(TotpKeysError, match="cannot be read"):
        TotpKeys.load(tmp_path / "missing")
    with pytest.raises(TotpKeysError, match="holds no key"):
        TotpKeys.load(tmp_path)


def test_the_directory_is_needed_outside_development(tmp_path: Path) -> None:
    given = {"TOTP_KEYS_DIR": str(tmp_path)}
    assert keys_dir(given) == tmp_path
    development = {"APP_ENV": "development"}
    assert keys_dir(development) == sealed_totp_keys.DEVELOPMENT_DIR
    with pytest.raises(TotpKeysError, match="needed outside APP_ENV=development"):
        keys_dir({})
    # A bad APP_ENV is named, not taken for production.
    with pytest.raises(SettingsError, match="APP_ENV must be one of"):
        keys_dir({"APP_ENV": "staging"})
    (tmp_path / "1").write_text(sealed_totp_keys.new_key())
    assert TotpKeys.from_environ(given).newest == 1


def test_the_database_holds_no_key_it_can_make_codes_with(session: Session) -> None:
    _, key = new_admin(session)
    assert key is not None
    row = session.execute(text("SELECT * FROM authenticator")).mappings().one()
    assert "totp_key" not in row
    assert key.encode() not in row["sealed_key"]


def test_an_unreadable_authenticator_still_lets_a_recovery_code_in(
    session: Session,
) -> None:
    """Its key version gone from TOTP_KEYS_DIR: it takes no code, and says so,
    but its administrator still gets in with a recovery code."""
    admin, key = new_admin(session)
    (recovery,) = accounts.make_recovery_codes(session, admin.id, datetime.now(UTC))[:1]
    lost = TotpKeys({9: raw_key()})
    authenticators = accounts.locked_authenticators(session, admin.id)
    now = datetime.now(UTC)
    with capture_logs() as logs:
        assert (
            accounts.check_second_factor(
                session, lost, admin.id, authenticators, code(key), now
            )
            is None
        )
    assert {
        "event": "authenticator unreadable",
        "admin_id": admin.id,
        "authenticator_id": authenticators[0].id,
        "key_version": 1,
        "log_level": "error",
    } in logs
    assert (
        accounts.check_second_factor(
            session, lost, admin.id, authenticators, recovery, now
        )
        == "recovery"
    )
    assert sealed_totp_keys.unreadable_authenticators(session, lost) == 1
    assert sealed_totp_keys.unreadable_authenticators(session, TOTP_KEYS) == 0


def test_resealing_moves_every_readable_key_to_the_newest_version(
    session: Session,
) -> None:
    ada, ada_key = new_admin(session)
    ben, _ = new_admin(session, "ben")
    newest = 2
    newer = TotpKeys(dict(TOTP_KEYS.keys) | {newest: raw_key()})
    # Sealed with a version this ring lacks: left as it is, and counted.
    lost = session.scalars(
        select(Authenticator).where(Authenticator.admin_id == ben.id)
    ).one()
    missing = 7
    lost.key_version = missing
    session.flush()
    assert sealed_totp_keys.reseal_authenticators(session, newer) == (1, 1)
    resealed = session.scalars(
        select(Authenticator).where(Authenticator.admin_id == ada.id)
    ).one()
    assert resealed.key_version == newest
    only_newest = TotpKeys({newest: newer.keys[newest]})
    assert ada_key is not None
    assert resealed.sealed_key is not None
    assert only_newest.open(newest, resealed.sealed_key, ada.id) == ada_key
    assert lost.key_version == missing
    # Again, nothing is left to move.
    assert sealed_totp_keys.reseal_authenticators(session, newer) == (0, 1)


def test_startup_says_how_many_authenticators_are_unreadable(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    with capture_logs() as logs:
        check_totp_keys(database, TOTP_KEYS)
    assert logs == []
    monkeypatch.setattr("inventory_tng.app.unreadable_authenticators", lambda *_: 2)
    with capture_logs() as logs:
        check_totp_keys(database, TOTP_KEYS)
    assert logs == [
        {
            "event": "authenticators unreadable with TOTP_KEYS_DIR",
            "count": 2,
            "log_level": "error",
        }
    ]


def test_startup_and_the_command_find_a_key_replaced_under_its_version(
    own_database: str,
) -> None:
    """Version 1's file now holds another key, as after it was overwritten:
    the version is there, but what it sealed does not open. Bob's, sealed
    with the new one, still opens. Its own database, as startup reads what
    is committed."""
    database = make_database(own_database)
    replaced = TotpKeys({1: raw_key()})
    try:
        with setting_up(database.session()) as session:
            admin_id = new_admin(session)[0].id
            bob, bob_key = new_admin(session, "bob")
            assert bob_key is not None
            of = {a.admin_id: a for a in session.scalars(select(Authenticator))}
            of[bob.id].key_version, of[bob.id].sealed_key = replaced.seal(
                bob_key, bob.id
            )
            authenticator_id = of[admin_id].id
            session.commit()
        with capture_logs() as logs:
            check_totp_keys(database, replaced)
        assert logs == [
            {
                "event": "authenticator unreadable",
                "admin_id": admin_id,
                "authenticator_id": authenticator_id,
                "key_version": 1,
                "log_level": "error",
            },
            {
                "event": "authenticators unreadable with TOTP_KEYS_DIR",
                "count": 1,
                "log_level": "error",
            },
        ]
        with setting_up(database.session()) as session:
            retired, _ = accounts.retire_authenticators(
                session, replaced, datetime.now(UTC), every=False, notify=NO_MAIL
            )
            assert retired == 1
            assert not accounts.uses_totp(session, admin_id)
    finally:
        database.dispose()
