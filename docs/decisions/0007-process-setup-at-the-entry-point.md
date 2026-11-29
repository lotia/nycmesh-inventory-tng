# 0007 — Process setup happens at the server entry point

**Status:** accepted · 2026-10-30 · amended 2026-10-31 (one uvicorn process per
container; no gunicorn) and 2026-11-27 (not the `fastapi` command)

## Context

Logging (0005) and telemetry (0006) both set up state for the whole process:
handlers on the root logger, and OpenTelemetry providers that export from
background threads. Tests build apps with `create_app()`. If it reconfigured
the root logger, it would remove the handler pytest's `caplog` uses, and tests
could no longer check what was logged.

FastAPI's deployment guidance is one uvicorn process per container, with
Kubernetes (or compose) running more containers to scale.

## Decision

- **`create_app()` builds the app and nothing else:** routes, the engine, the
  lifespan. It never touches process-wide state.
- **`python -m inventory_tng` runs the server.** It configures logging, then
  starts uvicorn with `log_config=None`, so uvicorn leaves logging to us and
  its lines take our format.
- **uvicorn loads the factory `create_server()`,** which configures logging,
  builds the app with `create_app()`, then starts telemetry around it.
  Under `--reload` or `--workers`, uvicorn starts each process fresh rather
  than forking it, so each one sets itself up.
- **Telemetry flushes when the app's lifespan ends.** Exit hooks do not run,
  because uvicorn re-raises the stop signal after a graceful shutdown.
- **One logging setup function,** called by the run command, the factory and
  `migrations/env.py`. Every process logs in one format.
- **Not the `fastapi` command** (`fastapi run`, `fastapi dev`): it cannot
  load the factory or leave logging to us (Amendment, 2026-11-27).
- **No gunicorn.** In Kubernetes, one process per pod. On a single server,
  one process per container scaled by compose, or uvicorn's `--workers`.

We rejected doing the setup inside `create_app()`, because tests would lose
`caplog`. We rejected gunicorn, because a process manager inside a container
duplicates what the cluster does.

## Consequences

- There is one more module than the app strictly needs, and a rule that
  `create_app()` stays free of global setup. Comments in both places point
  here.
- The app is started with `python -m inventory_tng`, not bare `uvicorn`;
  uvicorn's own logging flags are not used.

## Amendment: not the `fastapi` command (2026-11-27)

FastAPI's tutorial starts the server with `fastapi dev` and `fastapi run`
([FastAPI CLI][cli]). The decision above never weighed them, and its
reasons were argued, not tested. On 2026-11-27 (inventory-tng-yv85) they
were tried with fastapi-cli 0.0.34 and uvicorn 0.54.0.

### What was found

- fastapi-cli has no `--factory`, `--log-config` or `--no-access-log`
  option ([its source][source]).
- Under fastapi-cli, uvicorn's lines kept their own format, plain text
  among our JSON, and were not exported over OpenTelemetry. Its access log
  printed query strings unmasked (`token=...` reached stdout).
- Even with uvicorn's loggers taken back, the parent process's lines (the
  startup banner, the reloader, the `--workers` supervisor) never took our
  format.
- fastapi-cli imports the app in the parent process too, so under reload
  or workers the parent gets an idle second set of telemetry providers.
- uvicorn's own command with `--factory`, `--no-access-log` and a minimal
  `--log-config` puts every worker line in our format, but drops the
  parent's lines and needs a config file (uvicorn's [Settings][settings],
  [Logging][logging] and [Deployment][deployment] pages).
  `python -m inventory_tng` keeps the parent's lines, with no config file.

### What changes

- Nothing in how the server starts: `python -m inventory_tng` stays (Ali,
  2026-11-27).
- Logging setup takes uvicorn's loggers back itself, however uvicorn was
  started (0005, inventory-tng-suzw).

### When to revisit

Once fastapi-cli merges both [PR #36][pr36] ("Support `--log-config`
option") and [PR #64][pr64] ("Add `--factory` option"). Both were still
open when this was written, on 2026-11-29. No issue tracks this; this
section is the reminder (Ali, 2026-11-27).

[cli]: https://fastapi.tiangolo.com/fastapi-cli/
[source]: https://github.com/fastapi/fastapi-cli/blob/0.0.34/src/fastapi_cli/cli.py
[settings]: https://uvicorn.dev/settings/#logging
[logging]: https://uvicorn.dev/concepts/logging/
[deployment]: https://uvicorn.dev/deployment/
[pr36]: https://github.com/fastapi/fastapi-cli/pull/36
[pr64]: https://github.com/fastapi/fastapi-cli/pull/64
