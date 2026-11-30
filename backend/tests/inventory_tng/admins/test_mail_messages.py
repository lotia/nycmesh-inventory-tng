"""What each mail to administrators says (docs/decisions/0012)."""

from collections.abc import Callable

import pytest

from inventory_tng.admins import mail_messages
from inventory_tng.core.mail import Told
from inventory_tng.models.site_settings import TOTP_POLICIES, SignInSettings


@pytest.mark.parametrize("change", [0, 1, 45])
def test_the_sign_in_settings_mail_counts_each_setting_in_its_own_plural(
    change: int,
) -> None:
    settings = SignInSettings(
        totp_policy="required",
        session_days=1,
        confirm_hours=2,
        confirm_idle_minutes=1,
        account_change_minutes=change,
        password_link_minutes=5,
        password_min_characters=12,
    )
    body = mail_messages.sign_in_settings_changed(settings)("ada@example.org", 1).body
    assert f"{mail_messages.TOTP_POLICY_WORDS['required']};" in body
    assert f"{mail_messages.days(1)};" in body
    assert f"{mail_messages.hours(2)}, or {mail_messages.minutes(1)} unused" in body
    # A code each time, or within so many minutes.
    said = body.split("\n\n")[0]
    assert (f"within {mail_messages.minutes(change)};" in said) == bool(change)
    assert f"works for {mail_messages.minutes(5)} after Continue;" in said
    assert said.endswith(f"needs at least {mail_messages.characters(12)}.")
    assert body.endswith(str(mail_messages.NOT_AGREED))


def test_every_totp_policy_has_words_for_the_settings_mail() -> None:
    assert set(mail_messages.TOTP_POLICY_WORDS) == set(TOTP_POLICIES)


@pytest.mark.parametrize(
    "told",
    [mail_messages.invited, mail_messages.reset_link_made, mail_messages.restored],
)
def test_a_link_another_administrator_made_names_them_and_counts_from_sending(
    told: Callable[[str], Told],
) -> None:
    """By username, which never changes (Ali, 2026-11-29, New York time)."""
    body = told("alex")("ben@example.org", 2).body
    assert body.startswith("alex, ")
    assert "for a day after this mail was sent" in body


def test_an_invite_says_to_ignore_it_from_someone_unknown() -> None:
    body = mail_messages.invited("alex")("ben@example.org", 2).body
    assert body.endswith("If you don't know alex, ignore this mail.")


def test_an_emailed_reset_counts_its_hour_from_sending() -> None:
    body = mail_messages.reset_link("ada@example.org", 1, "https://x/").body
    assert "for an hour after this mail was sent" in body
