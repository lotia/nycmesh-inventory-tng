"""What a database error means: a rule broken, a row gone, or the database
unable to answer just now, which is a 503. A change a rule refused is
logged and counted here, once, whichever page made it (_attempted)."""

from collections.abc import Callable
from dataclasses import dataclass
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, Final, Literal, Unpack, cast

import structlog
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from opentelemetry import metrics
from sqlalchemy import exc
from sqlalchemy.orm import Session

from inventory_tng.core.api_schemas import ApiReply
from inventory_tng.core.db.rule_names import UNIQUE, RuleName
from inventory_tng.core.metrics.at_once import at_once
from inventory_tng.core.refusals import Fields, refusals

if TYPE_CHECKING:  # sessions.py imports this module.
    from inventory_tng.core.db.sessions import PoolName

log = structlog.get_logger(__name__)


class PoolTimeoutError(exc.TimeoutError):
    """No connection from one of the app's pools, or no place for a
    request's session, within sessions.Database.timeout: which
    (pool_timeouts)."""

    def __init__(self, pool: PoolName) -> None:
        super().__init__(f"no connection from the {pool} pool in time")
        self.pool = pool


class NoSessionError(PoolTimeoutError):
    """No place for the request's session within
    sessions.Database.timeout."""

    def __init__(self) -> None:
        super().__init__("requests")


class RuleBroken(Exception):  # noqa: N818 - a refusal the person is told about
    """A change the app's rules refuse (the catalogue's, the ledger's, the
    site settings'), by the rule's name, a rule_names.py RuleName,
    which web.forms.RULES puts into words. Raised before
    anything is written."""

    def __init__(self, rule: RuleName) -> None:
        super().__init__(rule)
        self.rule = rule


class Stale(RuleBroken):
    """changed_since_shown, raised by locking.unchanged(), which logs it
    and counts it by table (inventory.edits.stale): not counted again as a
    rule refused (rule_refused)."""

    def __init__(self) -> None:
        super().__init__("changed_since_shown")


class Gone(Exception):  # noqa: N818 - an outcome answered as not found
    """The row a change is for is no longer as the page found it, such as
    retired or deleted meanwhile by another request: there is nothing here
    to change, and a page answers not found (pages.ErrorPages)."""


def enforce(broken: RuleName | None, *, when: bool = True) -> None:
    """Raise RuleBroken for `broken`, a rule's name, if `when`: as a rule
    function returns it, or named for a rule of one condition, as in
    enforce("category_has_items", when=has_items)."""
    if broken is not None and when:
        log.debug("rule broken", rule=broken)
        raise RuleBroken(broken)


@dataclass(frozen=True)
class Broken:
    """The rule a change broke, by the name attempt() gives it, and the
    unique index, if it broke one and the database said which."""

    rule: RuleName
    index: str | None = None


@refusals(
    log,
    metrics.get_meter(__name__).create_counter(
        "inventory.changes.refused",
        unit="{change}",
        description="Changes a rule refused, nothing written, by the rule: a "
        "domain function's, a check constraint's, or unique for a unique "
        "index. A form shown before its row changed is counted by "
        "inventory.edits.stale instead",
    ),
)
def rule_refused(event: str, *, rule: RuleName, **fields: Unpack[Fields]) -> None: ...


def _attempted[T](
    session: Session, change: Callable[[], T], ids: dict[str, int]
) -> tuple[T | None, Broken | None]:
    """attempt(), saying the unique index broken too. A rule refusing the
    change is logged, with `ids`, and counted (rule_refused) here, the one
    place every page's change passes, so each is counted once, by the
    rule's name (Ali, 2026-11-27, inventory-tng-v8sq)."""
    try:
        with session.begin_nested():
            done = change()
            session.flush()
    except BaseException as error:
        broken = _broken(error)
        if broken is None:
            # Such as Gone, or any other failure: raised.
            raise
        if not isinstance(error, Stale):
            named: Fields = {"index": broken.index} if broken.index else {}
            rule_refused("change refused by a rule", rule=broken.rule, **named, **ids)
        return None, broken
    return done, None


def _broken(error: BaseException) -> Broken | None:
    """The rule `error` says a change broke, if it says one."""
    if isinstance(error, RuleBroken):
        return Broken(error.rule)
    if isinstance(error, exc.IntegrityError):
        sqlstate = getattr(error.orig, "sqlstate", None)
        constraint = describe_error(error).get("constraint")
        if sqlstate == UNIQUE_VIOLATION:
            return Broken(UNIQUE, constraint)
        if sqlstate == CHECK_VIOLATION and constraint:
            # Named by the database, so only known as the app runs: one not
            # in RuleName is counted as unlisted (rule_refused), and has no
            # words in web.forms.RULES.
            return Broken(cast(RuleName, constraint))
    return None


def attempt[T](
    session: Session, change: Callable[[], T], **ids: int
) -> tuple[T | None, RuleName | None]:
    """Run `change` in a savepoint, with nothing of it kept if it breaks a
    rule: what it returned, and None; or None, and "unique" if it broke a
    unique index (as each table's index compares, such as an item's name
    ignoring case, spaces and punctuation, retired items' too), the name of
    the check constraint it broke, or the rule a domain function refused it
    by (RuleBroken), so a page can say why in its own words. Any other
    failure is raised. Locks taken in `change` go with the savepoint,
    however it failed (locking._savepoint_locks_released). A refusal
    is logged with `ids`, those of the rows the change is for."""
    done, broken = _attempted(session, change, ids)
    return done, broken.rule if broken else None


def refusal_naming_index[T](
    session: Session, change: Callable[[], T], *expected: RuleName, **ids: int
) -> tuple[T | None, Broken | None]:
    """refusal(), saying which unique index a "unique" refusal broke, for a
    page whose words differ by index."""
    done, broken = _attempted(session, change, ids)
    if broken is not None and broken.rule not in expected:
        raise ValueError(f"refused by {broken.rule}, not {', '.join(expected)}")
    return done, broken


def refusal[T](
    session: Session, change: Callable[[], T], *expected: RuleName, **ids: int
) -> tuple[T | None, RuleName | None]:
    """attempt(), for a change only the `expected` rules may refuse. Any
    other rule broken is a bug, and raised."""
    done, broken = refusal_naming_index(session, change, *expected, **ids)
    return done, broken.rule if broken else None


def unique(session: Session, change: Callable[[], object], **ids: int) -> bool:
    """attempt(), for a change only a unique index can refuse: False if it
    did."""
    return refusal(session, change, UNIQUE, **ids)[1] is None


UNIQUE_VIOLATION: Final = "23505"
CHECK_VIOLATION: Final = "23514"


def describe_error(error: exc.SQLAlchemyError) -> dict[str, str]:
    """What may be logged about a database error. Never its message:
    PostgreSQL's text can quote values, as a unique violation names the
    duplicate."""
    orig = getattr(error, "orig", None)
    fields = {"error": type(orig or error).__name__}
    if sqlstate := getattr(orig, "sqlstate", None):
        fields["sqlstate"] = sqlstate
    if constraint := getattr(getattr(orig, "diag", None), "constraint_name", None):
        fields["constraint"] = constraint
    return fields


LOCK_NOT_AVAILABLE: Final = "55P03"  # A lock waited for longer than LOCK_TIMEOUT.

# OperationalErrors that trying again can cure. Any other is a bug, and
# stays a 500: retrying it forever would hide it.
RETRYABLE_SQLSTATES: Final = (
    "08",  # The connection failed or was lost.
    "40001",  # Serialization failure.
    "40P01",  # Deadlock.
    LOCK_NOT_AVAILABLE,
    "53300",  # Too many connections.
    "57014",  # A statement timed out.
    "57P01",  # The server is shutting down...
    "57P02",
    "57P03",  # ...or is not accepting connections yet.
)


class UnavailableReply(ApiReply):
    reason: Literal["database_unavailable"]


# Declared for every route, since any of them can meet it (app.py).
UNAVAILABLE: Final[dict[int | str, dict[str, Any]]] = {
    HTTPStatus.SERVICE_UNAVAILABLE: {
        "model": UnavailableReply,
        "description": "The database cannot answer; try again",
    }
}


pool_timeouts = at_once(
    "failure",
    metrics.get_meter(__name__).create_counter(
        "db.client.connection.timeouts",
        unit="{timeout}",
        description="Requests that found no free connection in time, by pool",
    ),
)


def install(app: FastAPI) -> None:
    """A database the app cannot reach, or that cannot answer just now, is a
    503 on any route, so a client such as the scan page's outbox knows to try
    again."""

    @app.exception_handler(exc.OperationalError)
    @app.exception_handler(exc.TimeoutError)
    def unavailable(_request: Request, error: exc.SQLAlchemyError) -> JSONResponse:
        sqlstate = getattr(getattr(error, "orig", None), "sqlstate", None)
        # No sqlstate: the server never answered, as when it is down.
        if sqlstate and not sqlstate.startswith(RETRYABLE_SQLSTATES):
            raise error
        if isinstance(error, exc.TimeoutError):
            # Too many requests at once for the request pool (NoSessionError),
            # or the limits pool busy. The request pool's own connections are
            # never waited for, as no more requests hold one than it has;
            # the side pool's last seen is skipped
            # (sessions.record_last_seen).
            pool = error.pool if isinstance(error, PoolTimeoutError) else "side"
            pool_timeouts.add(1, {"db.client.connection.pool.name": pool})
        log.warning("database unavailable", **describe_error(error))
        body = UnavailableReply(reason="database_unavailable")
        return JSONResponse(
            body.model_dump(), status_code=HTTPStatus.SERVICE_UNAVAILABLE
        )
