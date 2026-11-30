"""The longest text each kind of box takes, as the server's check counts it,
and the attributes that tell the page's script so (inventory-tng-k3ku).

Every check counts characters (code points) of what was typed with the
spaces around it stripped (str.strip), but a new password's, which keeps
them; a name's and an over-recorded
package's words are counted as models.names.canonical spells them, so
℃ is two and an accent typed apart from its letter none. The page's
script counts the same way (frontend/src/admin/too-long.ts), says once a
box holds too much, and holds Save back until it fits (hold-refused.ts).
The server still refuses what is too long, so a page without scripts
works as before.

A search is cut to its longest (web/listing.py SEARCH_MAX), never refused,
so no search box carries a limit."""

from dataclasses import dataclass
from typing import Final

from markupsafe import Markup

from inventory_tng.models.admins import (
    AUTHENTICATOR_NAME_LENGTH,
    PASSWORD_MAX,
    USERNAME_LENGTH,
)
from inventory_tng.models.email_addresses import EMAIL_MAX
from inventory_tng.models.names import NAME_MAX
from inventory_tng.models.stock import OVER_RECORDED_WORDS_MAX


@dataclass(frozen=True)
class TextLimit:
    """At most `most` characters, stripped unless `unstripped`, and
    `canonical`: counted as models.names.canonical spells them."""

    most: int
    canonical: bool = False
    unstripped: bool = False


# Each kind of box, by the check that refuses it:
# name: web/forms.name_problem, for anything named; an item's, an alias's
#   or a package's before a reading rule respells it
#   (catalogue/forms.item_name_problem), as the page knows no rules, and
#   one stored, sent back as it is, not counted;
# label: devices/forms.label_problem, a code's or a device's name;
# words: stock/forms.why_problem, an over-recorded package put right
#   another way;
# authenticator_name: admins/accounts.authenticator_name_problem;
# username: admins/accounts.username_problem;
# email: web/typed_emails.email_problem, which says an ASCII address too
#   long is not one, and one with any other character that only plain
#   letters are taken;
# password: admins/accounts.password_problems, a new password's.
TEXT_LIMITS: Final = {
    "name": TextLimit(NAME_MAX, canonical=True),
    "label": TextLimit(NAME_MAX),
    "words": TextLimit(OVER_RECORDED_WORDS_MAX, canonical=True),
    "authenticator_name": TextLimit(AUTHENTICATOR_NAME_LENGTH[1]),
    "username": TextLimit(USERNAME_LENGTH[1]),
    "email": TextLimit(EMAIL_MAX),
    "password": TextLimit(PASSWORD_MAX, unstripped=True),
}


def most_characters(kind: str) -> Markup:
    """A box's attributes for the longest text of `kind` (TEXT_LIMITS):
    `{{ most_characters("name") }}` inside its tag (a global of the
    templates, web/pages.py). A kind not in the table is a KeyError, so a
    page using one fails its test."""
    limit = TEXT_LIMITS[kind]
    attributes = Markup(' data-most-characters="{}"').format(limit.most)
    if limit.canonical:
        attributes += Markup(" data-canonical")
    if limit.unstripped:
        attributes += Markup(" data-unstripped")
    return attributes
