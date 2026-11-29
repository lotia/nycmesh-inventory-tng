"""A whole number typed (models/base.py whole)."""

from typing import Final

from inventory_tng.models.base import whole

from helpers.other_digits import in_arabic_indic

ANSWER: Final = 42


def test_a_whole_number_typed_in_another_scripts_digits_is_read() -> None:
    assert whole(in_arabic_indic(f" {ANSWER} "), 1, 100) == ANSWER
    assert whole(in_arabic_indic("420"), 1, 100) is None


def test_no_decimal_digit_is_no_whole_number() -> None:
    assert whole("²", 0, 10) is None
    assert whole("4.5", 0, 10) is None
