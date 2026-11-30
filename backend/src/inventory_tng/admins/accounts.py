"""Administrators' accounts: passwords, TOTP, recovery codes, sessions and
the first administrator (docs/decisions/0012). The pages are in
admins/sign_in_routes.py.

Only established calls here (AGENTS.md rule 3): argon2-cffi hashes and
checks passwords, authenticator_totp makes TOTP keys and checks codes with
pyotp, sealed_totp_keys seals them with cryptography's AES-GCM, `secrets`
makes tokens, and devices.digest (hashlib's SHA-256) hashes tokens and
recovery codes for the database. Comparing the setup token is
secrets.compare_digest.
"""

import re
import secrets
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Final, Literal, NoReturn, Unpack

import structlog
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from limits import RateLimitItem, RateLimitItemPerHour, RateLimitItemPerMinute
from opentelemetry import metrics
from sqlalchemy import ColumnElement, and_, exists, func, or_, select, text, update
from sqlalchemy.orm import Session, aliased

from inventory_tng.admins import activity, mail_messages
from inventory_tng.admins.authenticator_totp import (
    TOTP_INTERVAL,
    accepted_step,
    grouped,
    totp_code,
)
from inventory_tng.admins.sealed_totp_keys import TotpKeys, open_key
from inventory_tng.core.db.errors import unique
from inventory_tng.core.db.locking import get_locked, locked
from inventory_tng.core.db.once_committed import once_committed
from inventory_tng.core.db.sessions import acting_as, exists_where, set_actor
from inventory_tng.core.mail import Notifier
from inventory_tng.core.metrics.at_once import at_once
from inventory_tng.core.metrics.writes import WriteMetric
from inventory_tng.core.phrases import Words, gettext, lazy_gettext, number
from inventory_tng.core.rate_limits import limiter
from inventory_tng.core.refusals import Fields, refusals
from inventory_tng.core.settings import RateLimits
from inventory_tng.core.typed_digits import ascii_digits
from inventory_tng.devices import devices
from inventory_tng.devices.devices import digest
from inventory_tng.models.admins import (
    AUTHENTICATOR_NAME_LENGTH,
    CURRENT_TOTP,
    EMAIL_MAX,
    MAILABLE,
    PASSWORD_MAX,
    USERNAME_LENGTH,
    USERNAME_PATTERN,
    Admin,
    AdminPassword,
    AdminSession,
    Authenticator,
    MadeByAdminKind,
    PasswordLink,
    PasswordLinkKind,
    RecoveryCode,
)
from inventory_tng.models.labels import mint_code
from inventory_tng.models.site_settings import SignInSettings
from inventory_tng.web.form_problems import Problem
from inventory_tng.web.forms import name_up_to

log = structlog.get_logger(__name__)
meter = metrics.get_meter(__name__)

# A username as models/admins.py allows one.
USERNAME: Final = re.compile(USERNAME_PATTERN)
# An address with something either side of one @: whether it works is for
# the mail to find out.
EMAIL: Final = re.compile(r"[^@\s]+@[^@\s]+")
# How many recovery codes an administrator is given at once
# (docs/decisions/0012).
RECOVERY_CODES: Final = 10
# From LABEL_ALPHABET's 30 hard-to-misread characters: about 98 bits, so,
# like a session cookie, a stolen database's SHA-256 of one cannot be
# guessed back (docs/decisions/0012).
RECOVERY_CODE_LENGTH: Final = 20
# A recovery code is shown in groups of this many characters, joined by
# hyphens, to read and type more easily.
RECOVERY_CODE_GROUP: Final = 5
# The most a recovery code typed may be: one shown with its separators, and
# a few stray spaces. Anything longer is no code, so is not looked up.
RECOVERY_CODE_TYPED_MAX: Final = (
    RECOVERY_CODE_LENGTH + RECOVERY_CODE_LENGTH // RECOVERY_CODE_GROUP + 4
)
# How often a session's last use is written: often enough for the account
# page's list, not on every request.
SEEN_EVERY: Final = timedelta(minutes=5)
# The most of a browser's User-Agent kept for the account page's list of
# sessions: enough to tell browsers apart, and no more from a header a
# client writes.
USER_AGENT_MAX: Final = 300
# The window RATE_LIMIT_PER_ACCOUNT counts one administrator's codes over,
# in minutes: it bounds how fast a known password's TOTP code can be guessed
# (docs/decisions/0012).
ACCOUNT_WINDOW_MINUTES: Final = 15
# Random bytes in a session cookie's, or a password link's token or handle
# (256 bits): only its SHA-256 is kept, and that cannot be guessed back (docs/decisions/0012).
TOKEN_BYTES: Final = 32


def _per_address(limits: RateLimits) -> RateLimitItem:
    """Every attempt per address, in a minute."""
    return RateLimitItemPerMinute(limits.per_address)


def _per_account(limits: RateLimits) -> RateLimitItem:
    """Codes per administrator once their password was right, in
    ACCOUNT_WINDOW_MINUTES minutes."""
    return RateLimitItemPerMinute(limits.per_account, ACCOUNT_WINDOW_MINUTES)


Reason = Literal["unknown_user", "bad_password", "bad_code", "rate_limited"]
Factor = Literal["totp", "recovery", "password"]


@refusals(
    log,
    meter.create_counter(
        "inventory.admin.sign_ins",
        unit="{attempt}",
        description="Administrators' sign-in attempts, by outcome",
    ),
)
def sign_in_refused(
    event: str, *, outcome: Literal["refused"], reason: Reason, **fields: Unpack[Fields]
) -> None: ...


signed_in = sign_in_refused.written()


@refusals(
    log,
    meter.create_counter(
        "inventory.admin.confirmations",
        unit="{attempt}",
        description="Codes typed to confirm a sensitive action, by outcome",
    ),
)
def confirmation_refused(
    event: str,
    *,
    # Confirmation's outcomes but "confirmed".
    outcome: Literal["refused", "rate_limited"],
    **fields: Unpack[Fields],
) -> None: ...


confirmed = confirmation_refused.written()


_hasher = PasswordHasher()
# Checked against when there is no account, so an unknown username takes as
# long as a wrong password. Made at import, so no request pays for it.
_DUMMY_HASH: Final = _hasher.hash(secrets.token_urlsafe())


# Passwords


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def _matches(password_hash: str | None, password: str) -> bool:
    """Whether the password matches; as slow without a hash as with one."""
    try:
        _hasher.verify(
            _DUMMY_HASH if password_hash is None else password_hash, password
        )
    except VerificationError, InvalidHashError:
        return False
    return password_hash is not None


def _rehash(row: AdminPassword, password: str) -> None:
    """argon2-cffi's parameters have moved on since this hash was made."""
    if _hasher.check_needs_rehash(row.password_hash):
        row.password_hash = _hasher.hash(password)


def check_password(session: Session, admin_id: int | None, password: str) -> bool:
    """argon2's work with nothing locked, so guessing holds up nobody; then,
    in the order a reset and _set_password take them, their row
    (lock_admin) and their password's, which must still be there and still
    match: a reset done meanwhile took it, a link or a rehash may have
    changed it. One that comes after waits for this request
    (inventory-tng-8i4.50.4), and a rehash changes it only once locked."""
    stored = session.get(AdminPassword, admin_id) if admin_id is not None else None
    verified = stored.password_hash if stored else None
    if not _matches(verified, password):
        return False
    assert admin_id is not None  # _matches is False without a password.
    lock_admin(session, admin_id)
    current = get_locked(session, AdminPassword, admin_id)
    if current is None:
        return False
    if current.password_hash != verified and not _matches(
        current.password_hash, password
    ):
        return False
    _rehash(current, password)
    return True


NOT_AN_EMAIL: Final = lazy_gettext("That doesn't look like an email address.")
PASSWORDS_DIFFER: Final = lazy_gettext("The two passwords are different.")


def username_problem(username: str) -> Problem | None:
    if not USERNAME.fullmatch(username):
        words = gettext(
            "Use 1 to %(max)s letters, digits, dots, dashes or underscores.",
            max=number(USERNAME_LENGTH[1]),
        )
        return Problem(words, "not_valid" if username else "required")
    return None


def email_problem(email: str) -> Problem | None:
    if email and (not EMAIL.fullmatch(email) or len(email) > EMAIL_MAX):
        return Problem(NOT_AN_EMAIL, "not_valid")
    return None


def _length_problem(password: str, shortest: int) -> Problem | None:
    if len(password) < shortest:
        words = gettext(
            "Use at least %(min)s characters. A few words make a good one.",
            min=number(shortest),
        )
        return Problem(words, "too_short" if password else "required")
    if len(password) > PASSWORD_MAX:
        words = gettext("Use at most %(max)s characters.", max=number(PASSWORD_MAX))
        return Problem(words, "too_long")
    return None


def password_problems(password: str, again: str, shortest: int) -> dict[str, Words]:
    """What is wrong with a new password, by the box it refuses: Password
    alone for its length, from `shortest`, the sign-in settings'
    password_min_characters as they are now, to PASSWORD_MAX; or both when
    they differ, by the one problem, said beside Password, neither singled
    out (Ali, 2026-11-27, inventory-tng-gjuq). Only a password being saved
    is measured: one already set keeps working whatever the shortest
    becomes."""
    if problem := _length_problem(password, shortest):
        return {"password": problem}
    if password != again:
        return dict.fromkeys(
            ("password", "password_again"), Problem(PASSWORDS_DIFFER, "mismatch")
        )
    return {}


def _current(admin_id: int) -> tuple[ColumnElement[bool], ...]:
    return (Authenticator.admin_id == admin_id, CURRENT_TOTP)


def _unused_codes(admin_id: int) -> tuple[ColumnElement[bool], ...]:
    return (
        RecoveryCode.admin_id == admin_id,
        RecoveryCode.used_at.is_(None),
        RecoveryCode.voided_at.is_(None),
    )


def _live(now: datetime) -> tuple[ColumnElement[bool], ...]:
    """A session still going."""
    return (AdminSession.ended_at.is_(None), AdminSession.expires_at > now)


def _usable_links() -> tuple[ColumnElement[bool], ...]:
    """Not used, voided or cleared; a link cleared as run out has neither
    used_at nor voided_at."""
    return (
        PasswordLink.used_at.is_(None),
        PasswordLink.voided_at.is_(None),
        PasswordLink.cleared_at.is_(None),
    )


def admin_named(
    session: Session, username: str, *where: ColumnElement[bool]
) -> Admin | None:
    """An administrator by username, which ignores case, as its unique
    index does."""
    return session.scalar(
        select(Admin).where(
            func.lower(Admin.username) == username.strip().lower(), *where
        )
    )


def current_admin(
    session: Session, username: str, *where: ColumnElement[bool]
) -> Admin | None:
    """A current administrator by username (admin_named)."""
    return admin_named(session, username, Admin.retired_at.is_(None), *where)


def step_time(step: int) -> datetime:
    """When a TOTP time step began: pyotp's steps are 30 seconds."""
    return datetime.fromtimestamp(step * TOTP_INTERVAL, UTC)


def retire(authenticator: Authenticator, now: datetime) -> None:
    """Removed, its key wiped: every path that removes one comes here."""
    authenticator.sealed_key = authenticator.key_version = None
    authenticator.retired_at = now


def authenticator_name_problem(name: str) -> Problem | None:
    low, high = AUTHENTICATOR_NAME_LENGTH
    if not low <= len(name) <= high:
        words = name_up_to(high)
        return Problem(words, "too_long" if name else "required")
    return None


def uses_totp(session: Session, admin_id: int) -> bool:
    return exists_where(session, *_current(admin_id))


def admins_using_totp(session: Session) -> set[int]:
    return set(session.scalars(select(Authenticator.admin_id).where(CURRENT_TOTP)))


def authenticator_named(session: Session, admin_id: int, name: str) -> bool:
    return exists_where(
        session, *_current(admin_id), func.lower(Authenticator.name) == name.lower()
    )


def locked_authenticators(session: Session, admin_id: int) -> list[Authenticator]:
    """The administrator's current authenticators, locked, so two requests
    cannot both accept one code. None: they do not use TOTP. Their own row
    first (lock_admin), as every path locks it before anything of theirs."""
    lock_admin(session, admin_id)
    return list(
        session.scalars(
            locked(
                select(Authenticator)
                .where(*_current(admin_id))
                .order_by(Authenticator.id)
            )
        )
    )


def add_authenticator(
    session: Session, keys: TotpKeys, admin_id: int, name: str, key: str, step: int
) -> Authenticator:
    version, sealed = keys.seal(key, admin_id)
    authenticator = Authenticator(
        admin_id=admin_id,
        name=name,
        sealed_key=sealed,
        key_version=version,
        last_step=step,
    )
    session.add(authenticator)
    session.flush()
    once_committed(
        session,
        log.info,
        "authenticator added",
        admin_id=admin_id,
        authenticator_id=authenticator.id,
    )
    # Set up again, as the operator asked (retire_authenticators): nothing
    # is written if not. The caller holds their row's lock.
    session.get_one(Admin, admin_id).must_set_up_totp = False
    return authenticator


# Recovery codes


def _recovery_digest(typed: str) -> bytes:
    """ "abcde-fghjk-...", "ABCDEFGHJK..." and its digits in another script
    are one code."""
    return digest(re.sub(r"[^A-Z0-9]", "", ascii_digits(typed).upper()))


# Counts reminders too, which write nothing, so are added at once.
_recovery_codes = at_once(
    "shared",
    meter.create_counter(
        "inventory.admin.recovery_codes",
        unit="{event}",
        description="Recovery codes made, and reminders that few are left, by event",
    ),
)
recovery_codes_made = WriteMetric(log, _recovery_codes)


def reminded() -> None:
    """Told, after signing in with one, that few recovery codes are left."""
    _recovery_codes.add(1, {"event": "reminded"})


def make_recovery_codes(session: Session, admin_id: int, now: datetime) -> list[str]:
    """New codes, which void any still unused: the only time they are
    known."""
    _void_recovery_codes(session, admin_id, now)
    codes = [mint_code(RECOVERY_CODE_LENGTH) for _ in range(RECOVERY_CODES)]
    session.add_all(
        RecoveryCode(admin_id=admin_id, code_hash=_recovery_digest(code))
        for code in codes
    )
    session.flush()
    recovery_codes_made.on_commit(
        session,
        "recovery codes made",
        attributes={"event": "made"},
        admin_id=admin_id,
    )
    return [grouped(code, RECOVERY_CODE_GROUP, "-") for code in codes]


def check_second_factor(
    session: Session,
    keys: TotpKeys,
    admin_id: int,
    authenticators: list[Authenticator],
    typed: str,
    now: datetime,
    *,
    recovery: bool = True,
) -> Factor | None:
    """A code from one of the administrator's authenticators (from
    locked_authenticators), or one of their recovery codes unless not
    `recovery`, used up as it is accepted."""
    for authenticator in authenticators:
        key = open_key(keys, authenticator)
        if key is None:
            continue
        step = accepted_step(key, typed, authenticator.last_step, now)
        if step is not None:
            authenticator.last_step = step
            return "totp"
    if (
        not recovery
        or totp_code(typed) is not None
        or len(typed) > RECOVERY_CODE_TYPED_MAX
    ):
        return None
    used = session.scalar(
        locked(
            select(RecoveryCode).where(
                *_unused_codes(admin_id),
                RecoveryCode.code_hash == _recovery_digest(typed),
            )
        )
    )
    if used is None:
        return None
    _clear_recovery_codes(session, admin_id, [used], now, "used")
    once_committed(
        session,
        log.warning,
        "recovery code used",
        admin_id=admin_id,
        recovery_code_id=used.id,
    )
    return "recovery"


# Sessions


def sign_in_settings(session: Session) -> SignInSettings:
    return session.get_one(SignInSettings, 1)


class SignInRefused(Exception):  # noqa: N818 - an outcome the person is told about
    def __init__(self, reason: Reason) -> None:
        super().__init__(reason)
        self.reason: Reason = reason


def sign_in(
    session: Session,
    username: str,
    password: str,
    code: str,
    *,
    address: str,
    user_agent: str | None,
    now: datetime,
    keys: TotpKeys,
    limits: RateLimits,
) -> tuple[AdminSession, str, Factor]:
    """Check all three at once and start a session, or SignInRefused. Returns
    the session, its token and the second factor used. The caller commits,
    and only on success.

    Every attempt counts against its address before anything is checked, so
    a burst sent at once cannot all slip under the limit. Codes count
    against the account too, but only once its password was right: someone
    without the password cannot lock its administrator out."""
    counts = limiter(session)
    if not counts.hit(_per_address(limits), "sign_in", address):
        _refuse_sign_in("rate_limited", None)
    admin = current_admin(session, username)
    if not check_password(session, admin.id if admin else None, password):
        _refuse_sign_in("unknown_user" if admin is None else "bad_password", admin)
    # check_password is False without one. Their row is locked now, with
    # the password still theirs, so no retire came meanwhile: retiring
    # removes it under the same lock.
    assert admin is not None
    set_actor(session, f"admin:{admin.id}")
    factor: Factor | None = "password"
    authenticators = locked_authenticators(session, admin.id)
    # Asked to set up TOTP again (retire_authenticators), a recovery code is
    # the second factor; with none left, nothing lets them in but the
    # operator, not the password alone.
    if authenticators or admin.must_set_up_totp:
        if not counts.hit(_per_account(limits), "code", str(admin.id)):
            _refuse_sign_in("rate_limited", admin)
        factor = check_second_factor(session, keys, admin.id, authenticators, code, now)
    if factor is None:
        _refuse_sign_in("bad_code", admin)
    row, token = start_session(session, admin.id, user_agent, now)
    signed_in.on_commit(
        session,
        "signed in",
        attributes={"outcome": "signed_in", "factor": factor},
        admin_id=admin.id,
        sign_in_id=row.id,
        factor=factor,
    )
    return row, token, factor


def _refuse_sign_in(reason: Reason, admin: Admin | None) -> NoReturn:
    sign_in_refused(
        "sign-in refused",
        level="warning",
        outcome="refused",
        reason=reason,
        admin_id=admin.id if admin else None,
    )
    raise SignInRefused(reason)


def _new_token() -> tuple[str, bytes]:
    """A cookie's or a link's token or handle, and the hash that is all that
    is kept."""
    token = secrets.token_urlsafe(TOKEN_BYTES)
    return token, digest(token)


def _set_password(
    session: Session, admin_id: int, password: str, now: datetime
) -> None:
    """Their row, then their password's, locked in the order every path
    takes them (lock_admin, _remove_sign_in)."""
    lock_admin(session, admin_id)
    stored = get_locked(session, AdminPassword, admin_id)
    if stored is None:
        session.add(AdminPassword(id=admin_id, password_hash=hash_password(password)))
    else:
        stored.password_hash, stored.changed_at = hash_password(password), now


def start_session(
    session: Session, admin_id: int, user_agent: str | None, now: datetime
) -> tuple[AdminSession, str]:
    """A new session, counted as just confirmed: both factors, or the
    password without TOTP, were just typed."""
    token, token_hash = _new_token()
    days = sign_in_settings(session).session_days
    row = AdminSession(
        admin_id=admin_id,
        token_hash=token_hash,
        expires_at=now + timedelta(days=days),
        last_seen_at=now,
        confirmed_at=now,
        user_agent=user_agent[:USER_AGENT_MAX] if user_agent else None,
    )
    session.add(row)
    session.flush()
    clear_run_out_sessions(session, now)
    return row, token


# Why a session's token hash was cleared: it was ended, or it ran out.
SessionClearedBecause = Literal["ended", "expired"]

sessions_cleared = WriteMetric(
    log,
    meter.create_counter(
        "inventory.admin.sessions.cleared",
        unit="{session}",
        description="Administrators' sessions ended or run out, whose token "
        "hashes were cleared, by why",
    ),
)


def _sessions_cleared(
    session: Session,
    event: str,
    because: SessionClearedBecause,
    amount: int = 1,
    **fields: object,
) -> None:
    """Counted by why, and `event` logged, once committed."""
    sessions_cleared.on_commit(
        session, event, amount=amount, attributes={"reason": because}, **fields
    )


def clear_run_out_sessions(session: Session, now: datetime) -> None:
    """Every administrator's sessions past their time, ended as of it, and
    their token hashes cleared: done at each sign-in, so with no job of its
    own. One locked by another request is left out, not waited for (a
    sign-out or a reset ends it, or the next sign-in clears it), so two
    sign-ins at once neither wait nor deadlock. No history is kept of
    sessions, so one UPDATE does it."""
    run_out = session.scalars(
        locked(
            select(AdminSession.id)
            .where(AdminSession.ended_at.is_(None), AdminSession.expires_at <= now)
            .order_by(AdminSession.id),
            skip_locked=True,
        )
    ).all()
    if not run_out:
        return
    session.execute(
        update(AdminSession)
        .where(AdminSession.id.in_(run_out))
        .values(ended_at=AdminSession.expires_at, token_hash=None)
    )
    _sessions_cleared(
        session,
        "run-out sessions cleared",
        "expired",
        len(run_out),
        count=len(run_out),
    )


def find_session(
    session: Session, token: str, now: datetime
) -> tuple[AdminSession, Admin] | None:
    """The current session with this cookie, and its administrator, if
    current, in one query. Reads only: the caller records its use
    (db/sessions.record_last_seen) once SEEN_EVERY has passed."""
    found = session.execute(
        select(AdminSession, Admin)
        .join(Admin, Admin.id == AdminSession.admin_id)
        .where(
            AdminSession.token_hash == digest(token),
            *_live(now),
            Admin.retired_at.is_(None),
        )
    ).one_or_none()
    return None if found is None else (found[0], found[1])


def hold_signed_in(
    session: Session, row: AdminSession, now: Callable[[], datetime]
) -> bool:
    """The gate a sensitive form passes (docs/decisions/0012): the
    administrators lock (lock_admins), so any reset, retire or restore of
    theirs is done or waits until this request ends, then their session
    read again. True if it is still live and they can still sign in."""
    if not lock_admins(session, row.admin_id):
        return False
    session.refresh(row)
    # As _live says in SQL, at the time after the wait: the session may have
    # run out during it.
    return row.ended_at is None and row.expires_at > now()


def end_session(session: Session, row: AdminSession, now: datetime) -> None:
    """Signed out: it ends, and its token hash goes in the same write
    (end_sessions). Only if no reset or sign-in ended it meanwhile (the
    guard that found it did not lock it): then it was already counted, and
    ended when it was."""
    end_sessions(session, row.admin_id, now, only=row.id, event="signed out")


def confirmation_open(
    row: AdminSession, settings: SignInSettings, now: datetime
) -> bool:
    """Whether a sensitive action may go ahead without asking for a code:
    within confirm_hours of the code, and within confirm_idle_minutes of it
    or of the last sensitive action."""
    if row.confirmed_at is None:
        return False
    if now >= row.confirmed_at + timedelta(hours=settings.confirm_hours):
        return False
    # Confirming clears last_sensitive_at, so it is always the later.
    last = row.last_sensitive_at or row.confirmed_at
    return now < last + timedelta(minutes=settings.confirm_idle_minutes)


def account_change_open(
    row: AdminSession, settings: SignInSettings, now: datetime
) -> bool:
    """Whether inviting, resetting, retiring or bringing back another
    administrator may go ahead without asking for a code: the window is
    open, and a code was typed for such a change (not at sign-in, nor for
    another sensitive action) within account_change_minutes, counted from
    the code, not from the last action, so a stolen session gets at most
    that long. 0: never."""
    minutes = timedelta(minutes=settings.account_change_minutes)
    return (
        confirmation_open(row, settings, now)
        and row.account_confirmed_at is not None
        and now < row.account_confirmed_at + minutes
    )


Confirmation = Literal["confirmed", "refused", "rate_limited"]


def confirm(
    session: Session,
    keys: TotpKeys,
    row: AdminSession,
    typed: str,
    now: datetime,
    *,
    recovery: bool,
    account_change: bool,
    limits: RateLimits,
) -> tuple[Confirmation, Factor | None]:
    """A code (or, without TOTP, the password) for sensitive actions; not a
    recovery code unless `recovery`. Every attempt counts against the
    administrator's codes, shared with signing in, so a stolen session
    cannot guess them. Returns the outcome and the factor used."""
    if not limiter(session).hit(_per_account(limits), "code", str(row.admin_id)):
        return _confirmation(session, row, "rate_limited"), None
    set_actor(session, f"admin:{row.admin_id}")
    factor: Factor | None = None
    admin = session.get_one(Admin, row.admin_id)
    if asks_code(session, admin):
        authenticators = locked_authenticators(session, row.admin_id)
        factor = check_second_factor(
            session, keys, row.admin_id, authenticators, typed, now, recovery=recovery
        )
    # Checked again once locked: TOTP may have been set up meanwhile.
    elif check_password(session, row.admin_id, typed) and not asks_code(session, admin):
        factor = "password"
    if factor is None:
        return _confirmation(session, row, "refused"), None
    row.confirmed_at, row.last_sensitive_at = now, None
    if account_change:
        row.account_confirmed_at = now
    return _confirmation(session, row, "confirmed"), factor


def note_sensitive(row: AdminSession, now: datetime) -> None:
    """A sensitive action was done: the idle time counts from now."""
    row.last_sensitive_at = now


def _confirmation(
    session: Session, row: AdminSession, outcome: Confirmation
) -> Confirmation:
    """Measured and logged: confirmed once committed, as it writes; refused
    at once, as nothing it refuses is written."""
    fields = {"admin_id": row.admin_id, "sign_in_id": row.id}
    if outcome == "confirmed":
        confirmed.on_commit(
            session, "confirmed", attributes={"outcome": outcome}, **fields
        )
    else:
        confirmation_refused(
            "confirmation refused", level="warning", outcome=outcome, **fields
        )
    return outcome


# The first administrator


TokenRefusal = Literal["closed", "rate_limited", "bad_token", "used", "no_admin"]


class TokenRefused(Exception):  # noqa: N818 - an outcome the person is told about
    def __init__(self, reason: TokenRefusal) -> None:
        super().__init__(reason)
        self.reason: TokenRefusal = reason


def setup_open(session: Session) -> bool:
    """Until any administrator exists, retired ones included."""
    return not exists_where(session, Admin.id.is_not(None))


def check_setup_token(
    session: Session, expected: str, typed: str, address: str, limits: RateLimits
) -> None:
    _check_operator_token(session, "setup", expected, typed, address, limits)


def _check_operator_token(
    session: Session,
    purpose: Literal["setup", "recovery"],
    expected: str,
    typed: str,
    address: str,
    limits: RateLimits,
) -> None:
    """A token the operator set in the deployment's settings."""
    # Counted before it is compared, so a burst cannot slip under the limit.
    if not limiter(session).hit(_per_address(limits), purpose, address):
        _refuse(purpose, "rate_limited")
    if not secrets.compare_digest(typed.strip().encode(), expected.encode()):
        _refuse(purpose, "bad_token")


@refusals(
    log,
    meter.create_counter(
        "inventory.admin.setups.refused",
        unit="{attempt}",
        description="Uses of the operator's setup token refused, by reason",
    ),
)
def setup_refused(
    event: str, *, reason: TokenRefusal, **fields: Unpack[Fields]
) -> None: ...


def _refuse(purpose: Literal["setup", "recovery"], reason: TokenRefusal) -> NoReturn:
    if purpose == "recovery":
        recovery_refused("recovery refused", level="warning", outcome=reason)
    else:
        setup_refused("setup refused", level="warning", reason=reason)
    raise TokenRefused(reason)


@dataclass(frozen=True)
class FirstAdmin:
    admin: Admin
    row: AdminSession
    token: str
    # Empty without TOTP.
    recovery_codes: list[str]


def create_first_admin(
    session: Session,
    *,
    username: str,
    email: str | None,
    password: str,
    authenticator_name: str,
    totp_key: str,
    step: int | None,
    user_agent: str | None,
    now: datetime,
    keys: TotpKeys,
) -> FirstAdmin:
    """The first administrator, signed in, with their authenticator and
    recovery codes if a code from it was accepted (`step`, the time step it
    was for; None without TOTP). Refused once any administrator exists,
    checked under a lock so two setups cannot both make one. The caller
    commits."""
    session.execute(text("LOCK TABLE admin IN SHARE ROW EXCLUSIVE MODE"))
    if not setup_open(session):
        _refuse("setup", "closed")
    set_actor(session, "system:setup")
    admin = Admin(username=username, email=email or None)
    session.add(admin)
    session.flush()
    _set_password(session, admin.id, password, now)
    codes: list[str] = []
    if step is not None:
        add_authenticator(session, keys, admin.id, authenticator_name, totp_key, step)
        codes = make_recovery_codes(session, admin.id, now)
    row, token = start_session(session, admin.id, user_agent, now)
    once_committed(
        session,
        log.info,
        "first administrator set up",
        admin_id=admin.id,
        sign_in_id=row.id,
    )
    return FirstAdmin(admin, row, token, codes)


# One's own account (account_routes.py)


def change_password(
    session: Session, row: AdminSession, password: str, now: datetime
) -> None:
    """A new password, from the session `row`: every other session of
    theirs ends, and any unused password link. The caller has checked it
    (password_problems) and commits."""
    set_password(session, row.admin_id, password, now, keep=row.id)


def set_password(
    session: Session,
    admin_id: int,
    password: str,
    now: datetime,
    *,
    keep: int | None = None,
) -> None:
    """A new password: their sessions end, all but `keep`, and any unused
    password link. The caller has checked it (password_problems) and
    commits."""
    _set_password(session, admin_id, password, now)
    ended = end_sessions(session, admin_id, now, keep=keep)
    void_password_links(session, admin_id, now)
    once_committed(
        session, log.info, "password changed", admin_id=admin_id, sessions_ended=ended
    )


def change_email(session: Session, admin: Admin, email: str, now: datetime) -> None:
    """Checked by email_problem; "" removes it. A clash with another
    administrator's is an IntegrityError on flush. Links already mailed to
    the old address stop working."""
    admin.email = email or None
    session.flush()
    void_password_links(session, admin.id, now)
    once_committed(
        session,
        log.info,
        "email changed",
        admin_id=admin.id,
        has_email=admin.email is not None,
    )


activity_mail_chosen = WriteMetric(
    log,
    meter.create_counter(
        "inventory.admin.activity_mail.changes",
        unit="{change}",
        description="Administrators turning on or off the mail of changes to who "
        "may sign in, by choice",
    ),
)


def choose_activity_mail(session: Session, admin_id: int, *, on: bool) -> None:
    """Whether the administrator is mailed what others change of who may
    sign in (activity.record). Their row is locked for it; nothing is
    written if it is so already. Not a sensitive change, so no code is
    asked (inventory-tng-ru40, 2026-11-29, New York time): it is off by
    default, so turning it off hides nothing from them that an account left
    as it was would see, and every change is still listed, and counted on
    every admin page (activity.unseen)."""
    admin = get_locked(session, Admin, admin_id)
    if admin is None or admin.activity_mail == on:
        return
    admin.activity_mail = on
    activity_mail_chosen.on_commit(
        session,
        "activity mail chosen",
        attributes={"choice": "on" if on else "off"},
        admin_id=admin_id,
        on=on,
    )


def authenticators(session: Session, admin_id: int) -> list[Authenticator]:
    return list(
        session.scalars(
            select(Authenticator)
            .where(*_current(admin_id))
            .order_by(Authenticator.created_at, Authenticator.id)
        )
    )


def rename_authenticator(
    session: Session, admin_id: int, authenticator_id: int, name: str
) -> bool:
    """False if it is not one of theirs. A name they already use is an
    IntegrityError on flush."""
    found = session.scalar(
        locked(
            select(Authenticator).where(
                *_current(admin_id), Authenticator.id == authenticator_id
            )
        )
    )
    if found is None:
        return False
    found.name = name
    session.flush()
    once_committed(
        session,
        log.info,
        "authenticator renamed",
        admin_id=admin_id,
        authenticator_id=found.id,
    )
    return True


Removal = Literal["removed", "totp_off", "missing", "last_required"]


def removal(
    current: list[Authenticator], authenticator_id: int, settings: SignInSettings
) -> tuple[Removal, Authenticator | None]:
    """What removing `authenticator_id` from the administrator's `current`
    ones would do, and the one it would remove: the last one goes only
    while TOTP is optional, and turns TOTP off. Asked first and done by the
    same rule."""
    found = next((a for a in current if a.id == authenticator_id), None)
    if found is None:
        return "missing", None
    last = len(current) == 1
    if last and settings.totp_policy == "required":
        return "last_required", found
    return ("totp_off" if last else "removed"), found


def remove_authenticator(
    session: Session, admin_id: int, authenticator_id: int, now: datetime
) -> Removal:
    """Its key is wiped (removal says when it may go). The last one takes the
    recovery codes with it: TOTP is then off."""
    # Locked in order, so two removals cannot each leave the other's last.
    current = locked_authenticators(session, admin_id)
    outcome, found = removal(current, authenticator_id, sign_in_settings(session))
    if found is None or outcome == "last_required":
        return outcome
    retire(found, now)
    totp_off = outcome == "totp_off"
    if totp_off:
        _void_recovery_codes(session, admin_id, now)
    once_committed(
        session,
        log.info,
        "authenticator removed",
        admin_id=admin_id,
        authenticator_id=found.id,
        totp_off=totp_off,
    )
    return outcome


def has_recovery_codes(session: Session, admin_id: int) -> bool:
    return exists_where(session, *_unused_codes(admin_id))


def asks_code(session: Session, admin: Admin) -> bool:
    """Whether a code is asked for, at sign-in and to confirm, not the
    password: with a current authenticator, or asked to set one up again,
    when a recovery code is the second factor. Recovery codes without an
    authenticator exist only then: removing the last authenticator, or a
    reset, voids them."""
    return admin.must_set_up_totp or uses_totp(session, admin.id)


def recovery_codes_left(session: Session, admin_id: int) -> int:
    return session.scalar(select(func.count()).where(*_unused_codes(admin_id))) or 0


def _void_recovery_codes(session: Session, admin_id: int, now: datetime) -> None:
    unused = session.scalars(
        locked(
            select(RecoveryCode)
            .where(*_unused_codes(admin_id))
            .order_by(RecoveryCode.id)
        )
    ).all()
    _clear_recovery_codes(session, admin_id, unused, now, "voided")


# Why a recovery code's hash was cleared.
CodeClearedBecause = Literal["used", "voided"]

codes_cleared = WriteMetric(
    log,
    meter.create_counter(
        "inventory.admin.recovery_codes_cleared",
        unit="{code}",
        description="Recovery codes used or voided, whose hashes were cleared, by why",
    ),
)


def _clear_recovery_codes(
    session: Session,
    admin_id: int,
    codes: Sequence[RecoveryCode],
    now: datetime,
    because: CodeClearedBecause,
) -> None:
    """Their codes `codes`, locked, used or voided now, and their hashes
    cleared in the same write: used_at keeps a code to one use, and the
    row stays (models.admins.RecoveryCode)."""
    for code in codes:
        if because == "used":
            code.used_at = now
        else:
            code.voided_at = now
        code.code_hash = None
    if codes:
        codes_cleared.on_commit(
            session,
            "recovery codes cleared",
            amount=len(codes),
            attributes={"reason": because},
            admin_id=admin_id,
            count=len(codes),
            reason=because,
        )


def _reset_authenticators(session: Session, admin_id: int, now: datetime) -> None:
    """Every authenticator of theirs retired and every unused recovery code
    voided, so a new one is set up at sign-in while TOTP is required."""
    for authenticator in locked_authenticators(session, admin_id):
        retire(authenticator, now)
    _void_recovery_codes(session, admin_id, now)


def current_sessions(
    session: Session, admin_id: int, now: datetime
) -> list[AdminSession]:
    """Their sessions still going, most recently used first."""
    return list(
        session.scalars(
            select(AdminSession)
            .where(AdminSession.admin_id == admin_id, *_live(now))
            .order_by(AdminSession.last_seen_at.desc(), AdminSession.id.desc())
        )
    )


def end_sessions(
    session: Session,
    admin_id: int,
    now: datetime,
    *,
    only: int | None = None,
    keep: int | None = None,
    event: str = "sessions ended",
) -> int:
    """End their sessions: just `only`, or all but `keep`, their token
    hashes cleared in the same write, and `event` logged. How many ended."""
    query = update(AdminSession).where(
        AdminSession.admin_id == admin_id, AdminSession.ended_at.is_(None)
    )
    if only is not None:
        query = query.where(AdminSession.id == only)
    if keep is not None:
        query = query.where(AdminSession.id != keep)
    ended = session.execute(
        query.values(ended_at=now, token_hash=None).returning(AdminSession.id)
    ).all()
    if ended:
        _sessions_cleared(
            session,
            event,
            "ended",
            len(ended),
            admin_id=admin_id,
            count=len(ended),
        )
    return len(ended)


# Password links (docs/decisions/0012)

# An emailed link, which only the mailbox's owner should have, lasts an hour.
EMAILED_LINK_LIFETIME: Final = timedelta(hours=1)
# Emailed links asked for, per account, whoever asks: enough for someone who
# lost the first mail, too few to fill a mailbox.
EMAILED_PER_ACCOUNT: Final = RateLimitItemPerHour(3)
# The links that set a password where none was: nothing changed to warn
# its owner of by mail.
FIRST_PASSWORD: Final[tuple[PasswordLinkKind, ...]] = ("invite", "restore")


def make_password_link(
    session: Session,
    admin_id: int,
    now: datetime,
    *,
    kind: PasswordLinkKind,
    made_by_id: int | None = None,
    recovery_token_hash: bytes | None = None,
) -> str:
    """A one-use link's token, the only time it is known (_make_link)."""
    return _make_link(
        session,
        admin_id,
        now,
        kind=kind,
        made_by_id=made_by_id,
        recovery_token_hash=recovery_token_hash,
    )[1]


def _make_link(
    session: Session,
    admin_id: int,
    now: datetime,
    *,
    kind: PasswordLinkKind,
    made_by_id: int | None = None,
    recovery_token_hash: bytes | None = None,
) -> tuple[PasswordLink, str]:
    """A one-use link and its token. It voids earlier links still unused,
    so the newest works: an emailed one voids only emailed ones, so asking
    by mail, which anyone may do, never undoes a link another administrator
    or the recovery token made. One another administrator made, to pass on,
    lasts a day; any other, an hour."""
    lifetime = MADE_LINK_LIFETIME if made_by_id is not None else EMAILED_LINK_LIFETIME
    # Their run-out links are cleared by the sweep below, with everyone's.
    lock_admin(session, admin_id)
    _void_usable_links(session, admin_id, now, emailed_only=kind == "emailed")
    token, token_hash = _new_token()
    link = PasswordLink(
        admin_id=admin_id,
        made_by_id=made_by_id,
        recovery_token_hash=recovery_token_hash,
        token_hash=token_hash,
        kind=kind,
        expires_at=now + lifetime,
    )
    session.add(link)
    session.flush()
    _clear_run_out_links(session, now)
    once_committed(
        session,
        log.info,
        "password link made",
        admin_id=admin_id,
        link_id=link.id,
        kind=kind,
        made_by_id=made_by_id,
    )
    return link, token


def void_password_links(
    session: Session, admin_id: int, now: datetime, *, emailed_only: bool = False
) -> None:
    """Their unused links void, opened or not, and their hashes cleared,
    after those run out are cleared (_clear_run_out_links). Their own row
    first (lock_admin), so making or voiding links waits for a reset, a
    sign-in or a link being used."""
    lock_admin(session, admin_id)
    _clear_run_out_links(session, now, admin_id)
    _void_usable_links(session, admin_id, now, emailed_only=emailed_only)


def _void_usable_links(
    session: Session, admin_id: int, now: datetime, *, emailed_only: bool
) -> None:
    """void_password_links's voiding, under its lock on their row."""
    # Not one run out that another request's sweep holds and is clearing:
    # waiting for it is needless, and a run-out link is never voided.
    query = select(PasswordLink).where(
        PasswordLink.admin_id == admin_id,
        *_usable_links(),
        ~and_(*_past_handle(now)),
    )
    if emailed_only:
        query = query.where(PasswordLink.emailed())
    for link in session.scalars(locked(query.order_by(PasswordLink.id))):
        clear_password_link(session, link, now, "voided")


def _clear_run_out_links(
    session: Session, now: datetime, admin_id: int | None = None
) -> None:
    """Clear the hashes of links past their time and their handle's
    (_past_handle): their links whenever they are opened, used or voided,
    whose caller has locked them (lock_admin); and, with no `admin_id`,
    every administrator's whenever any link is made (Ali, 2026-11-29, New
    York time), so with no job of its own. A used or voided link was
    cleared as it finished (its check, finished_is_cleared, says so), so
    only these are left.

    Row by row, so history records each, as nobody's doing (EXPIRY_ACTOR),
    not the request's that came by. In id order, FOR UPDATE SKIP LOCKED: a
    link another request holds is being opened, used, voided or cleared by
    it, or is left for the next sweep, and is never waited for. No
    administrator's row is locked for the sweep, so it waits for no reset
    or sign-in and deadlocks with none."""
    run_out = select(PasswordLink).where(
        PasswordLink.cleared_at.is_(None), *_past_handle(now)
    )
    if admin_id is not None:
        run_out = run_out.where(PasswordLink.admin_id == admin_id)
    with acting_as(session, EXPIRY_ACTOR):
        for link in session.scalars(
            locked(run_out.order_by(PasswordLink.id), skip_locked=True)
        ):
            clear_password_link(session, link, now, "expired")


def _past_handle(now: datetime) -> tuple[ColumnElement[bool], ...]:
    """A link past its own time and, if opened, its handle's, which may run
    past the link's: neither its token nor its handle can work again."""
    return (
        PasswordLink.expires_at <= now,
        or_(
            PasswordLink.handle_ends_at.is_(None),
            PasswordLink.handle_ends_at <= now,
        ),
    )


# Who history says cleared a link past its time: nobody did.
EXPIRY_ACTOR: Final = "system:expiry"

# Why a finished link's hashes were cleared.
ClearedBecause = Literal["used", "voided", "expired"]

links_cleared = WriteMetric(
    log,
    meter.create_counter(
        "inventory.admin.password_links.cleared",
        unit="{link}",
        description="Password links finished whose token and handle hashes "
        "were cleared, by kind and why",
    ),
)


def clear_password_link(
    session: Session, link: PasswordLink, now: datetime, because: ClearedBecause
) -> None:
    """A link finished now, used or voided (or run out: neither), its token
    and handle hashes cleared in the same write; its row and dates stay.
    A recovery link keeps its recovery token's hash, so that token never
    makes another link (recover). The caller has locked it and commits."""
    if because == "used":
        link.used_at = now
    elif because == "voided":
        link.voided_at = now
    link.token_hash = None
    link.handle_hash = None
    link.cleared_at = now
    links_cleared.on_commit(
        session,
        "password link cleared",
        attributes={"kind": link.kind, "reason": because},
        admin_id=link.admin_id,
        link_id=link.id,
        kind=link.kind,
        reason=because,
    )


@dataclass(frozen=True)
class EmailedReset:
    admin_id: int
    email: str
    token: str


def may_ask_for_reset(session: Session, address: str, limits: RateLimits) -> bool:
    """Asking by mail, per address, counted before anything else."""
    return limiter(session).hit(_per_address(limits), "forgot", address)


@refusals(
    log,
    meter.create_counter(
        "inventory.admin.emailed_resets.refused",
        unit="{request}",
        description="Password resets asked for by mail not made, none sent, by "
        "reason; the person asking is told the same either way",
    ),
)
def emailed_reset_refused(
    event: str,
    *,
    reason: Literal["no_such_address", "no_password", "rate_limited"],
    **fields: Unpack[Fields],
) -> None: ...


def emailed_reset(
    session: Session, username: str, now: datetime
) -> EmailedReset | None:
    """For a current administrator with an email and a password: a new
    emailed link, which resets the password only. None for anyone else,
    who is told the same."""
    admin = current_admin(session, username, Admin.email.is_not(None))
    # Locked and read again: a reset, a retire or a change of email may have
    # come while this looked them up.
    if admin is None or not lock_current(session, admin) or admin.email is None:
        emailed_reset_refused("emailed reset not made", reason="no_such_address")
        return None
    # No password: an invite, or a reset another administrator made, which
    # asking by mail must never undo.
    if not has_password(session, admin.id):
        emailed_reset_refused(
            "emailed reset not made", reason="no_password", admin_id=admin.id
        )
        return None
    if not limiter(session).hit(EMAILED_PER_ACCOUNT, "emailed_reset", str(admin.id)):
        emailed_reset_refused(
            "emailed reset not made",
            level="warning",
            reason="rate_limited",
            admin_id=admin.id,
        )
        return None
    set_actor(session, f"admin:{admin.id}")
    token = make_password_link(
        session,
        admin.id,
        now,
        kind="emailed",
    )
    return EmailedReset(admin.id, admin.email, token)


def may_use_password_link(session: Session, address: str, limits: RateLimits) -> bool:
    """Opening a link, or setting a password with one, per address."""
    return limiter(session).hit(_per_address(limits), "password_link", address)


# How opening a link from its address ended, but for opened (links_opened):
# refused, or, opened again in the browser that opened it, back to its form.
OpenOutcome = Literal["not_usable", "already_used", "rate_limited", "reopened_here"]


@refusals(
    log,
    meter.create_counter(
        "inventory.admin.password_link_openings",
        unit="{attempt}",
        description="Password links opened from their address, opened again "
        "in the browser that opened them, and those refused, by kind and "
        "outcome",
    ),
)
def count_opening(
    event: str,
    *,
    kind: PasswordLinkKind | Literal["unknown"],
    outcome: OpenOutcome,
    **fields: Unpack[Fields],
) -> None: ...


links_opened = count_opening.written()


@refusals(
    log,
    meter.create_counter(
        "inventory.admin.password_forms.refused",
        unit="{request}",
        description="Password forms asked for or sent with no opened "
        "link's handle that still works, or sent too often, by reason",
    ),
)
def password_form_refused(
    event: str,
    *,
    reason: Literal["not_open", "rate_limited"],
    **fields: Unpack[Fields],
) -> None: ...


def _find_link(
    session: Session, found_by: ColumnElement[bool], *, lock: bool
) -> tuple[PasswordLink, Admin] | None:
    """The link `found_by` finds, if it can still be used, and its current
    administrator; locked when it is about to be opened or used, so that
    happens once, and so a sign-in or a reset of theirs waits for it.
    An emailed link needs a password still there: one made just as another
    administrator reset the account must not undo the reset. `found_by`
    says how long it lasts: a token, the link's own time; a handle, its
    own (find_opened_link)."""
    query = (
        select(PasswordLink, Admin)
        .join(Admin, Admin.id == PasswordLink.admin_id)
        .where(
            found_by,
            *_usable_links(),
            Admin.retired_at.is_(None),
            or_(
                ~PasswordLink.emailed(),
                exists().where(AdminPassword.id == PasswordLink.admin_id),
            ),
        )
    )
    found = session.execute(query).one_or_none()
    if found is not None and lock:
        # Its administrator first, as resets and sign-in lock them, then
        # the link, read again as it may have been used or voided meanwhile.
        lock_admin(session, found[1].id)
        found = session.execute(locked(query, of=PasswordLink)).one_or_none()
    return None if found is None else (found[0], found[1])


def find_password_link(
    session: Session, token: str, now: datetime, *, lock: bool = False
) -> tuple[PasswordLink, Admin] | None:
    """The link this token, from its address, names, if it can still be
    used (_find_link): unopened, within its own time, so nobody presses
    Continue after it; opened, within that time or while its handle works,
    past it or not, so another browser is told it was used. One whose handle
    ran out is found until its own time ends: the caller says it doesn't
    work."""
    return _find_link(
        session,
        (PasswordLink.token_hash == digest(token))
        & or_(PasswordLink.expires_at > now, PasswordLink.handle_ends_at > now),
        lock=lock,
    )


def find_opened_link(
    session: Session, handle: str, now: datetime, *, lock: bool = False
) -> tuple[PasswordLink, Admin] | None:
    """The link opened with this handle, from its cookie, while the handle
    works (handle_ends_at), past the link's own time or not, and the link
    can still be used (_find_link); None with no handle."""
    if not handle:
        return None
    return _find_link(session, _handle_works(handle, now), lock=lock)


def opened_with(link: PasswordLink, handle: str, now: datetime) -> bool:
    """Whether the link its token found was opened with this handle, from
    this browser's cookie, which still works: opening it again here goes
    straight to its form."""
    return (
        bool(handle)
        and link.handle_hash is not None
        and link.handle_ends_at is not None
        and link.handle_ends_at > now
        and secrets.compare_digest(link.handle_hash, digest(handle))
    )


def _handle_works(handle: str, now: datetime) -> ColumnElement[bool]:
    """The link opened with this handle, before its handle_ends_at."""
    return (PasswordLink.handle_hash == digest(handle)) & (
        PasswordLink.handle_ends_at > now
    )


@dataclass(frozen=True)
class OpenedLink:
    """An opened link's handle, the only time it is known, and when it
    stops working."""

    handle: str
    expires_at: datetime


def open_password_link(
    session: Session, link: PasswordLink, now: datetime
) -> OpenedLink:
    """Open a link found by its token and locked (find_password_link): its
    token stops working, and a new handle, for a cookie, works instead for
    the sign-in settings' password_link_minutes, even past the link's own
    time (Ali, 2026-11-29, New York time). Its end is kept on the link (handle_ends_at), so
    changing the minutes moves no handle's end, which its cookie says too. The caller has checked
    it was not opened already, and commits."""
    _clear_run_out_links(session, now, link.admin_id)
    handle, handle_hash = _new_token()
    ends = now + timedelta(minutes=sign_in_settings(session).password_link_minutes)
    link.opened_at, link.handle_ends_at, link.handle_hash = now, ends, handle_hash
    links_opened.on_commit(
        session,
        "password link opened",
        attributes={"kind": link.kind, "outcome": "opened"},
        admin_id=link.admin_id,
        link_id=link.id,
        kind=link.kind,
    )
    return OpenedLink(handle, ends)


def use_password_link(
    session: Session, link: PasswordLink, password: str, now: datetime
) -> None:
    """Does what the link was made for: a new password (checked by the caller
    with password_problems), and, if it says so, its authenticators and
    recovery codes gone, so a new one is set up at sign-in while TOTP is
    required. Every session of theirs ends. The caller commits."""
    set_actor(session, f"admin:{link.admin_id}")
    _set_password(session, link.admin_id, password, now)
    if link.resets_authenticators:
        _reset_authenticators(session, link.admin_id, now)
    clear_password_link(session, link, now, "used")
    # Any other link for them, of whatever kind, would undo what this did.
    void_password_links(session, link.admin_id, now)
    ended = end_sessions(session, link.admin_id, now)
    once_committed(
        session,
        log.info,
        "password link used",
        admin_id=link.admin_id,
        link_id=link.id,
        kind=link.kind,
        sessions_ended=ended,
    )


# The recovery token (docs/decisions/0012)


@refusals(
    log,
    meter.create_counter(
        "inventory.admin.recoveries",
        unit="{attempt}",
        description="Uses of the operator's recovery token, by outcome",
    ),
)
def recovery_refused(
    event: str, *, outcome: TokenRefusal, **fields: Unpack[Fields]
) -> None: ...


# A recovery link made is a warning: it lets in whoever holds it.
recovery_links_made = recovery_refused.written(level="warning")


def recover(
    session: Session,
    expected: str,
    typed: str,
    username: str,
    address: str,
    now: datetime,
    notify: Notifier,
    limits: RateLimits,
) -> OpenedLink:
    """A one-use link, made with the operator's RECOVERY_TOKEN, that resets
    a current administrator's password and authenticators, opened at once
    (open_password_link), so its token is never in an address. Each
    recovery token works once: its hash is kept on the link it made. Raises
    TokenRefused."""
    _check_operator_token(session, "recovery", expected, typed, address, limits)
    token_hash = digest(typed.strip())
    if exists_where(session, PasswordLink.recovery_token_hash == token_hash):
        _refuse("recovery", "used")
    admin = current_admin(session, username)
    # Locked and read again, as a retire may have come meanwhile.
    if admin is None or not lock_current(session, admin):
        _refuse("recovery", "no_admin")
    set_actor(session, "system:recovery")
    made: list[PasswordLink] = []

    def make() -> None:
        made.append(
            _make_link(
                session,
                admin.id,
                now,
                kind="recovery",
                recovery_token_hash=token_hash,
            )[0]
        )

    # Two at once both pass the check above: the unique index stops one.
    if not unique(session, make, admin_id=admin.id):
        _refuse("recovery", "used")
    recovery_links_made.on_commit(
        session,
        "recovery link made",
        attributes={"outcome": "made"},
        admin_id=admin.id,
    )
    activity.record(
        session,
        "recovery_link_made",
        None,
        admin.id,
        notify,
        them=mail_messages.recovery_link_made,
    )
    return open_password_link(session, made[0], now)


# Other administrators (admins_routes.py)

# A link one administrator makes for another, which they pass on themselves.
# Mail says "for a day after this mail was sent", and the administrator
# pages "within a day": change them with it.
MADE_LINK_LIFETIME: Final = timedelta(hours=24)


# Why an invite, or an action on another administrator, was refused.
AdminRefusal = Literal["not_found", "themselves", "finished"]


class AdminRefused(Exception):  # noqa: N818 - an outcome the person is told about
    def __init__(self, reason: AdminRefusal) -> None:
        super().__init__(reason)
        self.reason: AdminRefusal = reason


AdminAction = Literal["invite", "reset", "retire", "restore", "mail_link"]
# Why, for the log: the page says only not found, but an operator should
# tell a session cut off meanwhile (signed_out, a warning) from a stale id.
# A link to mail: none of theirs by that id and token (no_such_link), no
# longer usable (finished), which the page says, or mailed once already
# (mailed), which no page offers again.
Why = Literal[
    "themselves", "no_such_admin", "signed_out", "no_such_link", "finished", "mailed"
]


@refusals(
    log,
    meter.create_counter(
        "inventory.admin.actions.refused",
        unit="{action}",
        description="Invitations, resets, retires, bring-backs and links "
        "mailed to an administrator refused, nothing changed, by the action "
        "and why",
    ),
)
def action_refused(
    event: str, *, action: AdminAction, why: Why, **fields: Unpack[Fields]
) -> None: ...


def _refuse_action(
    action: AdminAction,
    why: Why,
    by_admin_id: int,
    target_admin_id: int | None = None,
) -> NoReturn:
    action_refused(
        "administrator action refused",
        level="warning" if why == "signed_out" else "info",
        action=action,
        why=why,
        by_admin_id=by_admin_id,
        target_admin_id=target_admin_id,
    )
    raise AdminRefused(why if why in ("themselves", "finished") else "not_found")


sign_in_resets = WriteMetric(
    log,
    meter.create_counter(
        "inventory.admin.sign_in_resets",
        unit="{reset}",
        description="Administrators' sign-ins reset by another administrator",
    ),
)


def _remove_sign_in(session: Session, admin_id: int, now: datetime) -> int:
    """Their links are voided, their password goes, their authenticators are
    retired (keys wiped), their recovery codes voided and their sessions
    ended, so nothing a thief may hold works. Links first, as use_password_link
    locks its link before the password: a link being used meanwhile
    finishes, then this undoes it. A link made after this is the only one.
    The caller holds the administrators lock. How many sessions ended."""
    void_password_links(session, admin_id, now)
    ended = end_sessions(session, admin_id, now)
    if (password := get_locked(session, AdminPassword, admin_id)) is not None:
        session.delete(password)
    _reset_authenticators(session, admin_id, now)
    # A fresh start: whatever the operator asked of them before is moot.
    session.get_one(Admin, admin_id).must_set_up_totp = False
    return ended


def reset_admin_sign_in(
    session: Session,
    admin_id: int,
    by_admin_id: int,
    now: datetime,
    notify: Notifier,
) -> tuple[Admin, str, MadeByAdminKind]:
    """Reset another administrator's sign-in, at once (_remove_sign_in), even
    if the link is never used: never one's own, which the account page
    changes. Returns them, a one-use link that sets a new password, for the
    one acting to pass on, and its kind: one who never set a password has
    nothing to reset, so is invited again. TOTP is set up again at sign-in
    while required. Raises AdminRefused."""
    admin = _locked_other(session, "reset", admin_id, by_admin_id, retired=False)
    token, kind, ended = _reissue(session, admin, by_admin_id, now)
    if kind == "reset":
        sign_in_resets.on_commit(session, attributes={"action": "reset"})
    once_committed(
        session,
        log.info,
        "sign-in reset",
        target_admin_id=admin.id,
        by_admin_id=by_admin_id,
        kind=kind,
        sessions_ended=ended,
    )
    # One who never set a password is invited again instead.
    told = mail_messages.invited if kind == "invite" else mail_messages.reset_link_made
    them = told(_username(session, by_admin_id))
    activity.record(session, "sign_in_reset", by_admin_id, admin.id, notify, them=them)
    return admin, token, kind


def _reissue(
    session: Session, admin: Admin, by_admin_id: int | None, now: datetime
) -> tuple[str, MadeByAdminKind, int]:
    """Current again if retired, with everything they signed in with removed
    (_remove_sign_in), and a one-use link to start again with: a restore
    for one retired, a reset, or an invite for one who never set a
    password. Made by `by_admin_id`, or by the operator (None; an hour). For
    reset, bring back and let in. The caller holds the administrators lock.
    Returns the link, its kind and how many sessions ended."""
    kind: MadeByAdminKind = (
        "restore"
        if admin.retired_at is not None
        else "reset"
        if has_password(session, admin.id)
        else "invite"
    )
    admin.retired_at = None
    ended = _remove_sign_in(session, admin.id, now)
    token = make_password_link(
        session, admin.id, now, kind=kind, made_by_id=by_admin_id
    )
    return token, kind, ended


def invite(
    session: Session,
    username: str,
    email: str | None,
    made_by_id: int | None,
    now: datetime,
    notify: Notifier,
) -> tuple[Admin, str]:
    """A new administrator, with no password yet, so nobody can sign in as
    them, and the one-use link that lets them set one: made by another
    administrator, or by the operator (None), whose link lasts an hour. They
    set up TOTP at their first sign-in while it is required. A username or
    email already taken is an IntegrityError on flush; AdminRefused if the
    one inviting can no longer sign in (retired, or their sign-in reset,
    meanwhile)."""
    if made_by_id is None:
        _lock_every_admin(session)
    elif not lock_admins(session, made_by_id):
        _refuse_action("invite", "signed_out", made_by_id)
    admin = Admin(username=username, email=email or None)
    session.add(admin)
    session.flush()
    token = make_password_link(
        session, admin.id, now, kind="invite", made_by_id=made_by_id
    )
    once_committed(
        session,
        log.info,
        "administrator invited",
        admin_id=admin.id,
        made_by_id=made_by_id,
    )
    them = (
        mail_messages.invited(_username(session, made_by_id))
        if made_by_id is not None
        else mail_messages.invited_by_operator
    )
    row = activity.record(session, "invited", made_by_id, admin.id, notify, them=them)
    # What came before them, their invite too, is no news to them.
    activity.mark_seen(session, admin.id, row.id)
    return admin, token


def _username(session: Session, admin_id: int) -> str:
    """The username of the administrator who acts, whom the mail to the
    one they acted on names."""
    return session.get_one(Admin, admin_id).username


def has_password(session: Session, admin_id: int) -> bool:
    return exists_where(session, AdminPassword.id == admin_id)


def admins_with_passwords(session: Session) -> set[int]:
    return set(session.scalars(select(AdminPassword.id)))


def admin_can_sign_in(session: Session, admin: Admin) -> bool:
    return admin.retired_at is None and has_password(session, admin.id)


def admins_who_can_sign_in(session: Session) -> int:
    """Current administrators with a password: an invite not yet taken up
    cannot let anyone back in."""
    return (
        session.scalar(
            select(func.count())
            .select_from(Admin)
            .join(AdminPassword, AdminPassword.id == Admin.id)
            .where(Admin.retired_at.is_(None))
        )
        or 0
    )


def lock_admin(session: Session, admin_id: int) -> None:
    """Lock one administrator's row, before anything else of theirs is
    locked, as lock_admins does for them all. FOR NO KEY UPDATE
    (key_share): it waits for every other such lock, but not for a row that
    refers to theirs being inserted (a password, a link, a ledger row),
    which FOR UPDATE would also hold up. It does not read the row again."""
    session.execute(
        locked(select(Admin.id).where(Admin.id == admin_id), key_share=True)
    )


def lock_current(session: Session, admin: Admin) -> bool:
    """Lock their row and read it again, for a path that found them
    unlocked: True if they are still current."""
    get_locked(session, Admin, admin.id, key_share=True)
    return admin.retired_at is None


def lock_admins(session: Session, by_admin_id: int) -> bool:
    """Lock every administrator row, in one order, and read them again, so
    changes to who may sign in happen one at a time and never deadlock.
    False if the one acting can no longer sign in: retired, or their own
    sign-in reset meanwhile, so a request already waiting from a session
    just cut off changes nothing. As the one acting can always sign in and
    is never the one acted on, someone who can sign in always remains."""
    _lock_every_admin(session)
    return admin_can_sign_in(session, session.get_one(Admin, by_admin_id))


def _lock_every_admin(session: Session) -> list[Admin]:
    """Every administrator row, locked in one order and read again."""
    return list(
        session.scalars(locked(select(Admin).order_by(Admin.id), key_share=True))
    )


def _locked_other(
    session: Session,
    action: AdminAction,
    admin_id: int,
    by_admin_id: int,
    *,
    retired: bool,
) -> Admin:
    """Under the administrators lock (lock_admins), the other administrator
    to act on, retired or current as asked. AdminRefused: 'themselves' for
    oneself, which only a current administrator can be; 'not_found' if
    there is none, or the one acting can no longer sign in. An id with no
    administrator at all is refused before any lock."""
    if admin_id == by_admin_id:
        _refuse_action(action, "themselves", by_admin_id, admin_id)
    admin = session.get(Admin, admin_id)
    if admin is None:
        _refuse_action(action, "no_such_admin", by_admin_id, admin_id)
    # lock_admins reads every administrator again, this one too.
    if not lock_admins(session, by_admin_id):
        _refuse_action(action, "signed_out", by_admin_id, admin_id)
    if (admin.retired_at is not None) != retired:
        _refuse_action(action, "no_such_admin", by_admin_id, admin_id)
    return admin


def retire_admin(
    session: Session,
    admin_id: int,
    by_admin_id: int,
    now: datetime,
    notify: Notifier,
) -> None:
    """Retire another administrator (_retire). Never oneself; someone who
    can sign in always remains (lock_admins). Raises AdminRefused."""
    admin = _locked_other(session, "retire", admin_id, by_admin_id, retired=False)
    ended = _retire(session, admin, now)
    once_committed(
        session,
        log.info,
        "administrator retired",
        target_admin_id=admin.id,
        by_admin_id=by_admin_id,
        sessions_ended=ended,
    )
    activity.record(
        session, "retired", by_admin_id, admin.id, notify, them=mail_messages.retired
    )


def _retire(session: Session, admin: Admin, now: datetime) -> int:
    """Retired, with everything they sign in with removed (_remove_sign_in),
    so a retired account holds no credential to steal or crack. How many
    sessions ended."""
    admin.retired_at = now
    return _remove_sign_in(session, admin.id, now)


def restore_admin(
    session: Session,
    admin_id: int,
    by_admin_id: int,
    now: datetime,
    notify: Notifier,
) -> tuple[Admin, str]:
    """Bring a retired administrator back (_reissue). Retiring removed
    everything they signed in with, so they start again as if invited:
    returns them and a one-use link that lets them set a password, for
    the one acting to pass on. Raises AdminRefused."""
    admin = _locked_other(session, "restore", admin_id, by_admin_id, retired=True)
    token, _, _ = _reissue(session, admin, by_admin_id, now)
    once_committed(
        session,
        log.info,
        "administrator restored",
        target_admin_id=admin_id,
        by_admin_id=by_admin_id,
    )
    activity.record(
        session,
        "restored",
        by_admin_id,
        admin.id,
        notify,
        them=mail_messages.restored(_username(session, by_admin_id)),
    )
    return admin, token


links_mailed = WriteMetric(
    log,
    meter.create_counter(
        "inventory.admin.password_links.mailed",
        unit="{link}",
        description="Password links mailed by the administrator who made "
        "them to the one they were made for, by kind",
    ),
)


def mailable_link_id(session: Session, token: str, by_admin_id: int) -> int | None:
    """The id of the link `token` opens, for its page's Mail it button, if
    its maker may mail it (_mailable); None if not, or once it no longer
    opens. mail_made_link holds to the same rule."""
    return session.scalar(
        select(PasswordLink.id).where(
            PasswordLink.token_hash == digest(token), *_mailable(by_admin_id)
        )
    )


def _mailable(by_admin_id: int) -> tuple[ColumnElement[bool], ...]:
    """A link `by_admin_id` may mail from its page: an invite or a
    bring-back (MAILABLE) they made, never a reset's (_from_a_reset)."""
    return (
        PasswordLink.made_by_id == by_admin_id,
        PasswordLink.kind.in_(MAILABLE),
        ~_from_a_reset(),
    )


def _from_a_reset() -> ColumnElement[bool]:
    """A link of kind invite that a reset made (_reissue), for one who never
    set a password, which stays copy-only as every reset does (Ali,
    2026-11-29, New York time). Without a column for it: inviting someone
    makes their account and its first link together, so a later invite
    link of theirs came from a reset. Bringing back makes the only
    restores another administrator makes."""
    earlier = aliased(PasswordLink)
    return (PasswordLink.kind == "invite") & exists().where(
        earlier.admin_id == PasswordLink.admin_id, earlier.id < PasswordLink.id
    )


def mail_made_link(
    session: Session,
    admin_id: int,
    link_id: int,
    token: str,
    by_admin_id: int,
    now: datetime,
    notify: Notifier,
    link: str,
) -> tuple[Admin, MadeByAdminKind]:
    """Mail `link`, which opens with `token`, to the administrator it was
    made for, from its page, by the one who made it: an invite or a
    bring-back with an address (MAILABLE), still unopened and within its
    time, and only once. Never a reset's, however sent (_from_a_reset). The mail says it works for a day after it was
    sent, so it does: its time starts again now, once, so it lasts two days
    at most. Only the token's hash is kept, so the page sends the token it
    shows; only the mail carries it on. Recorded in the activity list.
    Returns them and its kind. AdminRefused: 'finished' if it was used,
    voided, opened or ran out; 'not_found' if there is no such link of
    theirs, the token isn't its (while it is kept to compare), it was
    mailed already, or the one acting can no longer sign in."""
    if not lock_admins(session, by_admin_id):
        _refuse_action("mail_link", "signed_out", by_admin_id, admin_id)
    found = session.scalar(
        locked(
            select(PasswordLink).where(
                PasswordLink.id == link_id,
                PasswordLink.admin_id == admin_id,
                *_mailable(by_admin_id),
            )
        )
    )
    admin = session.get(Admin, admin_id)
    if found is None or admin is None or admin.email is None:
        _refuse_action("mail_link", "no_such_link", by_admin_id, admin_id)
    # The token first, while its hash is kept: a wrong one learns nothing
    # of the link. Once cleared, its maker is told it is finished.
    if found.token_hash is not None and not secrets.compare_digest(
        found.token_hash, digest(token)
    ):
        _refuse_action("mail_link", "no_such_link", by_admin_id, admin_id)
    if (
        found.token_hash is None
        or found.opened_at is not None
        or found.expires_at <= now
    ):
        # A used or voided link, retiring's too, is cleared at once; one
        # past its time may not be cleared yet.
        _refuse_action("mail_link", "finished", by_admin_id, admin_id)
    if found.mailed_at is not None:
        _refuse_action("mail_link", "mailed", by_admin_id, admin_id)
    kind: MadeByAdminKind = "invite" if found.kind == "invite" else "restore"
    found.mailed_at = now
    found.expires_at = now + MADE_LINK_LIFETIME
    links_mailed.on_commit(
        session,
        "password link mailed",
        attributes={"kind": kind},
        link_id=found.id,
        target_admin_id=admin_id,
        by_admin_id=by_admin_id,
        kind=kind,
    )
    by = _username(session, by_admin_id)
    activity.record(
        session,
        "link_mailed",
        by_admin_id,
        admin_id,
        notify,
        them=mail_messages.made_link(by, kind, link),
    )
    return admin, kind


# The operator's break-glass (docs/decisions/0018), from python -m
# inventory_tng.manage admins: no administrator acts, so none needs to
# sign in. Their links are made by nobody (made_by_id NULL), so last an
# hour.


# In the history and the logs as the one who did it.
OPERATOR_ACTOR: Final = "system:operator"


class OperatorRefused(Exception):  # noqa: N818 - an outcome the operator is told about
    """An operator command refused, and why, as its words to the operator."""


def lock_down(
    session: Session, expected: int, now: datetime, notify: Notifier
) -> list[Admin]:
    """Retire every current administrator at once, as retiring one does
    (_retire), and revoke every registration code they may have made, for
    when several may be compromised. `expected` is how many the operator
    believes are current, so a typo or a stale belief refuses rather than
    surprises. Those retired are told by mail, as nobody is left to see it
    in the app. Returns them. Raises OperatorRefused."""
    current = [a for a in _lock_every_admin(session) if a.retired_at is None]
    if len(current) != expected:
        log.warning("lockdown refused", current=len(current), expected=expected)
        raise OperatorRefused(
            f"{len(current)} administrators are current, not {expected}."
        )
    set_actor(session, OPERATOR_ACTOR)
    # Done to each of them, so each is told, whatever mail they chose
    # (activity.record's `them`, for one).
    row = activity.record(session, "locked_down", None, None, notify, quiet=True)
    told = mail_messages.activity(activity.words(session, row))
    for admin in current:
        notify.tell(admin.email, admin.id, told)
        _retire(session, admin, now)
    codes = devices.revoke_every_code(session, now)
    once_committed(
        session,
        log.warning,
        "administrators locked out",
        admin_ids=[a.id for a in current],
        registration_codes_revoked=codes,
    )
    return current


def let_in(
    session: Session, username: str, now: datetime, notify: Notifier
) -> tuple[Admin, str]:
    """Let one administrator back in, retired or not, with everything they
    signed in with removed (_remove_sign_in): returns them and a one-use
    password link, lasting an hour, for the operator to pass on, with which
    they set a password and set up TOTP again. Raises OperatorRefused."""
    _lock_every_admin(session)
    admin = admin_named(session, username)
    if admin is None:
        raise OperatorRefused(f"No administrator is called {username}.")
    set_actor(session, OPERATOR_ACTOR)
    token, _, _ = _reissue(session, admin, None, now)
    once_committed(session, log.warning, "administrator let in", admin_id=admin.id)
    activity.record(
        session, "let_in", None, admin.id, notify, them=mail_messages.let_in
    )
    return admin, token


def invite_by_operator(
    session: Session, username: str, email: str | None, now: datetime, notify: Notifier
) -> tuple[Admin, str]:
    """A new administrator, invited by the operator (invite). Raises
    OperatorRefused for a username or email taken or not allowed."""
    if problem := username_problem(username) or email_problem(email or ""):
        raise OperatorRefused(problem)
    set_actor(session, OPERATOR_ACTOR)
    made: list[tuple[Admin, str]] = []
    if not unique(
        session,
        lambda: made.append(invite(session, username, email, None, now, notify)),
    ):
        raise OperatorRefused("Another administrator has that username or email.")
    return made[0]


def retire_authenticators(
    session: Session, keys: TotpKeys, now: datetime, *, every: bool, notify: Notifier
) -> tuple[int, list[str]]:
    """Retire every authenticator that cannot be read (a lost TOTP key), or
    `every` one (a leaked key: resealing does not change TOTP secrets), and
    end their administrators' sessions, which may be a thief's. Recovery
    codes stay: each such administrator signs in with their password and one
    and must set up TOTP again (Admin.must_set_up_totp). One left with no
    second factor has their sign-in removed, as the password alone must not
    get in. Each is mailed what to do. Returns how many authenticators were
    retired, and the usernames of those left with none, to let in."""
    admins = _lock_every_admin(session)
    set_actor(session, OPERATOR_ACTOR)
    retired, stranded = 0, []
    for admin in admins:
        chosen = [
            a
            for a in locked_authenticators(session, admin.id)
            if every or open_key(keys, a) is None
        ]
        if not chosen:
            continue
        for authenticator in chosen:
            retire(authenticator, now)
        retired += len(chosen)
        if admin.retired_at is not None or uses_totp(session, admin.id):
            continue
        if has_recovery_codes(session, admin.id):
            admin.must_set_up_totp = True
            end_sessions(session, admin.id, now)
            notify.tell(admin.email, admin.id, mail_messages.authenticators_retired)
        else:
            _remove_sign_in(session, admin.id, now)
            stranded.append(admin.username)
            notify.tell(admin.email, admin.id, mail_messages.left_without_a_factor)
    once_committed(
        session,
        log.warning,
        "authenticators retired",
        retired=retired,
        every=every,
        stranded=len(stranded),
    )
    if retired:
        # Each told in their own words, above.
        activity.record(
            session, "authenticators_retired", None, None, notify, quiet=True
        )
    return retired, stranded
