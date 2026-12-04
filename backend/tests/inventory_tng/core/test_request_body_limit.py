"""A request body over MAX_BODY_SIZE gets a 413, declared or chunked
(core/request_body_limit.py, inventory-tng-j01z)."""

from collections.abc import Callable, Iterator
from http import HTTPStatus
from typing import Final

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from structlog.contextvars import merge_contextvars
from structlog.testing import capture_logs

from inventory_tng.admins.paths import SIGN_IN
from inventory_tng.core.request_body_limit import MAX_BODY_SIZE
from inventory_tng.web import pages

from helpers.markup import read, words_on

API_ROUTE: Final = "/api/devices"
# What a body is padded with, to be looked for in the logs.
PADDING: Final = "padding"


def registration(size: int) -> tuple[bytes, str]:
    """A device's registration of `size` bytes, which the schema refuses
    for its extra field once the body is read and parsed."""
    head, tail = b'{"code":"x","pad":"', b'"}'
    return _padded(head, size - len(tail)) + tail, "application/json"


def sign_in(size: int) -> tuple[bytes, str]:
    """A sign-in form of `size` bytes, with a field the route ignores."""
    head = b"username=nobody&password=wrong&pad="
    return _padded(head, size), "application/x-www-form-urlencoded"


def _padded(head: bytes, size: int) -> bytes:
    return (head + PADDING.encode() * size)[:size]


type Body = Callable[[int], tuple[bytes, str]]
type Post = Callable[[str, Body, int], Response]

ROUTES: Final = [
    pytest.param(API_ROUTE, registration, id="json"),
    pytest.param(SIGN_IN, sign_in, id="form"),
]


def chunked(body: bytes) -> Iterator[bytes]:
    """`body` in chunks, sent with no Content-Length."""
    step = 64 * 1024
    for start in range(0, len(body), step):
        yield body[start : start + step]


@pytest.fixture(params=["declared", "chunked"])
def post(request: pytest.FixtureRequest, client: TestClient) -> Post:
    """Posts a body of a size to a route, with its Content-Length, or
    chunked without one."""

    def send(path: str, body: Body, size: int) -> Response:
        content, content_type = body(size)
        assert len(content) == size
        return client.post(
            path,
            content=content if request.param == "declared" else chunked(content),
            headers={"content-type": content_type},
        )

    return send


@pytest.mark.parametrize(("path", "body"), ROUTES)
def test_a_body_at_the_limit_is_answered_as_a_small_one(
    post: Post, path: str, body: Body
) -> None:
    small = post(path, body, 200).status_code
    assert small != HTTPStatus.CONTENT_TOO_LARGE
    assert post(path, body, MAX_BODY_SIZE).status_code == small


@pytest.mark.parametrize(("path", "body"), ROUTES)
def test_a_body_over_the_limit_is_refused_and_logged_without_it(
    post: Post, path: str, body: Body
) -> None:
    with capture_logs(processors=[merge_contextvars]) as logs:
        answer = post(path, body, MAX_BODY_SIZE + 1)

    assert answer.status_code == HTTPStatus.CONTENT_TOO_LARGE
    assert answer.headers["x-request-id"]
    (refusal,) = [line for line in logs if line["event"].startswith("request body")]
    assert (refusal["log_level"], refusal["path"]) == ("warning", path)
    (request,) = [line for line in logs if line["event"] == "request"]
    assert request["status"] == HTTPStatus.CONTENT_TOO_LARGE
    assert PADDING not in repr(logs)


def test_the_api_answers_its_json(post: Post) -> None:
    answer = post(API_ROUTE, registration, MAX_BODY_SIZE + 1)
    assert answer.json() == {"detail": HTTPStatus.CONTENT_TOO_LARGE.phrase}


def test_a_page_says_what_was_sent_was_too_large(post: Post) -> None:
    answer = post(SIGN_IN, sign_in, MAX_BODY_SIZE + 1)
    assert read(answer.text).all("h1", str(pages.TOO_MUCH))
    assert str(pages.TOO_LARGE) in words_on(answer.text)
