"""How an email address is kept, on an administrator or a volunteer: plain
ASCII only, before and after the @ (docs/decisions/0025), at most
EMAIL_MAX characters, held by a CHECK constraint (email_check), and in
the spelling email-validator gives it (EmailAddress). What a form says of
one typed is web/typed_emails.py."""

from typing import Final

from email_validator import EmailNotValidError, ValidatedEmail, validate_email
from sqlalchemy import CheckConstraint
from sqlalchemy.orm import validates

# The longest address, in characters: the most a mail server need take
# (RFC 5321's path less its angle brackets), and email-validator's own.
EMAIL_MAX: Final = 254


def validated(email: str) -> ValidatedEmail:
    """`email` as email-validator reads it, or EmailNotValidError: syntax
    only, never DNS, and no internationalized local part. A special-use
    domain, such as .test or localhost, is refused, so tests use
    example.org. It still takes an internationalized domain, so a caller
    refuses anything but ASCII first (str.isascii)."""
    return validate_email(email, check_deliverability=False, allow_smtputf8=False)


def email_check() -> CheckConstraint:
    """A table's `email`, if any, as plain ASCII with one @ and nothing
    blank either side, and at most EMAIL_MAX characters: in UTF-8, a
    character outside ASCII takes more than one byte."""
    return CheckConstraint(
        "email ~ '^[^@[:space:]]+@[^@[:space:]]+$'"
        " AND octet_length(email) = length(email)"
        f" AND length(email) <= {EMAIL_MAX}",
        name="email",
    )


class EmailAddress:
    """A row with an `email`: kept in the ASCII form email-validator spells
    it (`ascii_email`: the domain in lower case, the local part as typed
    but for a role name, such as postmaster), however it is set. One
    email-validator refuses is kept as it is, for the CHECK constraint or
    the form's check to refuse."""

    @validates("email")
    def _spelt(self, _key: str, value: str | None) -> str | None:
        if value is None or not value.isascii():
            return value
        try:
            return validated(value).ascii_email or value
        except EmailNotValidError:
            return value
