"""uvicorn's access, ASGI and TRACE lines, let out only while log redaction
is off (docs/decisions/0005).

Their text holds what our fields never do: the whole query string and the
client's address. The masker cannot see into text, so a filter on their
loggers drops every line while the masker would redact, and passes them while
it would not: inside LOG_REDACTION_OFF_UNTIL, or in development with
redaction off. It asks the masker for each line, so they stop again by
themselves when the window ends. uvicorn.error's other lines (start-up,
shutdown, errors) are not gated; its TRACE lines (each connection made and
lost) start with the client's address.

Secrets stay masked even then, as in our own lines: the query string's (a
password link's token), and cookie and Authorization values. Only
UNMASK_SECRETS, in development, shows them. The client's address is masked
too when LOG_CLIENT_ADDRESS is off.
"""

import logging
from collections.abc import Mapping
from typing import Final

from inventory_tng.core.masking import MASK, Masker, is_secret_name, mask_query

ACCESS: Final = "uvicorn.access"
ASGI: Final = "uvicorn.asgi"
ERROR: Final = "uvicorn.error"
# Each gated logger, and the level from which its lines are not gated.
GATED: Final = {ACCESS: None, ASGI: None, ERROR: logging.DEBUG}


class WhileUnredacted(logging.Filter):
    """Passes a line only while the masker would not redact, with the
    secrets in its query string and any ASGI message's headers masked, and
    the client's address unless it is logged."""

    def __init__(
        self,
        masker: Masker,
        *,
        client_address: bool,
        ungated: int | None = None,
        access: bool = False,
    ) -> None:
        super().__init__()
        self.masker = masker
        self.client_address = client_address
        self.ungated = ungated
        # Whether this is the access line's, whose path holds the query.
        self.access = access

    def filter(self, record: logging.LogRecord) -> bool:
        if self.ungated is not None and record.levelno >= self.ungated:
            return True
        if self.masker.redact:
            return False
        if not self.masker.secrets and self.client_address:
            return True  # Nothing to mask.
        if isinstance(record.args, tuple) and record.args:
            # Each line uvicorn writes on these loggers starts with the client.
            client, *rest = record.args
            record.args = (
                client if self.client_address else _without_address(client),
                *map(self._masked, rest),
            )
        return True

    def _masked(self, arg: object) -> object:
        """The access line's path with its query's secrets masked, or an ASGI
        message (a scope, or a message sent or received) with its query's
        and headers' secrets masked, and the scope's client unless it is
        logged. uvicorn 0.55 logs headers as "<...>" already; this holds if a
        later version logs them."""
        if isinstance(arg, str) and self.access and self.masker.secrets:
            # Of the access line's text arguments, only its path has a "?".
            path, sep, query = arg.partition("?")
            return f"{path}{sep}{mask_query(query)}" if sep else arg
        if not isinstance(arg, Mapping):
            return arg
        masked = dict(arg)
        if self.masker.secrets:
            if isinstance(query := masked.get("query_string"), bytes):
                masked["query_string"] = mask_query(query.decode("latin-1")).encode()
            if "headers" in masked:
                masked["headers"] = _masked_headers(masked["headers"])
        if not self.client_address and masked.get("client") is not None:
            masked["client"] = MASK
        return masked


def gate(masker: Masker, *, client_address: bool) -> None:
    """Put a WhileUnredacted on each gated logger, in place of any earlier
    one: logging setup runs more than once in a process. The new one goes on
    first, so no line passes ungated in between."""
    for name, ungated in GATED.items():
        logger = logging.getLogger(name)
        old = [f for f in logger.filters if isinstance(f, WhileUnredacted)]
        logger.addFilter(
            WhileUnredacted(
                masker,
                client_address=client_address,
                ungated=ungated,
                access=name == ACCESS,
            )
        )
        for f in old:
            logger.removeFilter(f)


def _without_address(prefix: object) -> object:
    """uvicorn's prefix ("ip:port", "ip:port - ", "ip:port - ASGI") with
    the address masked; with no client ("", "ASGI"), as it is."""
    if not isinstance(prefix, str) or prefix in {"", "ASGI"}:
        return prefix
    _address, sep, rest = prefix.partition(" - ")
    return f"{MASK}{sep}{rest}"


def _masked_headers(headers: object) -> object:
    """An ASGI header list, (bytes, bytes) pairs, with secrets masked. Any
    other shape but uvicorn's "<...>" is masked whole, as a filter must never
    raise: logging does not catch it, and the request would fail."""
    if isinstance(headers, str):
        return headers
    if isinstance(headers, list | tuple):
        try:
            return [_masked_header(name, value) for name, value in headers]
        except TypeError, ValueError, AttributeError:
            pass
    return MASK


def _masked_header(name: bytes, value: bytes) -> tuple[bytes, bytes]:
    match name.decode("latin-1").lower():
        case "cookie":
            parts = value.decode("latin-1").split(";")
            masked = "; ".join(_named(part) for part in parts if part.strip())
        case "set-cookie":
            # The cookie's name and value, then its flags, kept whole.
            first, *flags = value.decode("latin-1").split(";")
            masked = ";".join([_named(first), *flags])
        case other if is_secret_name(other):
            masked = MASK
        case _:
            return name, value
    return name, masked.encode("latin-1")


def _named(pair: str) -> str:
    """`name=value` as `name=[masked]`."""
    return f"{pair.partition('=')[0].strip()}={MASK}"
