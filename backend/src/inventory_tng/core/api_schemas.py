"""The base classes of every JSON API schema: its fields are camelCase on
the wire, as TypeScript's keys are, and snake_case in Python (Ali,
2026-11-28, inventory-tng-qsp5). The admin pages' forms are not JSON and
keep their names.
"""

from pydantic import BaseModel, ConfigDict, model_validator
from pydantic.alias_generators import to_camel
from pydantic_core import PydanticCustomError


def api_name(name: str) -> str:
    """A Python field name as the API spells it: install_number is
    installNumber."""
    return to_camel(name)


class ApiReply(BaseModel):
    """What the API answers. Built by keyword and from rows, by Python
    names, and dumped by camelCase ones, so a handler's own JSONResponse
    sends what its declared reply says."""

    model_config = ConfigDict(
        alias_generator=api_name, validate_by_name=True, serialize_by_alias=True
    )


class ApiRequest(BaseModel):
    """What the API takes: camelCase names only, and only the fields the
    schema names (Ali, 2026-11-28, inventory-tng-qsp5). Any other is
    refused, and one spelt by its Python name is refused as such
    (python_name), so the 422 says why. Dumped by Python names, as the
    server keeps what it was sent."""

    model_config = ConfigDict(alias_generator=api_name, extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def _camel_case_only(cls, data: object) -> object:
        if isinstance(data, dict):
            spelt = [
                api_name(name)
                for name in cls.model_fields
                if name in data and api_name(name) != name
            ]
            if spelt:
                raise PydanticCustomError(
                    "python_name",
                    "Spelt as Python names: the API takes {names}",
                    {"names": ", ".join(spelt)},
                )
        return data
