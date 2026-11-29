"""Text with its digits 0-9 written in another script, as an administrator
on a phone set to it may type them (core/typed_digits.py)."""

from typing import Final

ARABIC_INDIC: Final = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
DEVANAGARI: Final = str.maketrans("0123456789", "०१२३४५६७८९")
SCRIPTS: Final = (ARABIC_INDIC, DEVANAGARI)


def in_arabic_indic(text: str) -> str:
    return text.translate(ARABIC_INDIC)
