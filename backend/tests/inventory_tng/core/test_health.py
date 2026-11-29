from http import HTTPStatus
from typing import cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import exc
from structlog.testing import capture_logs

from inventory_tng.app import create_app
from inventory_tng.core.settings import Settings

from helpers.apps import out_of_reach


def test_healthz_answers_once_the_database_does(client: TestClient) -> None:
    """With no build of the pages, it names none."""
    response = client.get("/api/healthz")
    assert response.status_code == HTTPStatus.OK
    assert response.json() == {"status": "ok", "build": None}


def test_healthz_names_the_build_the_server_serves(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """So an operator can read it for page_builds.OLDEST_BUILD without the
    logs (DEPLOYMENT.md, Tightening what a batch accepts)."""
    build = "2026-11-12T12:00:00.000Z"
    app = cast(FastAPI, client.app)
    monkeypatch.setattr(app.state.bundle, "build_id", lambda: build)
    assert client.get("/api/healthz").json() == {"status": "ok", "build": build}


def test_healthz_is_503_and_warns_when_the_database_is_unreachable() -> None:
    # Made first: making an app warns that the scan page is not built
    # (conftest's no_settings_from_the_shell), and only the request's warnings count.
    client = out_of_reach()
    with capture_logs() as logs:
        response = client.get("/api/healthz")
    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert response.json() == {"reason": "database_unavailable"}
    (warning,) = [entry for entry in logs if entry["log_level"] == "warning"]
    assert warning["event"] == "database unavailable"
    assert warning["error"] == "OperationalError"


class FakeDatabaseError(Exception):
    """A psycopg error, as far as db/errors.install() looks at one."""

    def __init__(self, sqlstate: str) -> None:
        super().__init__(sqlstate)
        self.sqlstate = sqlstate


@pytest.mark.parametrize(
    ("sqlstate", "status"),
    [
        ("40P01", HTTPStatus.SERVICE_UNAVAILABLE),
        ("57014", HTTPStatus.SERVICE_UNAVAILABLE),
        ("08006", HTTPStatus.SERVICE_UNAVAILABLE),
        ("55P03", HTTPStatus.SERVICE_UNAVAILABLE),
        ("54000", HTTPStatus.INTERNAL_SERVER_ERROR),
    ],
)
def test_only_errors_a_retry_can_cure_are_503s(
    database_url: str, sqlstate: str, status: int
) -> None:
    app = create_app(Settings(database_url=database_url))

    def fails() -> None:
        raise exc.OperationalError("SELECT 1", None, FakeDatabaseError(sqlstate))

    app.add_api_route("/api/fails", fails)
    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.get("/api/fails").status_code == status
