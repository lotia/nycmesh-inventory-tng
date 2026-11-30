"""An email address typed into a form: plain ASCII only, refused in our
own words, as the page's script says too (docs/decisions/0025,
inventory-tng-0nz2). frontend/src/admin/email-cases.json holds what both
take and refuse; the script's tests read it too."""

import json
from typing import Any, Final

import pytest

from inventory_tng.core.local_env import CLONE
from inventory_tng.models.email_addresses import EMAIL_MAX
from inventory_tng.web.typed_emails import NOT_AN_EMAIL, PLAIN_ONLY, email_problem

CASES: Final = CLONE / "frontend" / "src" / "admin" / "email-cases.json"
# What each answer in the cases means the server says.
SAID: Final = {"taken": None, "plain": str(PLAIN_ONLY), "refused": str(NOT_AN_EMAIL)}


def _shared() -> dict[str, Any]:
    """The shared cases and words; none outside a clone."""
    if not CASES.exists():
        return {"cases": [], "words": {}}
    return json.loads(CASES.read_text(encoding="utf-8"))


def _cases() -> list[dict[str, Any]]:
    return _shared()["cases"]


@pytest.mark.clone
def test_the_server_says_what_the_page_says() -> None:
    assert _shared()["words"] == {"plain": SAID["plain"], "refused": SAID["refused"]}


@pytest.mark.clone
@pytest.mark.parametrize("case", _cases(), ids=lambda case: case["why"])
def test_the_server_answers_a_shared_case_as_it_says(case: dict[str, Any]) -> None:
    problem = email_problem(case["typed"].strip())
    assert (None if problem is None else str(problem)) == SAID[case["server"]]


@pytest.mark.parametrize("email", ["jürgen@example.com", "user@bücher.example"])
def test_an_accented_address_is_refused_in_plain_words(email: str) -> None:
    problem = email_problem(email)
    assert problem == PLAIN_ONLY
    assert problem is not None
    assert problem.kind == "not_valid"


def test_an_ascii_address_as_long_as_it_may_be_is_taken() -> None:
    domain = ".".join(["b" * 63] * 3) + ".org"
    longest = "a" * (EMAIL_MAX - len(domain) - 1) + "@" + domain
    assert len(longest) == EMAIL_MAX
    assert email_problem(longest) is None
    assert email_problem("a" + longest) == NOT_AN_EMAIL
