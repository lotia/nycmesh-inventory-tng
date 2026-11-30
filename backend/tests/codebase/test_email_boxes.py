"""Every email box is a text box with `inputmode="email"`, never
`type="email"` (docs/decisions/0025, inventory-tng-0nz2). The browser's
own email box refuses, in its own words, what the page's script and the
server say otherwise of, and spells a domain typed with accents in
Punycode before it is sent. A text box sends what was typed; the page's
script finds every email box by its inputmode
(frontend/src/admin/email-address.ts), and the server checks it
(web/typed_emails.py).

Every email box is written by _email_box.html's email_box, so its
attributes are spelled once.

Found: in the templates and the frontend's source, any type email; in
the templates, a box named `email` outside the macro, or the macro's own
not a text box with inputmode email."""

import re
from pathlib import Path
from typing import Final

import pytest

from inventory_tng.core.local_env import CLONE

from helpers.clone_files import holding
from helpers.source import TEMPLATES, found_in_templates, template_inputs

pytestmark = pytest.mark.clone

FRONTEND: Final = CLONE / "frontend" / "src"
MACRO: Final = TEMPLATES / "_email_box.html"
# Exact markup on purpose: the rule is about how the source writes its
# boxes, as a template, JSX or a DOM property would.
# `type` set to email by attribute, JSX, property, object key or
# setAttribute.
TYPE_EMAIL: Final = re.compile(r"""(?i)\btype["']?\s*[=:,]\s*\{?\s*["']?email\b""")


def test_no_box_is_the_browsers_email_box(clone_files: dict[Path, str]) -> None:
    assert found_in_templates(TYPE_EMAIL) == []
    sources = {
        path: text
        for path, text in clone_files.items()
        if path.is_relative_to(FRONTEND)
        and path.suffix in {".ts", ".tsx"}
        and ".test." not in path.name
    }
    assert sources
    assert holding(sources, TYPE_EMAIL) == []


def test_only_the_macro_writes_an_email_box() -> None:
    boxes = [
        (path, box)
        for path in sorted(TEMPLATES.rglob("*.html"))
        for box in template_inputs(path)
        if box.attrs.get("name") == "email"
    ]
    assert [
        f"{path.relative_to(TEMPLATES)}:{box.line}"
        for path, box in boxes
        if path != MACRO
    ] == []
    [(_, box)] = boxes
    assert box.attrs.get("type") == "text"
    assert box.attrs.get("inputmode") == "email"


def test_the_browsers_email_box_is_found() -> None:
    # Exact markup on purpose: copies as a template or JSX would write them.
    for copy in [
        '<input name="email" type="email">',
        "<input name=email type=email>",
        '<input type={"email"} />',
        'box.type = "email";',
        'box.setAttribute("type", "email");',
        '{ type: "email" }',
    ]:
        assert TYPE_EMAIL.search(copy), copy
    assert not TYPE_EMAIL.search('<input inputmode="email">')
