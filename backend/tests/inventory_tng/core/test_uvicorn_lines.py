"""uvicorn's access and ASGI lines, let out only while log redaction is off
(core/uvicorn_lines.py)."""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Final, cast

import pytest
import uvicorn
from starlette.types import ASGIApp
from uvicorn.logging import TRACE_LOG_LEVEL
from uvicorn.middleware.message_logger import MessageLoggerMiddleware

from inventory_tng.core.logs import configure_logging
from inventory_tng.core.masking import MASK, Masker, mask_query
from inventory_tng.core.settings import Redaction
from inventory_tng.core.uvicorn_lines import ACCESS, ASGI, ERROR, GATED, gate

from helpers.settings import settings, window

NOW: Final = datetime(2026, 11, 29, 12, tzinfo=UTC)
QUERY: Final = "/admin/password?token=supersecret"
MASKED_QUERY: Final = f"/admin/password?{mask_query('token=supersecret')}"


def open_window(*, client_address: bool = True, secrets: bool = True) -> list[datetime]:
    """Logging set up inside the window, the access log asked for. Returns
    the gate's clock, at NOW in a window that ends an hour later; stdout's
    formatter keeps the real clock, inside a real window. Called in the test,
    not a fixture, so the handler writes to the test's capsys."""
    until = window()
    configure_logging(
        settings(
            LOG_FORMAT="json",
            LOG_LEVELS="uvicorn.access=INFO",
            LOG_REDACTION_OFF_UNTIL=until,
        )
    )
    logging.getLogger(ASGI).setLevel(TRACE_LOG_LEVEL)
    now = [NOW]
    gate(
        Masker(
            redaction=Redaction(off_until=NOW + timedelta(hours=1)),
            secrets=secrets,
            now=lambda: now[0],
        ),
        client_address=client_address,
    )
    return now


def lines(capsys: pytest.CaptureFixture[str]) -> list[dict[str, object]]:
    out = capsys.readouterr().out.splitlines()
    return [
        line
        for line in map(json.loads, out)
        if line["logger"] in (ACCESS, ASGI) or line["level"] == "trace"
    ]


def access_line() -> None:
    logging.getLogger(ACCESS).info(
        '%s - "%s %s HTTP/%s" %d', "203.0.113.9:4000", "GET", QUERY, "1.1", 200
    )


def asgi_line(headers: object) -> None:
    """As uvicorn's MessageLoggerMiddleware logs a message it sends."""
    logging.getLogger(ASGI).log(
        TRACE_LOG_LEVEL,
        "%s [%d] Send %s",
        "203.0.113.9:4000 - ASGI",
        1,
        {"type": "http.response.start", "status": 200, "headers": headers},
    )


def test_inside_the_window_lines_pass_with_secrets_masked(
    capsys: pytest.CaptureFixture[str],
) -> None:
    open_window()
    access_line()
    asgi_line([(b"content-type", b"text/html")])
    access, asgi = lines(capsys)
    assert MASKED_QUERY in str(access["event"])
    assert "supersecret" not in str(access["event"])
    assert "203.0.113.9" in str(access["event"])
    assert "text/html" in str(asgi["event"])
    assert access["redaction"] == asgi["redaction"] == "off"


def test_with_secrets_unmasked_the_token_is_whole(
    capsys: pytest.CaptureFixture[str],
) -> None:
    open_window(secrets=False)
    access_line()
    asgi_line([(b"cookie", b"session=s3cret")])
    access, asgi = lines(capsys)
    assert QUERY in str(access["event"])
    assert "session=s3cret" in str(asgi["event"])


def test_they_stop_by_themselves_when_the_window_ends(
    capsys: pytest.CaptureFixture[str],
) -> None:
    clock = open_window()
    clock[0] = NOW + timedelta(hours=1)
    access_line()
    asgi_line([])
    assert lines(capsys) == []


def test_while_redacting_nothing_passes(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging(settings(LOG_FORMAT="json", LOG_LEVELS="uvicorn.access=INFO"))
    logging.getLogger(ASGI).setLevel(TRACE_LOG_LEVEL)
    capsys.readouterr()  # The line saying it is written only unredacted.
    access_line()
    asgi_line([])
    assert capsys.readouterr() == ("", "")


def test_cookie_and_authorization_values_stay_masked(
    capsys: pytest.CaptureFixture[str],
) -> None:
    open_window()
    asgi_line(
        [
            (b"cookie", b"session=s3cret; handle=h4ndle"),
            (
                b"set-cookie",
                b"session=s3cret; HttpOnly; Secure; SameSite=lax; Path=/; Max-Age=60",
            ),
            (b"authorization", b"Bearer t0ken"),
            (b"content-type", b"text/html"),
        ]
    )
    (line,) = lines(capsys)
    event = str(line["event"])
    for secret in ("s3cret", "h4ndle", "t0ken"):
        assert secret not in event
    assert f"(b'cookie', b'session={MASK}; handle={MASK}')" in event
    assert (
        f"(b'set-cookie', b'session={MASK}; HttpOnly; Secure; SameSite=lax; "
        "Path=/; Max-Age=60')"
    ) in event
    assert f"(b'authorization', b'{MASK}')" in event
    assert "(b'content-type', b'text/html')" in event


def test_one_gate_however_often_logging_is_set_up() -> None:
    open_window()
    configure_logging(settings())
    for name in GATED:
        assert len(logging.getLogger(name).filters) == 1


@pytest.mark.parametrize(
    "headers",
    [
        ((b"cookie", b"session=s3cret"),),
        [("cookie", "session=s3cret")],
        [(b"cookie", b"session=s3cret", b"extra")],
        iter([(b"cookie", b"session=s3cret")]),
    ],
    ids=["tuple", "text", "triple", "iterator"],
)
def test_headers_of_another_shape_are_masked_whole_without_raising(
    headers: object, capsys: pytest.CaptureFixture[str]
) -> None:
    open_window()
    asgi_line(headers)
    (line,) = lines(capsys)
    assert "s3cret" not in str(line["event"])


def test_tuple_headers_are_masked_pair_by_pair(
    capsys: pytest.CaptureFixture[str],
) -> None:
    open_window()
    asgi_line(((b"cookie", b"session=s3cret"), (b"content-type", b"text/html")))
    (line,) = lines(capsys)
    assert f"(b'cookie', b'session={MASK}')" in str(line["event"])
    assert "(b'content-type', b'text/html')" in str(line["event"])


def test_without_client_addresses_the_client_is_masked(
    capsys: pytest.CaptureFixture[str],
) -> None:
    open_window(client_address=False)
    access_line()
    logging.getLogger(ASGI).log(
        TRACE_LOG_LEVEL,
        "%s [%d] Started scope=%s",
        "203.0.113.9:4000 - ASGI",
        1,
        {"type": "http", "client": ("203.0.113.9", 4000), "path": "/x"},
    )
    access, asgi = lines(capsys)
    assert access["event"] == f'{MASK} - "GET {MASKED_QUERY} HTTP/1.1" 200'
    assert str(asgi["event"]).startswith(f"{MASK} - ASGI [1] Started scope=")
    assert "203.0.113.9" not in str(asgi["event"])


def test_lines_with_no_client_or_no_arguments_pass_as_they_are(
    capsys: pytest.CaptureFixture[str],
) -> None:
    open_window(client_address=False, secrets=False)
    asgi = logging.getLogger(ASGI)
    asgi.log(TRACE_LOG_LEVEL, "%s [%d] Completed", "ASGI", 1)
    asgi.log(TRACE_LOG_LEVEL, "no arguments")
    asgi_line([(b"cookie", b"session=s3cret")])
    completed, plain, sent = lines(capsys)
    assert completed["event"] == "ASGI [1] Completed"
    assert plain["event"] == "no arguments"
    assert "session=s3cret" in str(sent["event"])
    assert "203.0.113.9" not in str(sent["event"])


def connection_lines() -> None:
    """As uvicorn's HTTP protocols log a connection, and a line of its own."""
    error = logging.getLogger(ERROR)
    error.log(TRACE_LOG_LEVEL, "%sHTTP connection made", "203.0.113.9:4000 - ")
    error.info("Application startup complete.")


def test_uvicorn_errors_trace_lines_are_gated_and_its_others_are_not(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging(settings(LOG_FORMAT="json", LOG_LEVELS="uvicorn=TRACE"))
    capsys.readouterr()  # The TRACE warning.
    connection_lines()
    (line,) = map(json.loads, capsys.readouterr().out.splitlines())
    assert line["event"] == "Application startup complete."


def test_inside_the_window_uvicorn_errors_trace_lines_pass(
    capsys: pytest.CaptureFixture[str],
) -> None:
    open_window()
    logging.getLogger(ERROR).setLevel(TRACE_LOG_LEVEL)
    connection_lines()
    (trace,) = lines(capsys)
    assert trace["event"] == "203.0.113.9:4000 - HTTP connection made"
    assert trace["redaction"] == "off"


def test_without_client_addresses_a_trace_lines_client_is_masked(
    capsys: pytest.CaptureFixture[str],
) -> None:
    open_window(client_address=False)
    logging.getLogger(ERROR).setLevel(TRACE_LOG_LEVEL)
    connection_lines()
    (trace,) = lines(capsys)
    assert trace["event"] == f"{MASK} - HTTP connection made"


def test_trace_warns_that_it_lasts_until_the_next_restart(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging(settings(LOG_FORMAT="json", LOG_LEVELS="uvicorn=TRACE"))
    (line,) = map(json.loads, capsys.readouterr().out.splitlines())
    assert line["level"] == "warning"
    assert "until the next restart" in line["event"]
    assert line["trace_loggers"] == ["uvicorn"]


@pytest.mark.parametrize(
    "levels", ["uvicorn=DEBUG", "uvicorn.asgi=TRACE", "sqlalchemy.engine=TRACE"]
)
def test_no_message_logger_no_warning(
    levels: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """uvicorn adds its message logger only if uvicorn.error is at TRACE."""
    configure_logging(settings(LOG_FORMAT="json", LOG_LEVELS=levels))
    assert capsys.readouterr() == ("", "")


def test_asked_for_while_redacting_the_access_line_says_so(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging(settings(LOG_FORMAT="json", LOG_LEVELS="uvicorn.access=INFO"))
    (line,) = map(json.loads, capsys.readouterr().out.splitlines())
    assert line["event"] == (
        "uvicorn's access line is written only while redaction is off"
    )


async def plain_app(
    _scope: object, _receive: object, send: Callable[[object], Awaitable[None]]
) -> None:
    await send({"type": "http.response.start", "status": 204, "headers": []})
    await send({"type": "http.response.body", "body": b""})


def message_logged_request(**environ: str) -> None:
    """Logging set up as each worker's create_server() does, then uvicorn
    loading an app (adding its message logger at TRACE) and one request
    through it."""
    configure_logging(
        settings(LOG_FORMAT="json", LOG_LEVELS="uvicorn=TRACE", **environ)
    )
    config = uvicorn.Config(plain_app, log_config=None, proxy_headers=False)
    config.load()
    assert isinstance(config.loaded_app, MessageLoggerMiddleware)
    scope = {
        "type": "http",
        "client": ("203.0.113.9", 4000),
        "path": "/x",
        "query_string": b"token=supersecret",
        "headers": [(b"cookie", b"session=s3cret")],
    }

    async def receive() -> dict[str, object]:
        return {"type": "http.request", "body": b""}

    async def send(_message: object) -> None:
        pass

    app = cast("ASGIApp", config.loaded_app)
    asyncio.run(app(scope, receive, send))


def test_uvicorns_message_logger_writes_nothing_outside_the_window(
    capsys: pytest.CaptureFixture[str],
) -> None:
    message_logged_request()
    out = capsys.readouterr().out
    assert [json.loads(line)["level"] for line in out.splitlines()] == ["warning"]
    assert "supersecret" not in out


def test_uvicorns_message_logger_writes_inside_the_window(
    capsys: pytest.CaptureFixture[str],
) -> None:
    until = window()
    message_logged_request(LOG_REDACTION_OFF_UNTIL=until)
    asgi = [line for line in lines(capsys) if line["logger"] == ASGI]
    steps = [str(line["event"]).split("] ")[1].split()[0] for line in asgi]
    assert steps == ["Started", "Send", "Send", "Completed"]
    assert all(line["redaction"] == "off" for line in asgi)
    assert mask_query("token=supersecret") in str(asgi[0]["event"])
    events = "".join(str(line["event"]) for line in asgi)
    assert "supersecret" not in events
    assert "s3cret" not in events
