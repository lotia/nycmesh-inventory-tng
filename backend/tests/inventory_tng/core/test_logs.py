import json
import logging
import os
from collections.abc import Callable
from typing import Final

import pytest
import structlog
import uvicorn

from inventory_tng.core.logs import ACCESS, UVICORN, configure_logging
from inventory_tng.core.settings import LogConfig, SettingsError

from helpers.settings import settings


def configure(**environ: str) -> None:
    configure_logging(settings(**environ))


def test_defaults_to_colour_at_info() -> None:
    assert LogConfig.from_environ({}) == LogConfig("INFO", {}, "console")


def test_reads_level_levels_and_format() -> None:
    config = LogConfig.from_environ(
        {
            "LOG_LEVEL": "debug",
            "LOG_LEVELS": "sqlalchemy.engine=INFO, uvicorn = warning",
            "LOG_FORMAT": "JSON",
        }
    )
    assert config == LogConfig(
        "DEBUG", {"sqlalchemy.engine": "INFO", "uvicorn": "WARNING"}, "json"
    )


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("LOG_LEVEL", "LOUD"),
        ("LOG_FORMAT", "pretty"),
        ("LOG_LEVELS", "sqlalchemy.engine"),
        ("LOG_LEVELS", "=INFO"),
        ("LOG_LEVELS", "uvicorn=LOUD"),
    ],
)
def test_refuses_unusable_settings(name: str, value: str) -> None:
    with pytest.raises(SettingsError, match=name):
        LogConfig.from_environ({name: value})


def test_json_puts_our_lines_and_the_libraries_in_one_shape(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure(LOG_FORMAT="json")
    volunteer_id = 7
    structlog.get_logger("inventory_tng.test").info("ours", volunteer_id=volunteer_id)
    logging.getLogger("uvicorn.error").info("theirs")

    ours, theirs = (json.loads(line) for line in capsys.readouterr().out.splitlines())
    assert ours["event"] == "ours"
    assert ours["volunteer_id"] == volunteer_id
    assert theirs["event"] == "theirs"
    for line in (ours, theirs):
        assert {"level", "logger", "timestamp"} <= line.keys()


def test_console_is_not_json(capsys: pytest.CaptureFixture[str]) -> None:
    configure()
    structlog.get_logger("inventory_tng.test").info("hello")
    out = capsys.readouterr().out
    assert "hello" in out
    with pytest.raises(json.JSONDecodeError):
        json.loads(out)


def test_levels_reach_every_logger_and_sql_is_quiet_unless_asked(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure(LOG_LEVEL="WARNING", LOG_FORMAT="json")
    structlog.get_logger("inventory_tng.test").info("dropped")
    logging.getLogger("uvicorn.error").info("dropped too")
    assert capsys.readouterr().out == ""
    assert logging.getLogger("sqlalchemy.engine").level == logging.WARNING

    configure(LOG_LEVELS="sqlalchemy.engine=INFO,uvicorn=DEBUG", LOG_FORMAT="json")
    assert logging.getLogger("sqlalchemy.engine").level == logging.INFO
    logging.getLogger("uvicorn.error").debug("shown")
    assert json.loads(capsys.readouterr().out)["event"] == "shown"


def test_json_tracebacks_are_text(capsys: pytest.CaptureFixture[str]) -> None:
    configure(LOG_FORMAT="json")
    try:
        raise ValueError("boom")
    except ValueError:
        structlog.get_logger("inventory_tng.test").exception("failed")
    line = json.loads(capsys.readouterr().out)
    assert isinstance(line["exception"], str)
    assert "ValueError: boom" in line["exception"]


def test_no_colour_codes_when_not_a_terminal(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure()
    structlog.get_logger("inventory_tng.test").info("plain")
    assert "\x1b[" not in capsys.readouterr().out


def test_every_line_names_its_process(capsys: pytest.CaptureFixture[str]) -> None:
    configure(LOG_FORMAT="json")
    logging.getLogger("some.library").warning("which process?")
    assert json.loads(capsys.readouterr().out)["process"] == os.getpid()


APP: Final = "inventory_tng.server:create_server"


def started_by_main() -> None:
    """Logging as `python -m inventory_tng` leaves it before loading the app:
    main's setup, then uvicorn's Config with log_config=None and
    access_log=False."""
    configure(LOG_FORMAT="json")
    uvicorn.Config(APP, factory=True, log_config=None, access_log=False)


def started_by_uvicorn() -> None:
    """Logging as bare `uvicorn` leaves it before loading the app: its
    LOGGING_CONFIG, with uvicorn's own handlers and its access log on."""
    uvicorn.Config(APP, factory=True)


def started_propagating() -> None:
    """Logging as uvicorn.run(log_config=None) from code leaves it: uvicorn's
    access logger untouched, propagating to the root's handler."""
    uvicorn.Config(APP, factory=True, log_config=None)
    logging.getLogger(ACCESS).propagate = True


def access_line() -> None:
    """As uvicorn writes its access line, with the path's query string."""
    logging.getLogger(ACCESS).info(
        '%s - "%s %s HTTP/%s" %d',
        "203.0.113.9:4000",
        "GET",
        "/nope?token=supersecret",
        "1.1",
        404,
    )


def test_uvicorns_loggers_are_taken_back(capsys: pytest.CaptureFixture[str]) -> None:
    started_by_uvicorn()
    configure(LOG_FORMAT="json")
    for name in UVICORN:
        logging.getLogger(name).warning("from %s", name)

    out, err = capsys.readouterr()
    assert err == ""
    lines = [json.loads(line) for line in out.splitlines()]
    assert [(line["logger"], line["event"]) for line in lines] == [
        (name, f"from {name}") for name in UVICORN
    ]


@pytest.mark.parametrize("levels", ["", "uvicorn=INFO", "uvicorn.access=INFO"])
@pytest.mark.parametrize(
    "start", [started_by_main, started_by_uvicorn, started_propagating]
)
def test_the_access_log_stays_off(
    start: Callable[[], None], levels: str, capsys: pytest.CaptureFixture[str]
) -> None:
    start()
    # As each worker's create_server() does.
    configure(LOG_LEVELS=levels, LOG_FORMAT="json")
    # uvicorn's HTTP protocols write access lines only if this is true.
    assert not logging.getLogger(ACCESS).hasHandlers()
    access_line()

    out, err = capsys.readouterr()
    assert err == ""
    ignored = "LOG_LEVELS for uvicorn.access is ignored: its access log stays off"
    expected = [("warning", ignored)] if ACCESS in levels else []
    lines = [json.loads(line) for line in out.splitlines()]
    assert [(line["level"], line["event"]) for line in lines] == expected


def test_uvicorns_levels_follow_ours(capsys: pytest.CaptureFixture[str]) -> None:
    started_by_uvicorn()
    configure(LOG_LEVEL="WARNING", LOG_FORMAT="json")
    logging.getLogger("uvicorn.error").info("dropped")
    assert capsys.readouterr() == ("", "")

    configure(LOG_LEVELS="uvicorn.error=INFO", LOG_FORMAT="json")
    logging.getLogger("uvicorn.error").info("asked for")
    assert json.loads(capsys.readouterr().out)["event"] == "asked for"
