"""The app behind a test's client."""

from fastapi import FastAPI
from fastapi.testclient import TestClient


def app_of(client: TestClient) -> FastAPI:
    """The FastAPI app `client` sends its requests to. TestClient types it
    as any ASGI app; the tests' clients are all of FastAPI apps, which this
    checks."""
    app = client.app
    assert isinstance(app, FastAPI)
    return app
