"""The devices' JSON endpoint, POST /api/devices: where a browser
registers with a code (devices.register), and its replies to a refused
code."""

from http import HTTPStatus
from typing import Final

from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.responses import JSONResponse

from inventory_tng.core.db.sessions import DbSession
from inventory_tng.core.rate_limits import RateLimitedReply
from inventory_tng.devices.devices import (
    COOKIE,
    COOKIE_MAX_AGE,
    RegistrationRejected,
    register,
)
from inventory_tng.devices.registration_schemas import (
    CodeRefusedReply,
    Registered,
    Registration,
)
from inventory_tng.web.browser import client_address, set_private_cookie

router = APIRouter()

PATH: Final = "/devices"


@router.post(
    PATH,
    status_code=HTTPStatus.CREATED,
    responses={
        HTTPStatus.BAD_REQUEST: {
            "model": CodeRefusedReply,
            "description": "The code is not one that registers",
        },
        HTTPStatus.TOO_MANY_REQUESTS: {
            "model": RateLimitedReply,
            "description": "Too many attempts from here",
        },
    },
)
def register_device(
    registration: Registration, request: Request, response: Response, session: DbSession
) -> Registered:
    """Register this browser with a code, and give it its cookie."""
    device, token = register(session, registration.code, client_address(request))
    session.commit()
    set_private_cookie(request, response, COOKIE, token, max_age=COOKIE_MAX_AGE)
    return Registered(device_id=device.id)


def install(app: FastAPI) -> None:
    """The responses for a refused code, which the register page can show."""

    @app.exception_handler(RegistrationRejected)
    def registration_rejected(
        _request: Request, error: RegistrationRejected
    ) -> JSONResponse:
        if error.reason == "rate_limited":
            body = RateLimitedReply(reason=error.reason).model_dump()
            return JSONResponse(body, status_code=HTTPStatus.TOO_MANY_REQUESTS)
        body = CodeRefusedReply(reason=error.reason).model_dump()
        return JSONResponse(body, status_code=HTTPStatus.BAD_REQUEST)
