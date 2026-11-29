"""Every amount box, with its unit right after it, is written by
_amount_box.html's amount_box (decision 0019, Amounts; Ali, 2026-11-26,
inventory-tng-to5s): no other template writes the .with-unit wrapper or
a unit-<name> id, the unit's data-unit-of among them. A copy by hand
spells that id twice, and a typo in either silently drops the unit from
what a screen reader hears on that one box."""

import re
from typing import Final

from helpers.source import TEMPLATES, template_markup

MACRO: Final = TEMPLATES / "_amount_box.html"
# Exact markup on purpose: the rule is about how templates write their
# boxes. The wrapper's class, and any unit- id, built from a name or fixed
# (unit-size, "unit-" ~ name, the unit's data-unit-of), but for the ids
# of other elements named here.
NOT_A_UNIT: Final = ("problem", "question")
BY_HAND: Final = re.compile(rf"\bwith-unit\b|\bunit-(?!(?:{'|'.join(NOT_A_UNIT)})\b)")


def test_only_the_macro_writes_an_amount_box_unit() -> None:
    templates = sorted(TEMPLATES.rglob("*.html"))
    assert MACRO in templates
    assert BY_HAND.search(MACRO.read_text())
    found = [
        f"{path.relative_to(TEMPLATES)}:{source.count('\n', 0, at.start()) + 1}"
        for path in templates
        if path != MACRO
        for source in [template_markup(path)]
        for at in BY_HAND.finditer(source)
    ]
    assert found == []


def test_a_box_written_by_hand_is_found() -> None:
    """The pattern catches each way a copy by hand was written."""
    for copy in [
        '<span class="with-unit"><input name="amount">',
        '<span id="unit-amount" data-unit-of="item_id"></span>',
        """{{ described_by(name, ["unit-" ~ name]) }}""",
        '<span id="unit-{{ name }}">m</span>',
        '<input aria-describedby="held-back unit-size">',
        '<span id="unit-size" aria-hidden="true">m</span>',
        """{{ described_by("size", ["unit-size-" ~ package.id]) }}""",
    ]:
        assert BY_HAND.search(copy), copy
    for other in ['<span class="problem" id="unit-problem">', 'id="unit-question"']:
        assert not BY_HAND.search(other), other
