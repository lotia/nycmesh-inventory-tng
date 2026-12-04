"""What each box on a rendered page carries: no browser's own email box, a
length limit only as the server counts it, and the keyboard a phone shows.

The boxes read are every box on every page the sweeps visit, in each state
helpers.swept_states names. The scan and
register pages' boxes, which their scripts make, are checked by their own
tests (frontend/src/scan/ScanPage.boxes.test.tsx,
register/RegisterPage.test.tsx); the server limits none of their text."""

from typing import Final

import pytest

from inventory_tng.admins import paths
from inventory_tng.web.text_limits import TEXT_LIMITS

from helpers.markup import Element
from helpers.swept_boxes import Box, boxes, kind
from helpers.swept_states import Read

# Each box the server limits, by its name, and the kind of its limit.
LIMITED: Final = {name: name for name in TEXT_LIMITS} | {
    "alias_name": "name",
    "package_name": "name",
}
# The boxes, by form and name, that only look a name up.
LOOKUPS: Final = {
    (paths.SIGN_IN, "username"),
    (paths.SIGN_IN, "password"),
    (paths.FORGOT, "username"),
    (paths.RECOVER, "username"),
}
# Types of box nothing is typed in.
NOT_TYPED_IN: Final = {"checkbox", "radio", "hidden"}
# The types of box a person types into whose keyboard the box must name.
TYPED: Final = {"text", "number"}
KEYBOARDS: Final = {"numeric", "decimal", "text", "email"}


@pytest.fixture
def read(swept: list[Read]) -> list[Box]:
    return boxes(swept)


def test_no_page_has_the_browsers_email_box(read: list[Box]) -> None:
    """An email address is typed in a text box with `inputmode="email"`,
    never the browser's own email box (`type="email"`; docs/decisions/0025,
    inventory-tng-0nz2). The browser's own box refuses, in its own words,
    what the page's script and the server say otherwise of, and spells a
    domain typed with accents in Punycode before it is sent. A text box
    sends what was typed; the page's script finds every email box by its
    inputmode (frontend/src/admin/email-address.ts), and the server checks
    it (web/typed_emails.py)."""
    emails = [box for _, box, _ in read if box.attrs.get("inputmode") == "email"]
    assert emails, "no email box read: the sweep reads none"
    assert [
        (name, box.attrs.get("name")) for name, box, _ in read if kind(box) == "email"
    ] == []


def carried(box: Element) -> tuple[str | None, bool, bool]:
    """The limit a box carries for the page's script, and how it counts."""
    return (
        box.attrs.get("data-most-characters"),
        "data-canonical" in box.attrs,
        "data-unstripped" in box.attrs,
    )


def test_boxes_limit_length_only_as_the_server_counts(read: list[Box]) -> None:
    """A box limits its length only as the server counts it
    (inventory-tng-6jpe, inventory-tng-k3ku). The server counts characters
    (code points), after it strips and tidies what was typed; a browser's
    maxlength counts UTF-16 units of the text as typed, so an emoji, or a
    digit of a script outside the BMP, counts twice, and the browser would
    refuse text the server takes. So no box has a maxlength. A minlength
    counts the same way, and ℃, two characters as the server spells a name,
    is one to it, so only the new-password box has one: there it can only
    let through what the server then refuses. A box whose text the server
    refuses when too long carries its limit for the page's script instead,
    which counts as the server does and holds Save back
    (web/text_limits.py, frontend/src/admin/too-long.ts).

    Which boxes the server limits, and to what, is its own table,
    text_limits.TEXT_LIMITS, by the name of each kind of box: an item's,
    an alias's and a package's names (`alias_name`, `package_name`) are
    checked as a name. The boxes that only look a name up, to sign in or
    ask for a password link (LOOKUPS), are limited by nothing and carry no
    limit, so a password set before a limit was lowered still signs in.
    Every kind of box the server limits is among the boxes read."""
    assert read, "no box read: the sweep reads none"
    assert [
        (page, box.attrs.get("name"))
        for page, box, _ in read
        if "maxlength" in box.attrs
        or (
            "minlength" in box.attrs and box.attrs.get("autocomplete") != "new-password"
        )
    ] == []
    named = [
        (page, box, (form, box.attrs.get("name", "")))
        for page, box, form in read
        if box.attrs.get("name") in LIMITED and kind(box) not in NOT_TYPED_IN
    ]
    assert {at for _, _, at in named if at in LOOKUPS} == LOOKUPS
    assert [
        (page, at)
        for page, box, at in named
        if at in LOOKUPS and carried(box) != (None, False, False)
    ] == []
    limited = [
        (page, box, LIMITED[name])
        for page, box, (form, name) in named
        if (form, name) not in LOOKUPS
    ]
    assert {limit for _, _, limit in limited} == TEXT_LIMITS.keys(), (
        "a kind of box the server limits is never read: add a page state to "
        "helpers.swept_states"
    )
    wrong = [
        (page, box.attrs.get("name"), carried(box))
        for page, box, limit in limited
        if carried(box)
        != (
            str(TEXT_LIMITS[limit].most),
            TEXT_LIMITS[limit].canonical,
            TEXT_LIMITS[limit].unstripped,
        )
    ]
    assert wrong == []


def test_every_typed_box_names_its_keyboard(read: list[Box]) -> None:
    """Every box a person types into names the keyboard a phone shows for
    it, so a box that takes only a number brings up the number keypad by
    itself (CONTRIBUTING.md, Styles; inventory-tng-krkc).

    A text box, or one of type number, has an inputmode: `numeric` (whole
    numbers), `decimal` (numbers with a decimal point), `email` (an email
    address) or `text` (anything else with letters). A type number box
    keeps its type for the browser's own checks of its limits, and has
    inputmode numeric too, as iOS shows a keypad only for that. A box whose
    type picks its keyboard, such as search or password, is left out."""
    typed = [
        (name, box)
        for name, box, _ in read
        if box.name == "textarea" or kind(box) in TYPED
    ]
    assert typed, "no box typed in read: the sweep reads none"
    wrong = [
        (name, box.attrs.get("name"), mode)
        for name, box in typed
        if (mode := box.attrs.get("inputmode")) not in KEYBOARDS
        or (kind(box) == "number" and mode != "numeric")
    ]
    assert wrong == []
