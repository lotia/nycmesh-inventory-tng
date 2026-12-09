"""An authenticator's TOTP key and its codes: making a key, the link and
the typed form an app reads it from, and checking a code.
Sealing keys at rest is admins/sealed_totp_keys.py's job.

Only established calls here (AGENTS.md rule 3): pyotp makes TOTP keys and
checks codes.
"""

import re
from datetime import datetime
from typing import Final

import pyotp
from pyotp.exceptions import OTPVerificationError

from inventory_tng.core.phrases import BRAND
from inventory_tng.core.typed_digits import ascii_digits

# pyotp's own defaults, which authenticator apps expect: a code's digits,
# the seconds each code lasts, and a key's base32 characters. The sign-in
# page's label names the digits (templates/admins/_totp_fields.html),
# and test_authenticator_totp.py pins all three, so an upgrade cannot change
# them unseen. Read from a TOTP of a throwaway key, used for nothing else.
_DEFAULTS: Final = pyotp.TOTP(pyotp.random_base32())
TOTP_DIGITS: Final = _DEFAULTS.digits
TOTP_INTERVAL: Final = _DEFAULTS.interval
TOTP_KEY_LENGTH: Final = len(_DEFAULTS.secret)
TOTP_CODE: Final = re.compile(rf"[0-9]{{{TOTP_DIGITS}}}")
TOTP_KEY: Final = re.compile(rf"[A-Z2-7]{{{TOTP_KEY_LENGTH}}}")
# A key for typing by hand is shown in groups of this many characters, to
# read out and type more easily.
KEY_GROUP: Final = 4
# What authenticator apps show beside the account.
ISSUER: Final = BRAND


def new_totp_key() -> str:
    return pyotp.random_base32()


def is_totp_key(key: str) -> bool:
    """A key as new_totp_key() makes them, sent back by a form."""
    return TOTP_KEY.fullmatch(key) is not None


def totp_link(key: str, username: str) -> str:
    """The otpauth:// link an authenticator app reads from the QR code."""
    return pyotp.TOTP(key).provisioning_uri(name=username, issuer_name=ISSUER)


def grouped(text: str, size: int, separator: str) -> str:
    """ "ABCD EFGH ...": easier to read out and type than one long run."""
    return separator.join(text[i : i + size] for i in range(0, len(text), size))


def key_for_typing(key: str) -> str:
    """For apps that cannot scan."""
    return grouped(key, KEY_GROUP, " ")


def totp_code(typed: str) -> str | None:
    """The code's digits as 0-9, if that is what was typed, in any script and
    spaces aside; else it may be a recovery code."""
    code = ascii_digits(re.sub(r"\s", "", typed))
    return code if TOTP_CODE.fullmatch(code) else None


def accepted_step(
    key: str, typed: str, last_step: int | None, now: datetime
) -> int | None:
    """The time step `typed` is the code for, within one step either side of
    now and later than last_step; None if none.

    pyotp gives the earliest step the code matches. When the same digits are
    the code for two of the three steps (about one in a million) and the
    earlier was used already, the code is refused rather than taken for the
    later step: the safer answer."""
    code = totp_code(typed)
    if code is None:
        return None
    try:
        step = pyotp.TOTP(key).verify_and_get_timecode(
            code, for_time=now, valid_window=1
        )
    except OTPVerificationError:
        return None
    if last_step is not None and step <= last_step:
        return None
    return step
