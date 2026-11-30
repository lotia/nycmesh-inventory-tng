"""Changes to who may sign in, such as an administrator reset or retired
(docs/decisions/0012). Each is recorded here once, as it happens, shown on
the administrators page ("Recent changes") and, until one has seen them
there, on the home page ("Since you last looked"); and mailed to the
administrators who asked for it on their account page (Admin.activity_mail;
off by default, Ali, 2026-11-29, New York time). Every other admin page says how many came since one last
opened the administrators page (unseen, mark_seen), so those not mailed
hear of it too. Kept for good, as the ledger is.

A new kind of activity is a name in models.admins.ActivityKind, its words in
WORDS and its migration's check: nothing else here changes."""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final

import structlog
from opentelemetry import metrics
from sqlalchemy import ColumnElement, and_, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from inventory_tng.admins import mail_messages
from inventory_tng.admins.mail_messages import (
    TOTP_POLICY_WORDS,
    characters,
    days,
    hours,
    minutes,
)
from inventory_tng.core.db.lookups import values_by
from inventory_tng.core.mail import Notifier, Told
from inventory_tng.core.metrics.writes import WriteMetric
from inventory_tng.core.phrases import gettext, joined, lazy_gettext
from inventory_tng.models.admins import Activity, ActivityKind, ActivitySeen, Admin

log = structlog.get_logger(__name__)
meter = metrics.get_meter(__name__)

# How each kind reads, from who did it and the administrator it was done to
# ("" for a kind done to none).
WORDS: Final[Mapping[ActivityKind, Callable[[str, str], str]]] = {
    "invited": lambda by, admin: gettext(
        "%(by)s invited %(admin)s", by=by, admin=admin
    ),
    "sign_in_reset": lambda by, admin: gettext(
        "%(by)s reset %(admin)s's sign-in", by=by, admin=admin
    ),
    "retired": lambda by, admin: gettext(
        "%(by)s retired %(admin)s", by=by, admin=admin
    ),
    "restored": lambda by, admin: gettext(
        "%(by)s brought back %(admin)s", by=by, admin=admin
    ),
    "recovery_link_made": lambda by, admin: gettext(
        "%(by)s made a link for %(admin)s with the recovery token",
        by=by,
        admin=admin,
    ),
    "sign_in_settings_changed": lambda by, _: gettext(
        "%(by)s changed the sign-in settings", by=by
    ),
    "locked_down": lambda by, _: gettext(
        "%(by)s retired every administrator and revoked every registration code",
        by=by,
    ),
    "let_in": lambda by, admin: gettext(
        "%(by)s let %(admin)s back in", by=by, admin=admin
    ),
    "authenticators_retired": lambda by, _: gettext(
        "%(by)s retired the authenticators a lost or leaked key sealed", by=by
    ),
    "link_mailed": lambda by, admin: gettext(
        "%(by)s mailed %(admin)s the link they made for them", by=by, admin=admin
    ),
}
# How a change to one sign-in setting reads, by its name, from its old and
# new values, in the settings page's order: what a "sign_in_settings_changed"
# row's changes say.
SETTING_WORDS: Final[Mapping[str, Callable[[Any, Any], str]]] = {
    "totp_policy": lambda old, new: gettext(
        "TOTP from %(old)s to %(new)s",
        old=TOTP_POLICY_WORDS[old],
        new=TOTP_POLICY_WORDS[new],
    ),
    "session_days": lambda old, new: gettext(
        "sessions from %(old)s to %(new)s", old=days(old), new=days(new)
    ),
    "confirm_hours": lambda old, new: gettext(
        "a code for a sensitive change from %(old)s to %(new)s",
        old=hours(old),
        new=hours(new),
    ),
    "confirm_idle_minutes": lambda old, new: gettext(
        "how long a code lasts unused from %(old)s to %(new)s",
        old=minutes(old),
        new=minutes(new),
    ),
    "account_change_minutes": lambda old, new: gettext(
        "the code for changing another administrator from %(old)s to %(new)s",
        old=_minutes_or_each_time(old),
        new=_minutes_or_each_time(new),
    ),
    "password_link_minutes": lambda old, new: gettext(
        "a password link's form from %(old)s to %(new)s",
        old=minutes(old),
        new=minutes(new),
    ),
    "password_min_characters": lambda old, new: gettext(
        "the shortest new password from %(old)s to %(new)s",
        old=characters(old),
        new=characters(new),
    ),
}
# Who did it, when no administrator did: a command run by the operator.
# Translators: who did something, at the start of a sentence.
OPERATOR: Final = lazy_gettext("The operator")
# How many a page lists, newest first.
SHOWN: Final = 20

recorded = WriteMetric(
    log,
    meter.create_counter(
        "inventory.admin.activity",
        unit="{change}",
        description="Changes to who may sign in, recorded, by kind",
    ),
)


@dataclass(frozen=True)
class Shown:
    id: int
    at: datetime
    words: str


def _minutes_or_each_time(num: int) -> str:
    """account_change_minutes: 0 asks for a code each time."""
    # Translators: as in "the code for changing another administrator from
    # 30 minutes to each time".
    return minutes(num) if num else gettext("each time")


def record(
    session: Session,
    kind: ActivityKind,
    by_admin_id: int | None,
    admin_id: int | None,
    notify: Notifier,
    *,
    them: Told | None = None,
    others: Told | None = None,
    quiet: bool = False,
    changes: Mapping[str, Sequence[Any]] | None = None,
) -> Activity:
    """Keep it, and send the mail it calls for: `them` to the administrator
    it was done to, if given, always; to every other current administrator
    who asked for this mail (Notifier.tell_admins), `others`, or the change
    in the feed's words, unless `quiet`, where the caller mails each one
    affected in their own words, as accounts.retire_authenticators does.
    `changes`, what it changed, each setting's old and new value by its
    name in SETTING_WORDS, is kept with it and said in its words. Account
    changes are mailed from here, so none forgets one of the two. Mail goes
    after the reply, or after a command commits, so only if it does."""
    if them is not None and admin_id is None:
        raise ValueError("a mail for the one it was done to needs them")
    target = session.get(Admin, admin_id) if admin_id is not None else None
    row = Activity(
        kind=kind,
        by_admin_id=by_admin_id,
        admin_id=admin_id,
        changes={name: list(values) for name, values in changes.items()}
        if changes
        else None,
    )
    session.add(row)
    session.flush()
    recorded.on_commit(
        session,
        "activity recorded",
        attributes={"kind": kind},
        activity_id=row.id,
        kind=kind,
        by_admin_id=by_admin_id,
        target_admin_id=admin_id,
    )
    if not notify.on:
        return row
    if them is not None and target is not None:
        notify.tell(target.email, target.id, them)
    if not quiet:
        told = others or mail_messages.activity(words(session, row))
        notify.tell_admins(session, told, but=admin_id)
    return row


def words(session: Session, row: Activity) -> str:
    """How one reads."""
    return _words(row, _usernames(session, (row.by_admin_id, row.admin_id)))


def recent(session: Session, *, unseen_by: int | None = None) -> list[Shown]:
    """The newest, at most SHOWN. With `unseen_by`, also every older one
    that administrator has not seen, however many, so marking what is
    shown seen hides none of them unshown."""
    query = select(Activity).order_by(Activity.id.desc())
    rows = list(session.scalars(query.limit(SHOWN)))
    if unseen_by is not None and len(rows) == SHOWN:
        rows += session.scalars(
            query.where(Activity.id < rows[-1].id, Activity.id > _seen(unseen_by))
        )
    return _shown(session, rows)


def unseen_changes(session: Session, admin_id: int) -> list[Shown]:
    """Every change `unseen` counts, newest first, for the home page's
    "Since you last looked" (Ali, 2026-11-30, New York time)."""
    query = select(Activity).where(_unseen(admin_id)).order_by(Activity.id.desc())
    return _shown(session, list(session.scalars(query)))


def unseen(session: Session, admin_id: int) -> int:
    """How many changes others made since `admin_id` last opened the
    administrators page, or since they were invited (mark_seen)."""
    counted = select(func.count()).select_from(Activity).where(_unseen(admin_id))
    return session.scalar(counted) or 0


def _unseen(admin_id: int) -> ColumnElement[bool]:
    """A change others made that `admin_id` has not been shown."""
    return and_(
        Activity.id > _seen(admin_id),
        Activity.by_admin_id.is_distinct_from(admin_id),
    )


def _shown(session: Session, rows: Sequence[Activity]) -> list[Shown]:
    names = _usernames(
        session, (i for row in rows for i in (row.by_admin_id, row.admin_id))
    )
    return [Shown(row.id, row.at, _words(row, names)) for row in rows]


def _seen(admin_id: int) -> ColumnElement[int]:
    """The newest change `admin_id` has been shown (mark_seen); 0 for none."""
    seen = (
        select(ActivitySeen.activity_id)
        .where(ActivitySeen.id == admin_id)
        .scalar_subquery()
    )
    return func.coalesce(seen, 0)


def mark_seen(session: Session, admin_id: int, up_to: int) -> None:
    """`admin_id` has been shown every change up to `up_to`: the newest on
    the administrators page as it was read, or their own invite, before
    which nothing is news to them. So one committed after the page was read
    stays counted. In one statement, and never back to an older one, so
    two pages opened at once leave the newer
    (tests/across/test_requests_at_once.py); it writes nothing when it would
    not move. Ids are handed out as changes begin, not as they commit, so
    one begun before and committed after a newer one the page showed is
    counted as seen without having been shown: rare, as it needs two
    changes to administrators at once."""
    made = insert(ActivitySeen).values(id=admin_id, activity_id=up_to)
    session.execute(
        made.on_conflict_do_update(
            index_elements=[ActivitySeen.id],
            set_={"activity_id": made.excluded.activity_id},
            where=ActivitySeen.activity_id < made.excluded.activity_id,
        )
    )
    log.debug("activity seen", admin_id=admin_id, activity_id=up_to)


def _usernames(session: Session, ids: Iterable[int | None]) -> dict[int, str]:
    wanted = {i for i in ids if i is not None}
    return values_by(session, Admin.id, Admin.username, wanted)


def _words(row: Activity, names: Mapping[int, str]) -> str:
    by = str(OPERATOR) if row.by_admin_id is None else names[row.by_admin_id]
    admin = names[row.admin_id] if row.admin_id is not None else ""
    if row.changes:
        changed = [
            say(*row.changes[name])
            for name, say in SETTING_WORDS.items()
            if name in row.changes
        ]
        # Translators: %(changes)s lists what changed, such as "TOTP from
        # required to optional and sessions from 7 days to 14 days".
        return gettext(
            "%(by)s changed the sign-in settings: %(changes)s",
            by=by,
            changes=joined(changed),
        )
    return WORDS[row.kind](by, admin)
