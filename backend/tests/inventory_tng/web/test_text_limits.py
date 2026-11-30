"""The limits the page's script holds a box to are the server's own, counted
as its checks count (inventory-tng-k3ku): text-length-cases.json, which the
script's tests read too, through the checks themselves, and each kind's
limit at its boundary."""

import json
from collections.abc import Callable
from typing import Any, Final

import pytest

from inventory_tng.admins import accounts
from inventory_tng.catalogue import forms as catalogue_forms
from inventory_tng.catalogue.name_keys import nameless
from inventory_tng.catalogue.units import units
from inventory_tng.core.local_env import CLONE
from inventory_tng.core.phrases import Words
from inventory_tng.devices import forms as device_forms
from inventory_tng.models.names import CANONICAL_SIGNS, canonical
from inventory_tng.stock import forms as stock_forms
from inventory_tng.web import forms, typed_emails
from inventory_tng.web.form_problems import Problem
from inventory_tng.web.text_limits import TEXT_LIMITS, most_characters

CASES: Final = CLONE / "frontend" / "src" / "admin" / "text-length-cases.json"

# Each kind's check, given what was typed, as its route reads it.
type Check = Callable[[str], Problem | Words | None]
CHECKS: Final[dict[str, Check]] = {
    "name": lambda typed: forms.name_problem(typed.strip()),
    "label": lambda typed: device_forms.label_problem(typed.strip()),
    "words": lambda typed: stock_forms.why_problem("other", canonical(typed.strip())),
    "authenticator_name": lambda typed: accounts.authenticator_name_problem(
        typed.strip()
    ),
    "username": lambda typed: accounts.username_problem(typed.strip()),
    "email": lambda typed: typed_emails.email_problem(typed.strip()),
    # A new password, as long as the shortest allowed: only its longest here.
    "password": lambda typed: accounts.password_problems(typed, typed, 1).get(
        "password"
    ),
}
# An item's, an alias's or a package's name, as its route reads it, by a
# rule that respells 10 uF as 10μF: counted before it is respelt (Ali,
# 2026-11-30), so as the page counts it, though the page knows no rules.
RESPELT: Final = {"uF": units.Rule("uF", respell=True)}


def item_name_check(typed: str) -> Words | None:
    return catalogue_forms.item_name_problem(
        catalogue_forms.read(typed, RESPELT, {}), None
    )


# A character each kind takes; a username and an email only ASCII.
TAKEN: Final = {kind: "\N{GRINNING FACE}" for kind in CHECKS} | {
    "username": "a",
    "email": "a",
}
# A domain of three labels as long as each may be.
DOMAIN: Final = ".".join(["b" * 63] * 3) + ".org"
# An address as long as an email takes, as no run of one character is.
LONGEST: Final = {
    "email": "a" * (TEXT_LIMITS["email"].most - len(DOMAIN) - 1) + "@" + DOMAIN
}
# e and a combining acute accent: one character as a name is spelt, two as
# typed.
ACCENTED: Final = "e\N{COMBINING ACUTE ACCENT}"


def _cases() -> list[dict[str, Any]]:
    """Each shared case; none outside a clone."""
    if not CASES.exists():
        return []
    return json.loads(CASES.read_text(encoding="utf-8"))["cases"]


@pytest.mark.clone
def test_the_cases_hold_every_space_python_strips() -> None:
    spaces = {chr(code) for code in range(0x110000) if chr(code).isspace()}
    assert any(set(case["typed"]) == spaces for case in _cases())


@pytest.mark.clone
def test_the_cases_hold_every_sign_a_name_is_spelt_without() -> None:
    """The page's script spells each of CANONICAL_SIGNS by hand
    (text-length.ts), so a sign added here without a case fails."""
    typed = "".join(case["typed"] for case in _cases())
    assert [chr(sign) for sign in CANONICAL_SIGNS if chr(sign) not in typed] == []


@pytest.mark.clone
@pytest.mark.parametrize("case", _cases(), ids=lambda case: repr(case["typed"]))
def test_the_server_counts_a_shared_case_as_the_page_does(
    case: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Through the checks themselves, with their limit set to the count: the
    text is taken at it, and refused one below. A name's check, an item
    name's, which a rule may respell, a code's label's, which counts as
    typed, and a new password's, unstripped."""
    # An item's name needs a letter or a digit, whatever its length.
    named = not nameless(case["typed"])
    for module, limit, check, counted in (
        (forms, "NAME_MAX", CHECKS["name"], case["canonical"]),
        (forms, "NAME_MAX", item_name_check, case["canonical"] if named else 0),
        (device_forms, "NAME_MAX", CHECKS["label"], case["asTyped"]),
        (accounts, "PASSWORD_MAX", CHECKS["password"], case["unstripped"]),
    ):
        if counted == 0:
            continue
        monkeypatch.setattr(module, limit, counted)
        assert check(case["typed"]) is None
        monkeypatch.setattr(module, limit, counted - 1)
        assert check(case["typed"]) is not None


@pytest.mark.parametrize("kind", CHECKS)
def test_each_kind_is_held_to_its_checks_limit(kind: str) -> None:
    most = TEXT_LIMITS[kind].most
    check = CHECKS[kind]
    unstripped = TEXT_LIMITS[kind].unstripped
    longest = LONGEST.get(kind, TAKEN[kind] * most)
    assert check(longest) is None
    assert check(longest + TAKEN[kind]) is not None
    # The spaces around it count only if unstripped.
    assert (check(f" {longest} ") is None) != unstripped


@pytest.mark.parametrize("kind", CHECKS.keys() - {"username", "email"})
def test_each_kind_counts_a_name_as_spelt_only_if_canonical(kind: str) -> None:
    limit = TEXT_LIMITS[kind]
    # As spelt, `most` characters; as typed, twice that.
    typed = ACCENTED * limit.most
    assert (CHECKS[kind](typed) is None) == limit.canonical


def test_every_kind_has_its_check() -> None:
    assert CHECKS.keys() == TEXT_LIMITS.keys()


def test_a_box_carries_its_limit_for_the_pages_script() -> None:
    name, label = TEXT_LIMITS["name"].most, TEXT_LIMITS["label"].most
    # Exact markup on purpose: the attributes the page's script reads.
    assert most_characters("name") == f' data-most-characters="{name}" data-canonical'
    # Exact markup on purpose: as above, for a box counted as typed.
    assert most_characters("label") == f' data-most-characters="{label}"'
    password = TEXT_LIMITS["password"].most
    # Exact markup on purpose: as above, for a box counted with its spaces.
    assert (
        most_characters("password")
        == f' data-most-characters="{password}" data-unstripped'
    )


def test_a_kind_not_in_the_table_is_an_error() -> None:
    with pytest.raises(KeyError):
        most_characters("no_such_kind")
