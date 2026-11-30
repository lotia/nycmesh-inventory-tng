"""Logging, set up the same way wherever a process starts (docs/decisions/0005).

`configure_logging()` takes over the root logger, so only the places a process
starts call it: the run command, the server factory and `migrations/env.py`.
`create_app()` never does, because tests build apps there and rely on
pytest's `caplog` (docs/decisions/0007).
"""

import logging.config
import os
import sys
from typing import Final

import structlog
from structlog.typing import EventDict, Processor
from uvicorn.logging import TRACE_LOG_LEVEL

from inventory_tng.core import request_logging
from inventory_tng.core.masking import Masker
from inventory_tng.core.settings import TRACE, Settings
from inventory_tng.core.uvicorn_lines import ACCESS, ASGI, ERROR, gate

log = structlog.get_logger(__name__)

# Loggers that are too chatty at the overall level. LOG_LEVELS overrides them.
QUIET: Final = {"sqlalchemy.engine": "WARNING"}

# uvicorn's loggers, which it sets up itself when started any other way than
# `python -m inventory_tng` (bare `uvicorn`): taken back here, in every
# process that loads the app, so their lines reach our handler. dictConfig
# drops their own handlers. NOTSET follows LOG_LEVEL; LOG_LEVELS overrides it.
# The access, ASGI and TRACE lines pass only while redaction is off
# (uvicorn_lines).
UVICORN: Final = ("uvicorn", ERROR, ACCESS, ASGI)


def add_process(_logger: object, _method: str, event: EventDict) -> EventDict:
    """The process id, to tell workers apart."""
    event["process"] = os.getpid()
    return event


# Applied to our lines and to the standard library's alike, followed by the
# masker; ADDED_FIELDS are the fields they add.
SHARED: Final[list[Processor]] = [
    structlog.contextvars.merge_contextvars,
    request_logging.merge_request_fields,
    structlog.stdlib.add_log_level,
    structlog.stdlib.add_logger_name,
    structlog.processors.TimeStamper(fmt="iso", utc=True),
    add_process,
]
ADDED_FIELDS: Final = frozenset({"level", "logger", "timestamp", "process"})


def configure_structlog(masker: Masker | None = None) -> None:
    """Send structlog's lines through the standard library's logging. Safe to
    call anywhere, tests included: it touches no handlers. Loggers are not
    cached, so a reconfiguration, or capture_logs() in a test, reaches loggers
    already in use. Without a masker, everything is masked."""
    structlog.configure(
        processors=[
            # Lines below the level are dropped before any work is done on them.
            structlog.stdlib.filter_by_level,
            *SHARED,
            masker or Masker(),
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )


def configure_logging(settings: Settings) -> Masker:
    """Make every logger in the process write one format to stdout. Takes all
    the settings, not only the logging ones, because what is masked depends on
    APP_ENV. Returns the masker, for the OTLP bridge to mask the same way."""
    config = settings.logging
    masker = Masker.from_settings(settings)
    renderer: Processor
    if config.format == "json":
        # Tracebacks as plain text: structured ones carry local variables,
        # which can hold personal data.
        renderer = structlog.processors.JSONRenderer()
        pre: list[Processor] = [
            structlog.processors.ExceptionRenderer(masker.format_exception)
        ]
    else:
        # Colour only on a terminal, so `compose logs > file` stays plain.
        renderer = structlog.dev.ConsoleRenderer(
            colors=sys.stdout.isatty(), exception_formatter=masker.write_exception
        )
        pre = []
    loggers: dict[str, dict[str, object]] = {
        name: {"level": level}
        for name, level in {
            **dict.fromkeys(UVICORN, "NOTSET"),
            **QUIET,
            **config.levels,
        }.items()
    }
    for name in UVICORN:
        loggers[name]["propagate"] = True
    # uvicorn's access line repeats our request line. Unless LOG_LEVELS names
    # it, it has no handler and does not propagate, so its hasHandlers() is
    # False, which is how uvicorn decides not to build it at all, however
    # uvicorn was started.
    loggers[ACCESS]["propagate"] = ACCESS in config.levels
    # Before the access log propagates, so no line passes ungated.
    gate(masker, client_address=config.client_address)
    # LOG_LEVELS may name uvicorn's TRACE, which dictConfig looks up by name.
    logging.addLevelName(TRACE_LOG_LEVEL, TRACE)
    logging.config.dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,
            "formatters": {
                "structlog": {
                    "()": structlog.stdlib.ProcessorFormatter,
                    "foreign_pre_chain": [*SHARED, masker],
                    "processors": [
                        structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                        *pre,
                        renderer,
                    ],
                }
            },
            "handlers": {
                "stdout": {
                    "class": "logging.StreamHandler",
                    "formatter": "structlog",
                    "stream": "ext://sys.stdout",
                }
            },
            "root": {"handlers": ["stdout"], "level": config.level},
            "loggers": loggers,
        }
    )
    configure_structlog(masker)
    if config.unmask_secrets:
        log.warning("secrets are not masked", log_unmasked=True)
    if ACCESS in config.levels and masker.redact:
        log.info("uvicorn's access line is written only while redaction is off")
    if logging.getLogger(ERROR).getEffectiveLevel() <= TRACE_LOG_LEVEL:
        # uvicorn adds its message logger once, as it loads the app, if
        # uvicorn.error is at TRACE then; the window closing drops its lines
        # but does not take it out.
        log.warning(
            "LOG_LEVELS sets TRACE: every ASGI message builds a log record "
            "until the next restart, even after LOG_REDACTION_OFF_UNTIL; "
            "remove the setting after the window",
            trace_loggers=sorted(k for k, v in config.levels.items() if v == TRACE),
        )
    return masker
