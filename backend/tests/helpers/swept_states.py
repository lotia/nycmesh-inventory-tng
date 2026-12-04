"""Every page the sweeps visit (helpers.swept_pages), in each state that
shows something no other does, as the server answers it: for the tests
that read rendered pages whole (across/test_boxes, test_ways_back).

The states:
- each page in each state it is worded in (swept_pages.WORDED), signed in
  as Ada, her code typed just now;
- the confirmation the devices list's Revoke selected brings up;
- each page again once her code was typed long ago, so a form that changes
  something asks for a code on it, and a page that needs one first sends
  her to confirm (followed);
- the confirmation a password change sent then brings up, which asks for
  the passwords again;
- signed out, each page in each state it is worded in
  (swept_pages.SIGNED_OUT), and the form a password link opens;
- on an app with no administrator yet, a setup and a recovery token and
  mail on: setup, recovery, and Forgot your password, which offers its
  box only with mail on.

Left out: a link's page (admins/link_made.html) as it shows when the window
for a change has closed since the link was made, a state no single request
reaches; the code box it then shows is read on the other pages above that
ask for a code."""

from collections.abc import Callable
from http import HTTPStatus
from typing import Final

from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy.orm import Session

from inventory_tng.admins import paths
from inventory_tng.devices.paths import BULK_REVOKE

from helpers.mail import SentMail
from helpers.markup import Element, read
from helpers.sign_in import confirmed_long_ago, open_link, password_link
from helpers.swept_pages import SIGNED_OUT, WORDED, Built, path

# A page's name and state, and the page.
type Shown = tuple[str, Response]
# A page's name and state, and the page read.
type Read = tuple[str, Element]
# The operator's tokens, which open setup and recovery.
TOKEN: Final = "t" * 40


def _answered(shown: list[Shown], *statuses: HTTPStatus) -> list[Shown]:
    for name, response in shown:
        assert response.status_code in statuses, name
    return shown


def _signed_in(world: Built, session: Session, client: TestClient) -> list[Shown]:
    def each(*, follow: bool = False) -> list[Shown]:
        return [
            (name, client.get(path(where, world.world), follow_redirects=follow))
            for name, where in WORDED.items()
        ]

    devices = {"device": [str(world.world.device.id)]}
    now = [*each(), ("devices to revoke", client.post(BULK_REVOKE, data=devices))]
    confirmed_long_ago(session)
    long_ago = [
        (f"{name}, code typed long ago", response)
        for name, response in each(follow=True)
    ]
    again = {"password": "x" * 20, "password_again": "x" * 20}
    asked = client.post(f"{paths.ACCOUNT}/password", data=again)
    return _answered(now + long_ago, HTTPStatus.OK) + _answered(
        [("a password change, code typed long ago", asked)], HTTPStatus.FORBIDDEN
    )


def _signed_out(world: Built, session: Session, client: TestClient) -> list[Shown]:
    client.cookies.clear()
    shown = [(where, client.get(where)) for where in SIGNED_OUT]
    for where, response in shown:
        # A password link that doesn't work, or none, says so, as not found.
        linked = where.startswith(paths.PASSWORD)
        expected = HTTPStatus.NOT_FOUND if linked else HTTPStatus.OK
        assert response.status_code == expected, where
    token = password_link(session, world.world.other_admin)
    assert open_link(client, token).status_code == HTTPStatus.SEE_OTHER
    opened = [("a password link's form", client.get(paths.PASSWORD))]
    return shown + _answered(opened, HTTPStatus.OK)


def in_world(world: Built) -> list[Shown]:
    """Each page in each state the module's docstring names on `world`,
    signed in and signed out, by name."""
    with world.visit() as (client, session):
        return _signed_in(world, session, client) + _signed_out(world, session, client)


def before_any_administrator(make_client: Callable[..., TestClient]) -> list[Shown]:
    """Setup, recovery and Forgot your password, by name, on an app with no
    administrator yet. `make_client` is conftest's, on an empty database."""
    client = make_client(setup_token=TOKEN, recovery_token=TOKEN, mailer=SentMail())
    shown = [(where, client.get(where)) for where in (paths.SETUP, paths.RECOVER)]
    shown.append((f"{paths.FORGOT}, mail on", client.get(paths.FORGOT)))
    return _answered(shown, HTTPStatus.OK)


def read_whole(shown: list[Shown]) -> list[Read]:
    """The pages `shown`, read."""
    return [(name, read(response.text)) for name, response in shown]
