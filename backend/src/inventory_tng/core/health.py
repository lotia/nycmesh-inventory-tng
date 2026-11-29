"""Whether the app can do its job, and which build of the pages it serves."""

from typing import Final

from fastapi import APIRouter, Request
from pydantic import Field

from inventory_tng.core.api_schemas import ApiReply
from inventory_tng.core.db.sessions import DbSession, ping

router = APIRouter()

PATH: Final = "/healthz"


class Health(ApiReply):
    status: str
    build: str | None = Field(
        description="The id of the build of the scan page this server "
        "serves, as its frontend log line at startup names it; null with no "
        "build, or when Vite's dev server serves the pages"
    )


@router.get(PATH)
def healthz(session: DbSession, request: Request) -> Health:
    """Answers once the database does. db/errors.install() makes a failure a 503."""
    ping(session)
    return Health(status="ok", build=request.app.state.bundle.build_id())
