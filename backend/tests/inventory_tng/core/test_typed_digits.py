"""Digits of any script read as 0-9 (core/typed_digits.py)."""

import pytest

from inventory_tng.core.typed_digits import ascii_digits

from helpers.other_digits import SCRIPTS


@pytest.mark.parametrize("script", SCRIPTS)
def test_each_scripts_digits_read_as_0_to_9(script: dict[int, str]) -> None:
    assert ascii_digits("0123456789".translate(script)) == "0123456789"


def test_all_but_decimal_digits_is_left_as_it_was() -> None:
    # "²" and "½" are numbers, but no decimal digit, so no 0-9.
    assert ascii_digits("ab-12 ²½") == "ab-12 ²½"
