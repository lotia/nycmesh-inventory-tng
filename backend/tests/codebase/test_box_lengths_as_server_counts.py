"""A box limits its length only where the browser can never refuse what the
server takes (inventory-tng-6jpe). The server counts characters (code
points), after it strips and tidies what was typed; a browser's minlength
and maxlength count UTF-16 units of the text as typed, so an emoji, or a
digit of a script outside the BMP, counts twice, and spaces around it count
too. So no box has a maxlength: the server's refusal, marked on the box,
says what is too long.

The one length left is the new-password box's minlength, from the sign-in
settings: counting an emoji as two, it can only let through a password the
server then refuses, never refuse one the server takes, and it keeps what
was typed in the common case.

A box the server refuses too long text in carries its limit for the page's
script instead, which counts as the server does (inventory-tng-k3ku): put
on only by most_characters (web/text_limits.py), never written by hand.

Found: in the templates, any maxlength, and a minlength outside
_new_password.html (test_password_min_read_once.py checks it is the
setting there); a limit for the script written by hand, or a box named for
a limited field without one; in the scan, register and admin scripts, any
length set on a box."""

import re
from pathlib import Path
from typing import Final

import pytest

from inventory_tng.core.local_env import CLONE
from inventory_tng.web.text_limits import TEXT_LIMITS

from helpers.clone_files import holding
from helpers.source import (
    TEMPLATES,
    found_in_templates,
    found_outside,
    template_inputs,
)

pytestmark = pytest.mark.clone

FRONTEND: Final = CLONE / "frontend/src"
NEW_PASSWORD: Final = TEMPLATES / "admins" / "_new_password.html"
# Exact markup on purpose: the rule is about how templates write the boxes.
MAXLENGTH: Final = re.compile(r"(?i)\bmaxlength\b")
MINLENGTH: Final = re.compile(r"(?i)\bminlength\b")
# Exact markup on purpose: as above, for the pages' scripts. A JSX attribute
# or DOM property (maxLength=, box.maxLength = 5), or an attribute set by
# name (setAttribute("maxlength", ...)); not a schema's v.minLength(1).
SCRIPT_LENGTH: Final = re.compile(r"""(?i)\b(?:max|min)length\b(?:\s*=|["']\s*,)""")
# Exact markup on purpose: the attributes most_characters writes.
LIMIT_WRITTEN: Final = re.compile(
    r"(?i)\bdata-(?:most-characters|canonical|unstripped)\b"
)
# Types of box nothing is typed in, as a checkbox.
NOT_TYPED_IN: Final = {"checkbox", "radio", "hidden"}
# The names of boxes whose text the server refuses when too long.
LIMITED: Final = TEXT_LIMITS.keys() | {"alias_name", "package_name"}
# Boxes of those names the server refuses nothing too long in: a username
# or password typed to sign in, or a username to be sent a link, is only
# looked up.
UNLIMITED: Final = {
    ("admins/sign_in.html", "username"),
    ("admins/sign_in.html", "password"),
    ("admins/forgot.html", "username"),
    ("admins/recover.html", "username"),
}


def test_template_boxes_limit_length_only_where_counts_agree() -> None:
    assert found_in_templates(MAXLENGTH) == []
    assert found_outside(MINLENGTH, NEW_PASSWORD) == []


def test_a_limit_is_put_on_only_by_most_characters() -> None:
    assert found_in_templates(LIMIT_WRITTEN) == []


def test_every_box_the_server_limits_carries_its_limit() -> None:
    boxes = [
        (
            str(path.relative_to(TEMPLATES)),
            box.attrs["name"],
            "most_characters(" in box.tag,
        )
        for path in sorted(TEMPLATES.rglob("*.html"))
        for box in template_inputs(path)
        if box.attrs.get("name") in LIMITED
        and box.attrs.get("type") not in NOT_TYPED_IN
    ]
    assert {(path, name) for path, name, _ in boxes} >= UNLIMITED
    assert [
        (path, name)
        for path, name, limited in boxes
        if limited == ((path, name) in UNLIMITED)
    ] == []


def test_scripts_limit_no_length(clone_files: dict[Path, str]) -> None:
    sources = {
        path: text
        for path, text in clone_files.items()
        if path.is_relative_to(FRONTEND)
        and path.suffix in {".ts", ".tsx"}
        and ".test." not in path.name
    }
    assert sources
    assert holding(sources, SCRIPT_LENGTH) == []


def test_a_length_that_may_disagree_is_found() -> None:
    """The checks catch each way a box could be written."""
    # Exact markup on purpose: copies as a template would write them.
    for copy in [
        '<input name="name" maxlength="{{ name_max }}">',
        "<input name=name maxlength=200>",
        '<input name="name" maxLength="200">',
    ]:
        assert MAXLENGTH.search(copy), copy
    for copy in [
        '<input name="password" minlength="{{ password_min }}">',
        "<input name=password minLength=10>",
    ]:
        assert MINLENGTH.search(copy), copy
    for copy in [
        "<input maxLength={200} />",
        "box.maxLength = 200;",
        'box.setAttribute("maxlength", "200");',
        "<input minLength={10} />",
    ]:
        assert SCRIPT_LENGTH.search(copy), copy
    assert not SCRIPT_LENGTH.search("v.minLength(1)")
    # Exact markup on purpose: copies as a template would write them.
    for copy in [
        '<input name="name" data-most-characters="200">',
        "<input name=name data-canonical>",
        "<input name=password data-unstripped>",
    ]:
        assert LIMIT_WRITTEN.search(copy), copy
