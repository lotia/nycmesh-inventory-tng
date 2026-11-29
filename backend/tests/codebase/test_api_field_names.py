"""Every JSON field the API sends or takes is camelCase, as TypeScript's
keys are (Ali, 2026-11-28, inventory-tng-qsp5): its schemas derive from
core/api_schemas.py's ApiReply or ApiRequest. Read from the committed
schema, frontend/src/api/openapi.json, which a devtools test keeps current.
Query parameters and headers are not JSON fields, and are not checked."""

import json
from collections.abc import Iterator
from typing import Final

from inventory_tng.core.local_env import CLONE

SCHEMA: Final = CLONE / "frontend" / "src" / "api" / "openapi.json"


def field_names(node: object) -> Iterator[str]:
    """The name of every property of every object schema under `node`."""
    if isinstance(node, dict):
        properties = node.get("properties")
        if isinstance(properties, dict):
            yield from properties
        for value in node.values():
            yield from field_names(value)
    elif isinstance(node, list):
        for value in node:
            yield from field_names(value)


def test_no_api_field_name_has_an_underscore() -> None:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    names = set(field_names(schema))
    assert "itemId" in names, "the walk found the schema's fields"
    assert sorted(name for name in names if "_" in name) == [], (
        "Derive the schema from ApiReply or ApiRequest (core/api_schemas.py)"
    )


def test_finds_a_nested_field() -> None:
    nested = {"a": [{"properties": {"one_two": {}, "three": {}}}]}
    assert sorted(field_names(nested)) == ["one_two", "three"]
