"""An authenticator's TOTP codes (admins/authenticator_totp.py)."""

from datetime import UTC, datetime, timedelta
from typing import Final

import pytest

from inventory_tng.admins import accounts, authenticator_totp

from helpers.other_digits import SCRIPTS
from helpers.sign_in import TIME_STEP, code

NOW: Final = datetime(2026, 11, 2, 12, tzinfo=UTC)
# What authenticator apps expect: RFC 6238's digits and seconds, and a key
# of 160 bits, as RFC 4226 recommends, in base32's five bits a character.
RFC_6238_DIGITS: Final = 6
RFC_6238_SECONDS: Final = 30
KEY_OF_160_BITS: Final = 160 // 5


def test_a_code_a_step_either_side_is_accepted() -> None:
    key = authenticator_totp.new_totp_key()
    for offset in (-30, 30):
        typed = code(key, NOW + timedelta(seconds=offset))
        assert authenticator_totp.accepted_step(key, typed, None, NOW) is not None
    stale = code(key, NOW - timedelta(seconds=90))
    if stale != code(key, NOW):
        assert authenticator_totp.accepted_step(key, stale, None, NOW) is None


# A key whose code is the same for two neighbouring steps, found by asking
# pyotp for this key's codes step by step until two in a row matched.
REPEATING_KEY: Final = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
REPEATED_AT_STEP: Final = 59_141_677


def test_a_code_used_for_the_earlier_of_two_steps_it_matches_is_refused() -> None:
    now = accounts.step_time(REPEATED_AT_STEP)
    typed = code(REPEATING_KEY, now)
    assert code(REPEATING_KEY, now - TIME_STEP) == typed
    earlier = REPEATED_AT_STEP - 1
    assert authenticator_totp.accepted_step(REPEATING_KEY, typed, None, now) == earlier
    assert authenticator_totp.accepted_step(REPEATING_KEY, typed, earlier, now) is None


@pytest.mark.parametrize("script", SCRIPTS)
def test_a_code_typed_in_another_scripts_digits_is_accepted(
    script: dict[int, str],
) -> None:
    """Read as 0-9, as the scan page reads them (inventory-tng-1sb9): \\d
    took them as a code, which pyotp then never matched."""
    key = authenticator_totp.new_totp_key()
    typed = code(key, NOW)
    other = f"{typed[:3]} {typed[3:]}".translate(script)
    assert authenticator_totp.totp_code(other) == typed
    assert authenticator_totp.accepted_step(key, other, None, NOW) is not None


def test_no_decimal_digit_is_no_code() -> None:
    assert authenticator_totp.totp_code("12345²") is None


def test_pyotps_defaults_are_what_apps_and_the_page_expect() -> None:
    # Read from pyotp, so an upgrade that changed them would change the
    # codes taken and the keys made without a word: the sign-in page says
    # "6-digit", and authenticator apps expect what RFC 6238 and RFC 4226 say.
    assert authenticator_totp.TOTP_DIGITS == RFC_6238_DIGITS
    assert authenticator_totp.TOTP_INTERVAL == RFC_6238_SECONDS
    assert authenticator_totp.TOTP_KEY_LENGTH == KEY_OF_160_BITS
    assert authenticator_totp.is_totp_key(authenticator_totp.new_totp_key())
