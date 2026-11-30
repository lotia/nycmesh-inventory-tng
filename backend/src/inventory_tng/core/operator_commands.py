"""What every operator command shares (manage.py lists them;
docs/decisions/0018):
the process is set up as the server sets itself up (docs/decisions/0007),
then the command runs in one transaction, committed if it returns.
"""

import argparse
import asyncio
import sys
from collections.abc import Callable

import structlog
from fastapi import BackgroundTasks
from sqlalchemy.orm import Session

from inventory_tng.core.db.sessions import make_database
from inventory_tng.core.local_env import load_local_env
from inventory_tng.core.logs import configure_logging
from inventory_tng.core.mail import Notifier, SmtpMailer, mail_settings_from_environ
from inventory_tng.core.settings import Settings

log = structlog.get_logger(__name__)


def set_up(*, development_only: bool = False) -> Settings | None:
    """The settings, read and logging configured as the server does
    (docs/decisions/0007); None, said why, for a command only for
    development, outside it."""
    load_local_env()
    settings = Settings.from_environ()
    configure_logging(settings)
    if development_only and not settings.development:
        log.warning("command refused outside development")
        print("Only with APP_ENV=development.", file=sys.stderr)
        return None
    return settings


def run_command(
    run: Callable[[Session, argparse.Namespace], int],
    args: argparse.Namespace,
    *,
    development_only: bool = False,
) -> int:
    settings = set_up(development_only=development_only)
    if settings is None:
        return 1
    database = make_database(settings.database_url)
    try:
        with database.session() as session, session.begin():
            return run(session, args)
    finally:
        database.dispose()


def run_command_telling(
    run: Callable[[Session, argparse.Namespace, Notifier], int],
    args: argparse.Namespace,
) -> int:
    """run_command, for a command that mails administrators, as a route
    does (mail.Notifier): sent once its transaction has committed, as is
    anything else it adds to the Notifier's tasks, such as what to print."""
    tasks = BackgroundTasks()

    def telling(session: Session, args: argparse.Namespace) -> int:
        mail = mail_settings_from_environ()
        return run(session, args, Notifier(SmtpMailer(mail) if mail else None, tasks))

    code = run_command(telling, args)
    if code == 0:
        # What it prints first, such as a link that lasts an hour: mail
        # waits on a provider, which may be down when the operator needs it.
        tasks.tasks.sort(key=lambda task: task.func is not print)
        asyncio.run(tasks())
    return code
