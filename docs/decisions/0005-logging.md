# 0005 — Logging with structlog

**Status:** accepted · 2026-10-30 · amended 2026-11-27 (uvicorn's loggers
taken back, Ali) · amended 2026-11-29, New York time (uvicorn's access,
ASGI and TRACE lines only while redaction is off, Ali)

## Context

Developers want colourised, readable logs, and Kubernetes collects JSON from
the app's output. uvicorn, SQLAlchemy and Alembic all log through
Python's standard `logging`, and their lines must look like ours. Levels come
from the environment. We want the code small and typed, with few
dependencies.

## Decision

- **structlog**, routed through the standard `logging`. One handler writes
  every line, ours and the libraries', in one format.
- **`LOG_FORMAT`** is `console` (colour, the default) or `json` (set by the
  Helm chart). It is always set explicitly, never guessed from whether the
  output is a terminal.
- **`LOG_LEVEL`** sets the overall level, and **`LOG_LEVELS`** sets single
  loggers' levels, such as SQLAlchemy's. A single logger may also go down
  to uvicorn's `TRACE`.
- **uvicorn's loggers are ours** in every process that loads the app,
  however uvicorn was started: the setup takes them back from uvicorn's own
  configuration, so their lines reach our handler.
- **uvicorn's access, ASGI and `TRACE` lines are written only while log
  redaction is off** (0008): inside `LOG_REDACTION_OFF_UNTIL`, or in
  development without `LOG_REDACTION=on`. Their text holds the whole query
  string and the client's address, which the masker cannot see into, so a
  filter on `uvicorn.access`, `uvicorn.asgi` and `uvicorn.error`'s
  `TRACE` lines asks the masker for each line and drops it while
  redacting. `uvicorn.error`'s other lines are not gated. They stop again
  by themselves when the window ends, with no restart. Our request line
  replaces the access line otherwise.
  - The access log is also off unless asked for:
    `LOG_LEVELS=uvicorn.access=INFO`. Unasked, `uvicorn.access` has no
    handler and does not propagate, so uvicorn does not build the line at
    all, however it was started. Asking is needed as well as the window,
    because the line repeats our request line; asked for while redacting,
    each line costs a dropped record (about 2 µs), and each process says
    at start-up that the line is written only while redaction is off.
  - Secrets in the query string stay masked even then, as in our own
    lines (`masking.mask_query`, as for spans): a password link's token
    stays usable to a log reader until Continue is pressed or the link
    expires. Only `UNMASK_SECRETS`, in
    development, shows them whole.
  - The client's address is masked in these lines when
    `LOG_CLIENT_ADDRESS` is off, as in ours.
  - Cookie, Set-Cookie and Authorization values in an ASGI line's headers
    stay masked too; cookie names and Set-Cookie's flags are kept. A
    logged session cookie would let its reader act as that administrator
    for days. uvicorn 0.54 logs headers
    only as `<...>`; the filter holds if a later version logs them.
  - `LOG_LEVELS=uvicorn=TRACE` asks for the ASGI lines (each ASGI
    message) and `uvicorn.error`'s `TRACE` lines (each connection made and
    lost). uvicorn adds its message logger once, as it loads the app, and
    only if `uvicorn.error` is at `TRACE` then, so `uvicorn.asgi=TRACE`
    alone writes nothing. From then until the next restart every ASGI
    message builds a record, even once the window has closed and the lines
    are dropped. Each process warns at start-up while `uvicorn.error` is at
    `TRACE`, to remove the setting after the window.
- Exporting logs over OpenTelemetry, and the request id on each line, are in
  0006. Where logging is set up is in 0007.

We rejected loguru, because it replaces the standard `logging` rather than
joining it, and has not been released since 2024. We rejected the standard
`logging` with rich and a JSON formatter, because its colour output cannot
show structured fields.

## Consequences

- One new dependency, structlog, which has none of its own.
- Every log line has the same fields in development and production.

## Amendment: uvicorn's lines while redaction is off (2026-11-29)

uvicorn's access log stayed off, as it prints query strings and client
addresses unmasked, and `LOG_LEVELS` could not turn it on: an entry for
it was ignored, with a warning (inventory-tng-n44j). Ali decided on
2026-11-29, New York time, that uvicorn's access, ASGI and `TRACE` lines
may be asked for, and are written only while log redaction is off, with
secrets in query strings and headers still masked, as the Decision above
says.
