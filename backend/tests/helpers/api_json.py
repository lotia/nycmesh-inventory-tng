"""The tests write what they send the API by Python names, as its schemas'
fields are named; this spells them as the API takes them
(core/api_schemas.py), so a body is sent in camelCase."""

from inventory_tng.core.api_schemas import api_name


def as_sent(body: object) -> object:
    """`body` with the key of every object in it, however deep, spelt as
    the API spells it: {"install_number": 1} is {"installNumber": 1}."""
    if isinstance(body, dict):
        return {
            api_name(key) if isinstance(key, str) else key: as_sent(value)
            for key, value in body.items()
        }
    if isinstance(body, (list, tuple)):
        return [as_sent(value) for value in body]
    return body
