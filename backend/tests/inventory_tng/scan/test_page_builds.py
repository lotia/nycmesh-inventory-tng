"""Which build of the scan page sent a batch, and a build too old held back,
not refused (scan/page_builds.py)."""

from http import HTTPStatus
from typing import Final, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from inventory_tng.scan import page_builds
from inventory_tng.scan.page_builds import HEADER, is_too_old
from inventory_tng.web.frontend_bundle import BUILD_ID

from helpers.api_json import as_sent
from helpers.stock import URL, Place

OLDEST: Final = "2026-11-12T10:00:00.000Z"
SERVERS: Final = "2026-11-12T12:00:00.000Z"


@pytest.fixture
def served(
    registered_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> TestClient:
    """A registered device's client, of a server whose pages are SERVERS."""
    app = cast(FastAPI, registered_client.app)
    monkeypatch.setattr(app.state.bundle, "build_id", lambda: SERVERS)
    return registered_client


@pytest.fixture
def oldest(monkeypatch: pytest.MonkeyPatch) -> None:
    """A server that takes no batch from a build before OLDEST."""
    monkeypatch.setattr(page_builds, "OLDEST_BUILD", OLDEST)


@pytest.mark.parametrize(
    ("build", "too_old"),
    [
        (OLDEST, False),
        ("2026-11-12T10:00:00.001Z", False),
        ("2026-11-12T09:59:59.999Z", True),
        ("", True),
        ("tomorrow", True),
        ("2026-11-12", True),
    ],
)
@pytest.mark.usefixtures("oldest")
def test_too_old_is_before_the_oldest_build_taken(build: str, too_old: bool) -> None:
    assert is_too_old(build) is too_old


@pytest.mark.parametrize("build", ["tomorrow", "1999-01-01T00:00:00.000Z"])
def test_with_no_oldest_build_every_build_is_taken(
    build: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(page_builds, "OLDEST_BUILD", None)
    assert not is_too_old(build)


def test_the_oldest_build_is_none_or_a_builds_id() -> None:
    """Compared as text, an id mistyped would hold back every build, or
    none."""
    oldest = page_builds.OLDEST_BUILD
    assert oldest is None or BUILD_ID.fullmatch(oldest)


def test_a_reply_names_the_servers_build(served: TestClient, place: Place) -> None:
    response = served.post(URL, json=as_sent(place.batch()), headers={HEADER: SERVERS})
    assert response.status_code == HTTPStatus.CREATED
    assert response.headers[HEADER] == SERVERS


def test_without_a_build_a_reply_names_none(
    registered_client: TestClient, place: Place
) -> None:
    response = registered_client.post(URL, json=as_sent(place.batch()))
    assert response.status_code == HTTPStatus.CREATED
    assert HEADER not in response.headers


@pytest.mark.usefixtures("oldest")
def test_a_batch_from_a_build_too_old_is_held_back_before_it_is_checked(
    served: TestClient, place: Place
) -> None:
    """A field the server now requires, missing from what an older build
    sends, is no 422 the page would refuse it for."""
    batch = place.batch(lines=[{"item_id": place.item.id}])
    with capture_logs() as logs:
        response = served.post(
            URL, json=as_sent(batch), headers={HEADER: "2026-11-12T09:00:00.000Z"}
        )
    assert (response.status_code, response.json()) == (
        HTTPStatus.CONFLICT,
        {
            "reason": "build_too_old",
            "build": "2026-11-12T09:00:00.000Z",
            "oldest": OLDEST,
            "message": page_builds.WHAT_TO_DO,
        },
    )
    assert response.headers[HEADER] == SERVERS
    (line,) = [
        line for line in logs if line["event"] == "batch held back: build too old"
    ]
    assert line["oldest"] == OLDEST


@pytest.mark.usefixtures("oldest")
def test_a_batch_naming_no_build_is_from_another_client_and_saved(
    served: TestClient, place: Place
) -> None:
    """Only the scan page sends HEADER: a client of the API is never too
    old."""
    response = served.post(URL, json=as_sent(place.batch()))
    assert response.status_code == HTTPStatus.CREATED


@pytest.mark.usefixtures("oldest")
def test_a_batch_naming_no_build_is_told_which_field_it_lacks(
    served: TestClient, place: Place
) -> None:
    """Another client of the API that sends what the batch no longer takes
    is told what, as by a 422, not that a build is too old: a line's unit
    (inventory-tng-57u8)."""
    batch = place.batch(lines=[{"item_id": place.item.id, "quantity": "3"}])
    response = served.post(URL, json=as_sent(batch))
    assert response.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    (problem,) = response.json()["detail"]
    assert problem["loc"] == ["body", "lines", 0, "unit"]


@pytest.mark.usefixtures("oldest")
def test_a_batch_from_a_build_new_enough_is_saved(
    served: TestClient, place: Place
) -> None:
    response = served.post(URL, json=as_sent(place.batch()), headers={HEADER: OLDEST})
    assert response.status_code == HTTPStatus.CREATED


@pytest.mark.usefixtures("oldest")
def test_a_build_too_old_is_told_so_before_an_unregistered_device(
    served: TestClient, place: Place
) -> None:
    """Loaded again, the page sends the batch, and is told to register."""
    served.cookies.clear()
    response = served.post(
        URL, json=as_sent(place.batch()), headers={HEADER: "tomorrow"}
    )
    assert response.json()["reason"] == "build_too_old"
