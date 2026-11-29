"""The JSON request and reply schemas of registering a device
(devices/registration_api.py)."""

from inventory_tng.core.api_schemas import ApiReply, ApiRequest
from inventory_tng.devices.devices import BadCode


class Registration(ApiRequest):
    # The phrase as typed, or as the QR code's link carries it.
    code: str


class Registered(ApiReply):
    device_id: int


class CodeRefusedReply(ApiReply):
    reason: BadCode
