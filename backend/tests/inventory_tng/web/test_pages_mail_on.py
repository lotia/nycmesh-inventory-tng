"""Every page has `mail_on`, whether the server can send mail
(core/mail.can_send_mail), and offers what mails, or says it will, only
then (Ali, 2026-11-29, New York time, inventory-tng-af1x). Read here
both ways: the signed-in pages that do, sign-in and forgot. The setup page
is read both ways in test_phrases, a refused password link's page in
test_password_link_routes."""

from collections.abc import Callable
from typing import Final

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from inventory_tng.admins import paths
from inventory_tng.admins.home_routes import NO_EMAIL
from inventory_tng.site_settings.paths import SETTINGS

from helpers.mail import SentMail
from helpers.markup import read, text
from helpers.sign_in import signed_in_admin

# Each signed-in page, and what it says only with mail.
SAID_WITH_MAIL: Final[dict[str, list[str]]] = {
    paths.HOME: [str(NO_EMAIL)],
    paths.ACCOUNT: [
        "optional: lets you reset your own password",
        "Mail me when an administrator account or the sign-in settings change",
    ],
    paths.ADMINS: ["optional: lets them reset their own password"],
    SETTINGS: ["those who asked are mailed"],
}


@pytest.mark.parametrize("mail", [True, False], ids=["mail", "no mail"])
def test_signed_in_pages_offer_mail_only_with_it(
    make_client: Callable[..., TestClient], session: Session, mail: bool
) -> None:
    client = signed_in_admin(session, make_client(mailer=SentMail() if mail else None))
    for path, phrases in SAID_WITH_MAIL.items():
        shown = text(client.get(path))
        for phrase in phrases:
            assert (phrase in shown) is mail, (path, phrase)


def test_without_mail_the_hints_say_only_optional(admin_client: TestClient) -> None:
    for path in (paths.ACCOUNT, paths.ADMINS):
        page = read(admin_client.get(path).text)
        page.one("span", "optional", class_="hint")
    assert "and every administrator is told" in text(admin_client.get(SETTINGS))


@pytest.mark.parametrize("mail", [True, False], ids=["mail", "no mail"])
def test_the_sign_in_page_offers_a_reset_by_mail_only_with_it(
    make_client_without_database: Callable[..., TestClient], mail: bool
) -> None:
    client = make_client_without_database(mailer=SentMail() if mail else None)
    assert ("Forgot your password?" in text(client.get(paths.SIGN_IN))) is mail
    assert ("isn't set up here" in text(client.get(paths.FORGOT))) is not mail
