"""Refuses a request body over MAX_BODY_SIZE as it is read, with a 413 the
app's handlers answer (inventory-tng-j01z).

Not FastAPI's max_body_size: it sits outside every middleware and replaces
the app's answer with Starlette's plain text, so RequestLogging logs a
failure and the reply lacks the security headers, request id and error page.
"""

from http import HTTPStatus
from typing import Final, Unpack

import structlog
from opentelemetry import metrics
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from inventory_tng.core.refusals import Fields, refusals

log = structlog.get_logger(__name__)

# Room above the largest body any route takes: a scan batch at its most
# (scan/batch_schemas.py), about 300 KB of JSON.
MAX_BODY_SIZE: Final = 1024 * 1024


@refusals(
    log,
    metrics.get_meter(__name__).create_counter(
        "inventory.request_bodies.refused",
        unit="{request}",
        description="Requests refused as their body was larger than the app takes",
    ),
)
def refused(event: str, **fields: Unpack[Fields]) -> None: ...


def _content_length(scope: Scope) -> int | None:
    try:
        return int(Headers(scope=scope)["content-length"])
    except KeyError, ValueError:
        return None


class RequestBodyLimit:
    """Raises a 413 at the first read if the Content-Length is over the
    limit, else once the bytes read pass it. A route that reads no body
    answers as before, unless it streams: Starlette's StreamingResponse and
    FileResponse read to hear the client leave, so the 413 cuts them short."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        declared = _content_length(scope)
        read = 0

        async def receive_within_limit() -> Message:
            nonlocal read
            if declared is not None and declared > MAX_BODY_SIZE:
                _too_large(scope, declared)
            message = await receive()
            # Only http.request carries a body; a disconnect adds nothing.
            read += len(message.get("body", b""))
            if read > MAX_BODY_SIZE:
                _too_large(scope, declared)
            return message

        await self.app(scope, receive_within_limit, send)


def _too_large(scope: Scope, declared: int | None) -> None:
    refused(
        "request body refused: too large",
        level="warning",
        path=scope["path"],
        content_length=declared,
    )
    raise HTTPException(status_code=HTTPStatus.CONTENT_TOO_LARGE)
