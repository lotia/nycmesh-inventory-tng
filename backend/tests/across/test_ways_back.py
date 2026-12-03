"""Every page with a danger button has a way back marked data-settle, so
the page's script ignores taps as it loads and an ignored one lands on that
way back, never on the danger button: the second tap of the double tap that
brought the page up changes nothing (docs/decisions/0019, Actions and
Double taps; frontend/src/admin/settle-on-load.ts).

The pages read are every page the sweeps visit (helpers.swept_pages.PAGES),
each in each state it is worded in, signed in or signed out, and the
confirmation the devices list's Revoke selected brings up, which only a
form's POST shows. Among them are the confirmations to remove an
authenticator, recount an item in a new unit, close an open package, revoke
a label, merge a volunteer, revoke a device, devices or a registration code,
and reset an administrator."""

from collections.abc import Iterator
from http import HTTPStatus

import pytest

from inventory_tng.devices.paths import BULK_REVOKE

from helpers.markup import read
from helpers.swept_pages import SIGNED_OUT, WORDED, Built, built, path


@pytest.fixture(scope="module")
def world(migrated_template: str) -> Iterator[Built]:
    with built(migrated_template, 0) as world:
        yield world


def test_every_page_with_a_danger_button_has_a_way_back_marked_to_settle(
    world: Built,
) -> None:
    with world.visit() as (client, _):
        signed_in = [
            (name, client.get(path(where, world.world)))
            for name, where in WORDED.items()
        ]
        devices = {"device": [str(world.world.device.id)]}
        signed_in.append(("devices to revoke", client.post(BULK_REVOKE, data=devices)))
        client.cookies.clear()
        signed_out = [(where, client.get(where)) for where in SIGNED_OUT]
    for name, response in signed_in:
        assert response.status_code == HTTPStatus.OK, name
    for where, response in signed_out:
        # A password link that doesn't work says so, as not found.
        assert response.status_code in {HTTPStatus.OK, HTTPStatus.NOT_FOUND}, where
    read_all = [
        (name, read(response.text)) for name, response in signed_in + signed_out
    ]
    dangerous = [
        (name, page) for name, page in read_all if page.all("*", class_="danger")
    ]
    assert dangerous, "no page with a danger button read: the sweep reads none"
    # The script settles on the first element marked, whatever its value.
    without_way_back = [
        name
        for name, page in dangerous
        if (first := page.select_one("[data-settle]")) is None
        or first.name != "a"
        or not first.get("href")
    ]
    assert without_way_back == []
