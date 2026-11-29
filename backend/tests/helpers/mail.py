"""Stand-in mailers, and mail as a site sets it up."""

from typing import Final, override

from fastapi import BackgroundTasks

from inventory_tng.core.mail import Mailer, Message, Notifier
from inventory_tng.core.settings import MailConfig

# Mail as a site sets it up, for apps given a mailer. Links start here.
SITE_MAIL: Final = MailConfig(
    host="smtp.example.org",
    site_url="https://inventory.example.org",
    sender="inventory@example.org",
)


class SentMail(list[Message]):
    """A stand-in mailer: what would have gone out."""

    def send(self, message: Message) -> None:
        self.append(message)


class FailingMail(Mailer):
    """A stand-in mailer whose every send fails with `error`."""

    def __init__(self, error: Exception) -> None:
        self.error = error

    @override
    def send(self, message: Message) -> None:
        raise self.error


# A notifier with no mail set up: what an account change is told with
# where its test does not read the mail.
NO_MAIL: Final = Notifier(None, BackgroundTasks())
