import pytest
from pydantic import ValidationError

from inventory_tng.core.api_schemas import ApiReply, ApiRequest, api_name


class Asked(ApiRequest):
    install_number: int | None = None


class Answered(ApiReply):
    transaction_id: int


def test_api_names_are_camel_case() -> None:
    assert api_name("open_package_key") == "openPackageKey"
    assert api_name("kind") == "kind"


def test_a_request_takes_camel_case() -> None:
    assert Asked.model_validate({"installNumber": 5}).install_number == 5


def test_a_request_in_snake_case_is_refused() -> None:
    with pytest.raises(ValidationError) as refused:
        Asked.model_validate({"install_number": 5})
    assert [(e["type"], e["loc"]) for e in refused.value.errors()] == [
        ("python_name", ())
    ]
    assert "installNumber" in refused.value.errors()[0]["msg"]


def test_a_nested_request_in_snake_case_is_refused_where_it_is() -> None:
    class Outer(ApiRequest):
        asked: list[Asked]

    with pytest.raises(ValidationError) as refused:
        Outer.model_validate({"asked": [{"installNumber": 1}, {"install_number": 2}]})
    assert [e["loc"] for e in refused.value.errors()] == [("asked", 1)]


def test_a_request_that_is_no_object_is_refused_as_pydantic_refuses_it() -> None:
    with pytest.raises(ValidationError) as refused:
        Asked.model_validate([5])
    assert [e["type"] for e in refused.value.errors()] == ["model_type"]


def test_a_field_the_schema_does_not_name_is_ignored() -> None:
    """As before: a field gone from a schema is ignored, not refused, so a
    page of the build before still saves (CONTRIBUTING.md, The scan page)."""
    assert Asked.model_validate({"note": "x"}).install_number is None


def test_a_refused_request_names_its_field_in_camel_case() -> None:
    with pytest.raises(ValidationError) as refused:
        Asked.model_validate({"installNumber": "five"})
    assert refused.value.errors()[0]["loc"] == ("installNumber",)


def test_a_request_dumps_python_names() -> None:
    asked = Asked.model_validate({"installNumber": 5})
    assert asked.model_dump() == {"install_number": 5}


def test_a_reply_is_built_by_python_names_and_dumps_camel_case() -> None:
    answered = Answered(transaction_id=7)
    assert answered.model_dump() == {"transactionId": 7}
    assert answered.model_dump(mode="json") == {"transactionId": 7}
