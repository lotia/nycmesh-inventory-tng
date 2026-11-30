"""Every box a new password is typed in is written by _new_password.html's
new_password_boxes, with its Show passwords button (Ali, 2026-11-29, New
York time, inventory-tng-i2ut): no other template writes a new-password
box or a data-show-passwords button. A copy by hand would leave its page
without the button, or with one that shows only some of its boxes."""

import re
from typing import Final

from helpers.source import TEMPLATES, found_outside

MACRO: Final = TEMPLATES / "admins" / "_new_password.html"
# Exact markup on purpose: the rule is about how templates write the boxes.
BY_HAND: Final = re.compile(r"""autocomplete=["']?new-password|data-show-passwords""")


def test_only_the_macro_writes_a_new_password_box() -> None:
    assert found_outside(BY_HAND, MACRO) == []


def test_a_box_written_by_hand_is_found() -> None:
    """The pattern catches each way a copy by hand was written."""
    for copy in [
        '<input name="password" type="password" autocomplete="new-password">',
        "<input name='{{ name }}' autocomplete='new-password' required>",
        '<button type="button" data-show-passwords hidden>Show</button>',
    ]:
        assert BY_HAND.search(copy), copy
    assert not BY_HAND.search(
        '<input name="password" type="password" autocomplete="current-password">'
    )
