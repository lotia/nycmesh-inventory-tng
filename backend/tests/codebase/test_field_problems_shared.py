"""Every problem said beside its box is written by _described_by.html's
field_problem (Ali, 2026-11-27, inventory-tng-yb52): no other template
writes an element with a <name>-problem id, the id described_by names
in the box's aria-describedby, includes a partial for it, or prints one
of `problems` itself. A copy by hand spells that id twice, or leaves it
out, and either silently drops the problem from what a screen reader
hears on that one box. Problems that are no box's, as a page's alert
(role="alert"), take other ids and are not checked."""

import re
from typing import Final

from helpers.source import TEMPLATES, found_outside

MACRO: Final = TEMPLATES / "_described_by.html"
# Exact markup on purpose: the rule is about how templates write a box's
# problem. An element's id ending -problem, however built (a Jinja
# expression in it may hold quotes), or the partial templates once
# included for it, or one of `problems` printed, on a line that is no
# page alert.
BY_HAND: Final = re.compile(
    r"""\bid=(["'])(?:{{.*?}}|(?!\1)[^{])*-problem\1|_field_problem\.html"""
    r"""|^(?!.*\brole="alert").*?{{-?\s*problems\b""",
    re.MULTILINE,
)


def test_only_the_macro_writes_a_field_problem() -> None:
    assert found_outside(BY_HAND, MACRO) == []


def test_a_problem_written_by_hand_is_found() -> None:
    """The pattern catches each way a copy by hand was written."""
    for copy in [
        '<span class="problem" id="{{ name }}-problem">{{ problems[name] }}</span>',
        '<span class="problem" id="unit-problem">{{ problems.unit }} If…</span>',
        """<span id='{{ "size-" ~ package.id }}-problem'>""",
        '{% with name = "code" %}{% include "_field_problem.html" %}{% endwith %}',
        '<span class="problem">{{ problems.code }}</span>',
        '<span class="problem">{{- problems["code"] }}</span>',
    ]:
        assert BY_HAND.search(copy), copy
    for other in [
        '<p class="problem" id="waiting">',
        '<span class="problem" id="short-to-set">',
        '{% set refused_by = "unit-problem" %}',
        '{{ field_problem("code") }}',
        '<input id="code" aria-describedby="code-problem">',
        '{% if problems.get(name) %}<p role="alert">{{ problems[name] }}</p>{% endif %}',
    ]:
        assert not BY_HAND.search(other), other
