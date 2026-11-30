"""What is wrong with an email address typed into a form, an
administrator's or a volunteer's, in words: anything but plain ASCII
(docs/decisions/0025), or what email-validator does not take as an
address (models/email_addresses.py). The page's script says the same as
it is typed (frontend/src/admin/email-address.ts), never refusing what
this takes: both are tested on frontend/src/admin/email-cases.json."""

from typing import Final

from email_validator import EmailNotValidError

from inventory_tng.core.phrases import lazy_gettext
from inventory_tng.models.email_addresses import validated
from inventory_tng.web.form_problems import Problem

NOT_AN_EMAIL: Final = lazy_gettext("That doesn't look like an email address.")
# Translators: under an email box holding an accented letter, or another
# script's, which mail to it might not reach.
PLAIN_ONLY: Final = lazy_gettext(
    "Use only letters a to z without accents, digits 0 to 9, and symbols "
    "such as . + - _"
)


def email_problem(email: str) -> Problem | None:
    """What is wrong with `email`, stripped; nothing if it is empty, as
    every email box is optional."""
    if not email:
        return None
    if not email.isascii():
        return Problem(PLAIN_ONLY, "not_valid")
    try:
        validated(email)
    except EmailNotValidError:
        return Problem(NOT_AN_EMAIL, "not_valid")
    return None
