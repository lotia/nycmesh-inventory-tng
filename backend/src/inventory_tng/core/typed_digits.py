"""Digits of any script, as typed, read as 0-9 (Ali, 2026-11-23,
inventory-tng-qnwz), as the frontend reads them (frontend
shared/typed-digits.ts). Python's \\d, isdigit() and isdecimal() take them too, so
a check that does and a comparison with 0-9 that follows disagree unless what
was typed is read here first.
"""

import unicodedata


def ascii_digits(typed: str) -> str:
    """`typed` with each decimal digit of any script, such as an Arabic-Indic
    one, as its 0-9; all else as it was. Not "²" or "½", which are no
    decimal digit."""
    return "".join(
        str(unicodedata.decimal(char)) if char.isdecimal() else char for char in typed
    )
