"""Administrators, how they sign in (docs/decisions/0012), and what they
are told of."""

from datetime import datetime
from typing import Any, Final, Literal, get_args

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ColumnElement,
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    SmallInteger,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from inventory_tng.core.db.base import Base
from inventory_tng.core.db.protection import protection
from inventory_tng.models.base import (
    CreatedAt,
    IntId,
    RetiredAt,
    between,
    one_of,
    reference,
    unique_current_name,
)

# How long a username and an authenticator's name may be, in characters,
# lowest and highest, and an email address at most: what their check
# constraints hold and admins/accounts.py checks as they are typed. The
# browser tests write the longest username again
# (frontend/browser-tests/menu.spec.ts USERNAME_MAX).
USERNAME_LENGTH: Final = (1, 64)
EMAIL_MAX: Final = 254
AUTHENTICATOR_NAME_LENGTH: Final = (1, 64)
# The longest password taken: room for any passphrase or password
# manager's, and a bound on what a form may post. The shortest is a sign-in
# setting (models/site_settings.py, PASSWORD_MIN_CHARACTERS).
PASSWORD_MAX: Final = 256
# A username: letters, digits, dots, underscores and dashes, as both
# PostgreSQL and Python read it.
USERNAME_PATTERN: Final = "[A-Za-z0-9._-]{{{},{}}}".format(*USERNAME_LENGTH)

# At this many recovery codes left or fewer, an administrator is told to
# make new ones: on the account page, in the mail when one is used, and
# after signing in with one.
RECOVERY_CODES_LOW: Final = 3


def running_low(left: int) -> bool:
    return left <= RECOVERY_CODES_LOW


# What a password link is for (docs/decisions/0012): an invite; asking by
# mail; a reset of the account's sign-in; bringing a retired administrator
# back; the operator's recovery token. An invite, a reset or a restore is
# made by another administrator (made_by_id), or by the operator's commands
# (NULL; accounts.let_in, invite_by_operator). Every one sets a password.
# Using a reset or recovery one removes the authenticators too: a reset
# removed them when it was made already, and again catches any added from
# a session cut off meanwhile (inventory-tng-8i4.50.4 closes that
# properly; then reset can go).
PasswordLinkKind = Literal["invite", "emailed", "reset", "restore", "recovery"]
PASSWORD_LINK_KINDS: Final[tuple[PasswordLinkKind, ...]] = get_args(PasswordLinkKind)
# What a link made for another administrator does: lets them set a first
# password, a new one, or one to come back with.
MadeByAdminKind = Literal["invite", "reset", "restore"]
MADE_BY_ADMIN: Final[tuple[MadeByAdminKind, ...]] = get_args(MadeByAdminKind)
RESETS_AUTHENTICATORS: Final[tuple[PasswordLinkKind, ...]] = ("reset", "recovery")
# The links made for another administrator that their maker may mail them
# from the link's page (Ali, 2026-11-29, New York time): an invite or a
# bring-back. Never a reset: one is often made because the account, and its
# mailbox, may be compromised.
MAILABLE: Final[tuple[MadeByAdminKind, ...]] = ("invite", "restore")
# What administrators are told of (admins/activity.py): changes to who may sign
# in. A new kind is added here, to activity.WORDS and to its migration's
# check.
ActivityKind = Literal[
    "invited",
    "sign_in_reset",
    "retired",
    "restored",
    "recovery_link_made",
    "sign_in_settings_changed",
    "locked_down",
    "let_in",
    "authenticators_retired",
    "link_mailed",
]
ACTIVITY_KINDS: Final[tuple[ActivityKind, ...]] = get_args(ActivityKind)


class Admin(Base):
    """Someone who signs in to change things (docs/decisions/0004, 0012).
    Their password, authenticators and sessions are rows of their own, so
    this row's history holds no secret."""

    __tablename__ = "admin"
    __table_args__ = (
        # Never reused, even once retired, so a name always means one person.
        Index("uq_admin_username", text("lower(username)"), unique=True),
        Index(
            "uq_admin_email",
            text("lower(email)"),
            unique=True,
            postgresql_where=text("email IS NOT NULL"),
        ),
        CheckConstraint(f"username ~ '^{USERNAME_PATTERN}$'", name="username"),
        CheckConstraint(
            "email ~ '^[^@[:space:]]+@[^@[:space:]]+$'"
            f" AND length(email) <= {EMAIL_MAX}",
            name="email",
        ),
        protection(owner="admins/accounts.py", lock="row", history=True),
    )

    id: Mapped[IntId]
    created_at: Mapped[CreatedAt]
    username: Mapped[str] = mapped_column(Text)
    # Optional: only for password resets and notices.
    email: Mapped[str | None] = mapped_column(Text)
    retired_at: Mapped[RetiredAt]
    # Their authenticators retired by the operator (accounts.
    # retire_authenticators): they sign in with a recovery code and must set
    # one up again, whatever the TOTP policy; with no code left, not with
    # the password alone. Cleared by a new authenticator or a reset.
    must_set_up_totp: Mapped[bool] = mapped_column(server_default=text("false"))
    # Whether they asked to be mailed what others change of who may sign in
    # (admins/activity.py), on their account page. Off by default (Ali,
    # 2026-11-29, New York time): the activity list is the record.
    activity_mail: Mapped[bool] = mapped_column(server_default=text("false"))


class AdminPassword(Base):
    """An administrator's password, as argon2-cffi hashed it, keyed by their
    id. No row means they were invited and have not chosen one yet."""

    __tablename__ = "admin_password"
    __table_args__ = (protection(owner="admins/accounts.py", lock="row", history=True),)

    id: Mapped[int] = mapped_column(
        ForeignKey("admin.id", ondelete="RESTRICT"), primary_key=True
    )
    created_at: Mapped[CreatedAt]
    password_hash: Mapped[str] = mapped_column(Text, info={"secret": True})
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Authenticator(Base):
    """One TOTP app an administrator signs in with. Its key is sealed
    (admins/sealed_totp_keys.py) and wiped when it is removed. An
    administrator uses TOTP if they have a current one."""

    __tablename__ = "authenticator"
    __table_args__ = (
        unique_current_name("authenticator", "admin_id"),
        CheckConstraint(
            "(sealed_key IS NULL) = (retired_at IS NOT NULL)"
            " AND (key_version IS NULL) = (sealed_key IS NULL)",
            name="key_until_retired",
        ),
        between("length(name)", AUTHENTICATOR_NAME_LENGTH, name="name"),
        protection(owner="admins/accounts.py", lock="row", history=True),
    )

    id: Mapped[IntId]
    created_at: Mapped[CreatedAt]
    admin_id: Mapped[int] = reference("admin.id")
    # What the administrator calls it, such as "Pixel".
    name: Mapped[str] = mapped_column(Text)
    # pyotp's base32 key, sealed for this administrator
    # (sealed_totp_keys.TotpKeys), and the version of TOTP_KEYS_DIR's key it
    # was sealed with. Resealing with a newer version changes nothing anyone
    # did.
    sealed_key: Mapped[bytes | None] = mapped_column(
        LargeBinary, info={"secret": True, "not_a_change": True}
    )
    key_version: Mapped[int | None] = mapped_column(
        SmallInteger, info={"not_a_change": True}
    )
    # The last time step a code was accepted for: that one and earlier ones
    # are refused, so a code cannot be used twice.
    last_step: Mapped[int | None] = mapped_column(
        BigInteger, info={"not_a_change": True}
    )
    retired_at: Mapped[RetiredAt]


# Whether an authenticator is current: not removed.
CURRENT_TOTP: Final = Authenticator.retired_at.is_(None)


class RecoveryCode(Base):
    """One of an administrator's one-use codes, for when their authenticator
    is lost. Only its hash is kept, and only until it is used or voided
    (accounts._clear_recovery_codes): used_at keeps it to one use, and the row
    stays, a record of when."""

    __tablename__ = "recovery_code"
    __table_args__ = (
        CheckConstraint(
            "(code_hash IS NULL) = (used_at IS NOT NULL OR voided_at IS NOT NULL)",
            name="cleared_once_finished",
        ),
        protection(owner="admins/accounts.py", lock="row", history=True),
    )

    id: Mapped[IntId]
    created_at: Mapped[CreatedAt]
    admin_id: Mapped[int] = reference("admin.id")
    code_hash: Mapped[bytes | None] = mapped_column(
        LargeBinary, unique=True, info={"secret": True}
    )
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set on the codes still unused when new ones are made.
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AdminSession(Base):
    """One signed-in browser, told apart by a cookie whose hash is kept, as a
    device's is (docs/decisions/0009), until it ends: its hash goes as it is
    ended, or, once run out, at the next sign-in of anyone
    (accounts.clear_run_out_sessions), which sets ended_at to expires_at."""

    __tablename__ = "admin_session"
    __table_args__ = (
        CheckConstraint(
            "(token_hash IS NULL) = (ended_at IS NOT NULL)",
            name="cleared_once_ended",
        ),
        protection(owner="admins/accounts.py", lock=None, history=False),
    )

    id: Mapped[IntId]
    created_at: Mapped[CreatedAt]
    admin_id: Mapped[int] = reference("admin.id")
    token_hash: Mapped[bytes | None] = mapped_column(
        LargeBinary, unique=True, info={"secret": True}
    )
    # Set at sign-in from the session length then; used or not, it ends here.
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # When a code (or the password, without TOTP) was last typed for a
    # sensitive action, and when the last sensitive action was done.
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_sensitive_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When a code was last typed for a change to another administrator
    # (accounts.account_change_open): not at sign-in, so the first such
    # change in a session always asks for one.
    account_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    # The browser's User-Agent, to tell sessions apart on the account page.
    user_agent: Mapped[str | None] = mapped_column(Text)
    # When it was ended, or, for one that ran out, its expires_at.
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PasswordLink(Base):
    """A one-use link that sets an administrator's password, and for some
    kinds resets their authenticators too (RESETS_AUTHENTICATORS). Opening
    it trades its token, which travels in its address, for a handle kept in
    a cookie (accounts.open_password_link): from then on only the handle
    works. Once it is finished, its token and handle hashes are cleared and
    the row stays, a record of who was let in and when: when it is used or
    voided, or, past its time and its handle's, when their links are next
    touched or anyone's link is made (accounts.clear_password_link,
    _clear_run_out_links)."""

    __tablename__ = "password_link"
    __table_args__ = (
        CheckConstraint(one_of("kind", PASSWORD_LINK_KINDS), name="kind"),
        CheckConstraint(
            f"made_by_id IS NULL OR {one_of('kind', MADE_BY_ADMIN)}",
            name="made_by",
        ),
        CheckConstraint(
            "(recovery_token_hash IS NOT NULL) = (kind = 'recovery')",
            name="recovery",
        ),
        CheckConstraint(
            "(handle_hash IS NOT NULL) = (opened_at IS NOT NULL AND cleared_at IS NULL)",
            name="opened",
        ),
        CheckConstraint(
            "(opened_at IS NULL) = (handle_ends_at IS NULL)"
            " AND handle_ends_at > opened_at",
            name="handle_ends",
        ),
        CheckConstraint(
            "(token_hash IS NULL) = (cleared_at IS NOT NULL)", name="cleared"
        ),
        CheckConstraint(
            "cleared_at IS NULL OR used_at IS NOT NULL OR voided_at IS NOT NULL"
            " OR cleared_at >= expires_at",
            name="cleared_once_finished",
        ),
        # And the other way: used or voided, it is cleared in the same write.
        CheckConstraint(
            "(used_at IS NULL AND voided_at IS NULL) OR cleared_at IS NOT NULL",
            name="finished_is_cleared",
        ),
        CheckConstraint("made_by_id <> admin_id", name="not_made_for_oneself"),
        CheckConstraint(
            "mailed_at IS NULL OR "
            f"(made_by_id IS NOT NULL AND {one_of('kind', MAILABLE)})",
            name="mailed",
        ),
        protection(owner="admins/accounts.py", lock="row", history=True),
    )

    id: Mapped[IntId]
    created_at: Mapped[CreatedAt]
    admin_id: Mapped[int] = reference("admin.id")
    made_by_id: Mapped[int | None] = reference("admin.id")
    # Made with the operator's recovery token: its hash, so it works once.
    # Kept when the link's other hashes are cleared: only its uniqueness
    # stops the same recovery token making a second link.
    recovery_token_hash: Mapped[bytes | None] = mapped_column(
        LargeBinary, unique=True, info={"secret": True}
    )
    token_hash: Mapped[bytes | None] = mapped_column(
        LargeBinary, unique=True, info={"secret": True}
    )
    kind: Mapped[PasswordLinkKind] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # When it was opened, when its handle stops working (the sign-in
    # settings' password_link_minutes then, so changing them later moves
    # no handle's end), and the hash of the handle its cookie holds.
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    handle_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    handle_hash: Mapped[bytes | None] = mapped_column(
        LargeBinary, unique=True, info={"secret": True}
    )
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set when a newer link for the same administrator replaces it.
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When its maker mailed it from its page (accounts.mail_made_link): once
    # at most, as mailing starts its day again.
    mailed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When its token and handle hashes were cleared, once it was finished.
    cleared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def resets_authenticators(self) -> bool:
        return self.kind in RESETS_AUTHENTICATORS

    @classmethod
    def emailed(cls) -> ColumnElement[bool]:
        return cls.kind == "emailed"


class Activity(Base):
    """A change to who may sign in (admins/activity.py), such as an
    administrator retired: shown on the administrators page and, until
    they have seen it there, on the home page, and mailed to those who asked.
    Only ever added to, so it is its own history, as the ledger is."""

    __tablename__ = "activity"
    __table_args__ = (
        CheckConstraint(one_of("kind", ACTIVITY_KINDS), name="kind"),
        # Only a change to the sign-in settings says what it changed.
        CheckConstraint(
            "changes IS NULL OR kind = 'sign_in_settings_changed'", name="changes"
        ),
        protection(owner="admins/activity.py", lock=None, history=False),
    )

    id: Mapped[IntId]
    at: Mapped[CreatedAt]
    kind: Mapped[ActivityKind] = mapped_column(Text)
    # Who did it; NULL for the operator, through a command.
    by_admin_id: Mapped[int | None] = reference("admin.id")
    # The administrator it was done to, if it was done to one.
    admin_id: Mapped[int | None] = reference("admin.id")
    # What it changed, for a kind that says so: each setting's name, with
    # its old and new values, as {"session_days": [7, 14]}
    # (activity.SETTING_WORDS).
    changes: Mapped[dict[str, list[Any]] | None] = mapped_column(
        JSONB(none_as_null=True)
    )


class ActivitySeen(Base):
    """The newest activity an administrator has been shown on the
    administrators page, keyed by their id, so admin pages can say how many
    came since (activity.unseen). Made the first time they open it."""

    __tablename__ = "activity_seen"
    __table_args__ = (protection(owner="admins/activity.py", lock=None, history=False),)

    id: Mapped[int] = mapped_column(
        ForeignKey("admin.id", ondelete="RESTRICT"), primary_key=True
    )
    activity_id: Mapped[int] = reference("activity.id")
