"""Databases of their own for tests, on the server compose starts: made,
migrated and dropped. Each is named for when it was made, so one left
behind is dropped by a later run. Each belongs to the owner role, which
migrates it; the tests log in as the app's role (DEPLOYMENT.md, Database
roles), made on the server, if missing, by the file compose runs."""

import re
import time
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from typing import Final

import structlog
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine, make_url, text
from sqlalchemy.exc import OperationalError

from devtools.database import OWNER, as_superuser, create, drop, server_url
from inventory_tng.core.db.sessions import LOCK_TIMEOUT, make_engine
from inventory_tng.core.local_env import setting

log = structlog.get_logger(__name__)

PYPROJECT: Final = Path(__file__).parents[2] / "pyproject.toml"

# Compose's superuser, which makes the roles and the databases, on the port
# from the shell, else the repository's .env (CONTRIBUTING.md, Local
# settings), else compose's default.
PORT: Final = setting("INVENTORY_DB_PORT") or "5433"


def superuser_url(database: str) -> str:
    """Compose's superuser's URL for `database`."""
    return server_url(f"postgresql://localhost:{PORT}", database)


# The server's own database, which no checkout's reset can drop.
SERVER_URL: Final = superuser_url("postgres")
# The roles ROLES_SQL makes, each with its own name as its password.
APP: Final = "inventory_app"

TEST_DATABASE: Final = re.compile(r"test_(\d+)_[0-9a-f]{8}")
# Connections each test database takes at most as the roles log in (the
# superuser's not counted): twice the most measured on one, about 21. It
# bounds each database, not a run: a process that leaks connections is
# refused at its own database's limit (refused_connection), long before it
# fills the server (CONTRIBUTING.md, Connections).
TEST_CONNECTION_LIMIT: Final = 42
# The server's max_connections, as a role or the superuser finds it full.
FULL: Final = (
    "the server's max_connections (compose.yaml). Are too many runs, or apps,"
    " using the server at once?"
)
# What PostgreSQL says, by the limit it hit, and the likely cause.
REFUSALS: Final = {
    "too many connections for database": (
        f"its database's CONNECTION LIMIT, {TEST_CONNECTION_LIMIT}"
        " (tests/helpers/databases.py). Is a test in this process, perhaps an"
        " earlier one, holding connections it no longer needs?"
    ),
    "remaining connection slots are reserved": FULL,
    "too many clients already": FULL,
}
LEFT_BEHIND: Final = timedelta(hours=1)
# The advisory lock one sweep holds at a time, on the server's own database,
# so two workers or runs never drop the same database at once (the second
# would wait on the first's DROP past lock_timeout); and how long a sweep
# waits for it.
SWEEP_LOCK: Final = 0x7E57_5EEB
SWEEP_WAIT: Final = timedelta(minutes=1)


class UnreachableError(Exception):
    """The database server does not answer."""


def drop_left_behind(now: float | None = None) -> None:
    """Test databases made over an hour ago that nothing is connected to:
    never one still in use. One sweep at a time (SWEEP_LOCK)."""
    now = time.time() if now is None else now
    with as_superuser(SERVER_URL) as connection:
        # Held until the connection closes, so any other sweep has finished.
        connection.execute(
            text(f"SET lock_timeout = '{SWEEP_WAIT.total_seconds():.0f}s'")
        )
        connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": SWEEP_LOCK})
        connection.execute(text(f"SET lock_timeout = '{LOCK_TIMEOUT}'"))
        idle = connection.scalars(
            text(
                "SELECT datname FROM pg_database WHERE datname LIKE 'test\\_%' "
                "AND datname NOT IN (SELECT datname FROM pg_stat_activity "
                "WHERE datname IS NOT NULL)"
            )
        ).all()
        dropped = []
        for name in idle:
            match = TEST_DATABASE.fullmatch(name)
            if match and now - int(match.group(1)) > LEFT_BEHIND.total_seconds():
                connection.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
                dropped.append(name)
    if dropped:
        log.info("dropped test databases left behind", databases=dropped)


def database_name(at: int) -> str:
    """A test database's name: when it was made (`at`, in seconds), and
    random, so two made in the same second differ."""
    return f"test_{at}_{uuid.uuid4().hex[:8]}"


def as_role(url: str, role: str) -> str:
    """`url`, logging in as `role`, one of the roles ROLES_SQL makes."""
    return (
        make_url(url)
        .set(username=role, password=role)
        .render_as_string(hide_password=False)
    )


def create_database(template: str | None = None) -> str:
    """A database of its own, and the URL the app logs in to it with: empty,
    with no schema, or a copy of the database `template`. The roles are made
    first, if missing (devtools/database.py's ROLES_SQL)."""
    name = database_name(int(time.time()))
    try:
        with as_superuser(SERVER_URL) as connection:
            create(connection, name, limit=TEST_CONNECTION_LIMIT, template=template)
    except OperationalError as error:
        advice = refused_connection(str(error)) or (
            f"Cannot reach PostgreSQL at {make_url(SERVER_URL)}. Start it with "
            f"`mise run start-database`, or run only the tests "
            f"that need none: `uv run pytest -m 'not database'`."
        )
        raise UnreachableError(f"{advice}\n{error}") from error
    log.info("created test database", database=name)
    # Reachable now: sweep up after earlier runs. This one is too new to go.
    drop_left_behind()
    return as_role(superuser_url(name), APP)


def drop_database(url: str) -> None:
    drop(url)
    log.info("dropped test database", database=make_url(url).database)


@contextmanager
def new_database(template: str | None = None) -> Generator[str]:
    """create_database's, dropped afterwards."""
    url = create_database(template)
    try:
        yield url
    finally:
        drop_database(url)


@contextmanager
def migrated_as_owner(url: str) -> Generator[Engine]:
    """An engine on the database at `url` as its owner, which has migrated
    it to the newest; disposed afterwards."""
    engine = make_engine(as_role(url, OWNER))
    try:
        with engine.begin() as connection:
            command.upgrade(alembic_config_for(connection), "head")
        yield engine
    finally:
        engine.dispose()


@contextmanager
def migrated_engine(url: str) -> Generator[Engine]:
    """An engine on the database at `url`, as the app, once migrated;
    disposed afterwards."""
    with migrated_as_owner(url):
        pass
    engine = make_engine(url)
    try:
        yield engine
    finally:
        engine.dispose()


def alembic_config_for(connection: Connection) -> Config:
    config = Config(toml_file=PYPROJECT)
    config.attributes["connection"] = connection
    return config


# What DATABASE_URL and MIGRATION_DATABASE_URL are during the tests, and a
# database out of reach wherever a test wants one: nothing listens on port
# 1, so connecting fails at once.
NO_DATABASE: Final = (
    "postgresql+psycopg://nobody@127.0.0.1:1/use_the_database_url_fixture"
)


def refused_connection(error: str) -> str | None:
    """What to do about `error`, if it is PostgreSQL refusing a connection
    for a limit; else None."""
    for said, limit in REFUSALS.items():
        if said in error:
            return (
                f"PostgreSQL refused a connection: the test reached {limit} "
                "CONTRIBUTING.md, Connections, gives the budget."
            )
    return None
