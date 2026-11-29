"""Which form a page's values and problems are from is said by its route
(`form_sent_back`, for the item page one of its forms), never guessed by a
template from a key in `values`, as 'version' in values once was: a guess
breaks when another form sends that key too, and marks or fills the
wrong form's boxes (inventory-tng-1rmm)."""

import re
from typing import Final

from helpers.source import found_in_templates

# Exact markup on purpose: the rule is about what templates write. It
# finds a quoted key tested for in `values`, the guess templates made;
# other guesses, such as values.get('version') as a condition, are left
# to review.
GUESS: Final = re.compile(r"""['"][\w-]+['"]\s+(?:not\s+)?in\s+values\b""")


def test_no_template_guesses_the_form_sent_from_its_values() -> None:
    assert found_in_templates(GUESS) == []
