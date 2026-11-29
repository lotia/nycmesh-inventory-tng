"""POST /api/telemetry: what the scan and register pages report about
themselves (scan/page_telemetry_api.py, frontend/src/shared/telemetry.ts)."""

import re
from collections.abc import Callable
from http import HTTPStatus
from typing import Final

import pytest
from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from inventory_tng.core.local_env import CLONE
from inventory_tng.core.settings import RateLimits
from inventory_tng.scan import page_telemetry_api

PATH: Final = "/api/telemetry"
RETRY: Final = {"kind": "outbox_retry", "reason": "unavailable"}
CAMERA: Final = {
    "kind": "camera_session",
    "outcome": "opened",
    "decoder": "native",
    "open_seconds": 1,
    "seconds": 60,
    "labels": {"item": 1, "package": 0, "place": 0, "unknown": 0},
}


@pytest.fixture
def client(make_client_without_database: Callable[..., TestClient]) -> TestClient:
    return make_client_without_database()


def test_a_report_is_taken_with_nothing_in_reply(client: TestClient) -> None:
    taken = client.post(PATH, json={"events": [RETRY]})
    assert taken.status_code == HTTPStatus.NO_CONTENT
    assert taken.content == b""


@pytest.mark.parametrize(
    "events",
    [
        [],
        [RETRY] * (page_telemetry_api.EVENTS_MAX + 1),
        [{"kind": "page_view"}],
        [RETRY | {"url": "https://example.org/"}],
        [{"kind": "error", "page": "scan", "source": "error", "message": "x"}],
        [{"kind": "error", "page": "admin", "source": "error"}],
        [
            {
                "kind": "web_vital",
                "page": "scan",
                "name": "TTFB",
                "value": 1,
                "rating": "good",
            }
        ],
        [
            {
                "kind": "web_vital",
                "page": "scan",
                "name": "LCP",
                "value": -1,
                "rating": "good",
            }
        ],
        [{"kind": "scan_to_save", "seconds": 86_401}],
        [CAMERA | {"decoder": "Mozilla/5.0"}],
        [CAMERA | {"open_seconds": 121}],
        [CAMERA | {"labels": {"item": 1, "package": 0, "place": 0}}],
        [CAMERA | {"labels": CAMERA["labels"] | {"code": "B3ZT9W"}}],
        [CAMERA | {"labels": CAMERA["labels"] | {"item": 10_001}}],
    ],
)
def test_only_what_the_schema_names_is_taken(
    client: TestClient, events: list[dict[str, object]]
) -> None:
    """The schema is the list of what may be sent: nothing free, nothing
    unbounded."""
    assert (
        client.post(PATH, json={"events": events}).status_code
        == HTTPStatus.UNPROCESSABLE_CONTENT
    )


def test_a_reports_errors_are_logged_once_without_anything_the_page_said(
    client: TestClient,
) -> None:
    event = {"kind": "error", "page": "scan", "source": "error"}
    with capture_logs() as logs:
        assert (
            client.post(PATH, json={"events": [event, event]}).status_code
            == HTTPStatus.NO_CONTENT
        )
    assert {"event": "page errors", "count": 2, "log_level": "warning"} in logs


def test_reports_count_against_their_address(client: TestClient) -> None:
    for _ in range(RateLimits().page_reports):
        assert (
            client.post(PATH, json={"events": [RETRY]}).status_code
            == HTTPStatus.NO_CONTENT
        )
    refused = client.post(PATH, json={"events": [RETRY]})
    assert refused.status_code == HTTPStatus.TOO_MANY_REQUESTS
    assert refused.json() == {"reason": "rate_limited"}


def test_the_limit_on_reports_is_a_setting(
    make_client_without_database: Callable[..., TestClient],
) -> None:
    """RATE_LIMIT_PAGE_REPORTS, read as each report comes."""
    client = make_client_without_database(rate_limits=RateLimits(page_reports=3))
    for _ in range(3):
        assert (
            client.post(PATH, json={"events": [RETRY]}).status_code
            == HTTPStatus.NO_CONTENT
        )
    assert (
        client.post(PATH, json={"events": [RETRY]}).status_code
        == HTTPStatus.TOO_MANY_REQUESTS
    )


@pytest.mark.clone
@pytest.mark.parametrize(
    ("page", "clamp", "event", "field"),
    [
        ("shared/telemetry.ts", "SECONDS_MAX", "ScanToSave", "seconds"),
        ("shared/telemetry.ts", "SECONDS_MAX", "CameraSession", "seconds"),
        ("scan/camera-report.ts", "OPEN_SECONDS_MAX", "CameraSession", "open_seconds"),
        ("scan/camera-report.ts", "LABELS_MAX", "LabelsRead", "item"),
    ],
)
def test_the_page_clamps_to_what_is_taken(
    page: str, clamp: str, event: str, field: str
) -> None:
    """The page clamps each number to the bound the schema has, which the
    generated client types cannot carry: a value past it would have the
    whole report refused."""
    source = (CLONE / "frontend" / "src" / page).read_text()
    clamped = re.search(rf"{clamp} = ([\d_]+);", source)
    assert clamped is not None
    model = getattr(page_telemetry_api, event)
    schema = model.model_json_schema()["properties"][field]
    # One that may be left out bounds the number in its anyOf.
    (bound,) = (
        each["maximum"] for each in schema.get("anyOf", [schema]) if "maximum" in each
    )
    assert int(clamped.group(1).replace("_", "")) == bound
