"""Registration codes and devices from the browser
(devices/devices_routes.py, codes_list_page.py)."""

import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from http import HTTPStatus

from babel.messages.catalog import Catalog
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from inventory_tng.core.phrases import compiled, speaking
from inventory_tng.devices import devices
from inventory_tng.devices.devices_routes import revoke_many_title
from inventory_tng.devices.forms import (
    AFTER_FROM,
    CODES_MAX,
    DAYS_MAX,
    USES_MAX,
    codes_problem,
    days_problem,
    uses_problem,
)
from inventory_tng.devices.paths import BULK_REVOKE, CODES, DEVICE_LIST, DEVICES
from inventory_tng.models.devices import Device, RegistrationCode
from inventory_tng.models.names import NAME_MAX
from inventory_tng.models.site_settings import SiteSettings
from inventory_tng.web.forms import up_to

from helpers.client_apps import app_of
from helpers.devices import new_device
from helpers.markup import (
    Element,
    addresses,
    box_values,
    button,
    forms,
    hidden_fields,
    links,
    options,
    read,
    row_links,
    sorted_columns,
    text,
    words_on,
)
from helpers.rows import history
from helpers.sign_in import confirmed_long_ago, single_use


def posted_phrase(client: TestClient, path: str, **form: str) -> tuple[Response, str]:
    """Sends a form that makes codes; the response, and the first phrase
    shown, or "" for none."""
    made = client.post(path, data=single_use(**form))
    shown = read(made.text).all("*", class_="key")
    return made, shown[0].text if shown else ""


def make_code(client: TestClient, **form: str) -> tuple[Response, str]:
    return posted_phrase(
        client, CODES, **({"uses": "2", "days": "1", "label": "Open day"} | form)
    )


def test_making_a_code_shows_it_once(
    admin_client: TestClient, session: Session
) -> None:
    made, phrase = make_code(admin_client)
    assert made.status_code == HTTPStatus.OK
    assert made.headers["cache-control"] == "no-store"
    page = text(made)
    assert "Shown only now." in page
    assert read(made.text).all("svg")
    assert f"/register?code={phrase}" in page
    # Ready to print: one sheet, with where to type the phrase.
    shown = read(made.text)
    assert len(shown.all("*", class_="print-sheet")) == 1
    typed = [
        s for s in shown.all("strong") if s.text.endswith("://testserver/register")
    ]
    assert len(typed) == 1
    code = session.scalars(select(RegistrationCode)).one()
    assert (code.label, code.max_uses) == ("Open day", 2)
    assert (history(session, "registration_code", code.id)[0].actor or "").startswith(
        "admin:"
    )
    # Listed afterwards, without the phrase.
    listed = text(admin_client.get(DEVICES))
    assert "Open day" in listed
    assert phrase not in listed


def test_a_code_made_here_registers_a_phone(
    admin_client: TestClient,
    session: Session,
    make_client: Callable[..., TestClient],
) -> None:
    _, phrase = make_code(admin_client)
    phone = make_client(app_of(admin_client), address="192.0.2.50")
    registered = phone.post("/api/devices", json={"code": phrase})
    assert registered.status_code == HTTPStatus.CREATED
    code = session.scalars(select(RegistrationCode)).one()
    page = text(admin_client.get(f"{CODES}/{code.id}"))
    assert "1 of 2 used" in page
    assert "192.0.2.50" in page


def test_limits_on_a_code(admin_client: TestClient) -> None:
    for form, problem in (
        ({"uses": "0"}, uses_problem(500)),
        ({"uses": "many"}, uses_problem(500)),
        ({"days": "91"}, days_problem(90)),
        ({"label": "x" * (NAME_MAX + 1)}, up_to(NAME_MAX)),
    ):
        refused, _ = make_code(admin_client, **form)
        assert refused.status_code == HTTPStatus.BAD_REQUEST
        assert str(problem) in text(refused)


def test_revoking_a_code_and_a_device(
    admin_client: TestClient, session: Session
) -> None:
    _, phrase = make_code(admin_client)
    device, _ = devices.register(session, phrase, "192.0.2.51")
    code = session.scalars(select(RegistrationCode)).one()
    done = admin_client.post(f"{CODES}/{code.id}/revoke")
    assert done.headers["location"] == f"{CODES}/{code.id}?notice=code_revoked"
    assert code.revoked_at is not None
    assert device.revoked_at is None  # Its devices stay registered.
    done = admin_client.post(f"{DEVICES}/{device.id}/revoke")
    assert done.headers["location"] == f"{DEVICES}/{device.id}?notice=device_revoked"
    session.refresh(device)
    assert device.revoked_at is not None


def test_a_code_is_revoked_after_a_confirmation(
    admin_client: TestClient, session: Session
) -> None:
    make_code(admin_client)
    code = session.scalars(select(RegistrationCode)).one()
    path = f"{CODES}/{code.id}"
    assert ("get", f"{path}/revoke") in forms(admin_client.get(path).text)
    asked = admin_client.get(f"{path}/revoke")
    assert asked.status_code == HTTPStatus.OK
    words = words_on(asked.text)
    assert "Once revoked, Open day registers no more devices" in words
    assert "danger" in button(asked.text, "Revoke").classes
    assert ("Keep it", path) in links(asked.text)
    assert code.revoked_at is None  # Only its button revokes.
    admin_client.post(f"{path}/revoke")
    assert admin_client.get(f"{path}/revoke").status_code == HTTPStatus.NOT_FOUND
    assert (
        admin_client.get(f"{CODES}/999999/revoke").status_code == HTTPStatus.NOT_FOUND
    )


def test_changes_here_ask_for_a_fresh_code(
    admin_client: TestClient, session: Session
) -> None:
    confirmed_long_ago(session)
    asked, _ = make_code(admin_client)
    assert asked.status_code == HTTPStatus.FORBIDDEN
    assert "needs a fresh" in text(asked)
    assert session.scalars(select(RegistrationCode)).first() is None


def test_up_to_four_codes_are_made_together_on_one_sheet(
    admin_client: TestClient,
    session: Session,
    make_client: Callable[..., TestClient],
) -> None:
    """Alike, each with its own phrase, printed two by two (Ali,
    2026-11-19)."""
    count = 4
    made = admin_client.post(
        CODES, data=single_use(uses="1", days="1", label="Training", count=str(count))
    )
    assert made.status_code == HTTPStatus.OK
    shown = read(made.text)
    phrases = [key.text for key in shown.all("p", class_="key")]
    assert len(set(phrases)) == count
    (sheet,) = shown.all("*", class_="print-sheet")
    assert "code-sheet" in sheet.classes
    cards = sheet.all("*", class_="print-card")
    assert len(cards) == count
    codes = session.scalars(select(RegistrationCode)).all()
    assert [(c.label, c.max_uses) for c in codes] == [("Training", 1)] * 4
    # Alike but for their numbers, so a lost one can be told apart.
    assert all(any(f"Code {c.id}" in card.text for card in cards) for c in codes)
    assert len({c.expires_at for c in codes}) == 1
    for n, phrase in enumerate(phrases):
        phone = make_client(app_of(admin_client), address=f"192.0.2.{60 + n}")
        assert (
            phone.post("/api/devices", json={"code": phrase}).status_code
            == HTTPStatus.CREATED
        )


def test_one_code_fills_its_sheet(admin_client: TestClient) -> None:
    made, _ = make_code(admin_client)
    (sheet,) = read(made.text).all("*", class_="print-sheet")
    assert "code-sheet" not in sheet.classes
    assert not sheet.all("*", class_="print-card")


def test_how_many_codes_is_limited(admin_client: TestClient, session: Session) -> None:
    for count in ("0", "5", "many"):
        refused, _ = make_code(admin_client, count=count)
        assert refused.status_code == HTTPStatus.BAD_REQUEST
        assert str(codes_problem(4)) in text(refused)
    assert session.scalars(select(RegistrationCode)).first() is None


def test_the_code_form_offers_its_limits(admin_client: TestClient) -> None:
    """Each box and its hint say the most the form takes."""
    page = admin_client.get(DEVICES)
    limits = {"uses": USES_MAX, "days": DAYS_MAX, "count": CODES_MAX}
    boxes = {box.attrs.get("name"): box for box in read(page.text).all("input")}
    assert {name: boxes[name].attrs["max"] for name in limits} == {
        name: str(most) for name, most in limits.items()
    }
    assert f"alike, up to {CODES_MAX}, printed on one sheet" in text(page)


def make_another(client: TestClient, code_id: int) -> tuple[Response, str]:
    return posted_phrase(client, f"{CODES}/{code_id}/another")


def test_another_like_a_code_has_what_it_has_left(
    admin_client: TestClient, session: Session
) -> None:
    """In place of a lost printout: a new phrase, the uses left, the same
    expiry and label (Ali, 2026-11-19). The old one registers until
    revoked."""
    _, phrase = make_code(admin_client, uses="3")
    devices.register(session, phrase, "192.0.2.52")
    old = session.scalars(select(RegistrationCode)).one()
    path = f"{CODES}/{old.id}"
    assert ("post", f"{path}/another") in forms(admin_client.get(path).text)
    made, other = make_another(admin_client, old.id)
    assert made.status_code == HTTPStatus.OK
    assert made.headers["cache-control"] == "no-store"
    assert other
    assert other != phrase
    assert path in [to for _, to in links(made.text)]  # Back to the old one.
    new = session.scalars(
        select(RegistrationCode).where(RegistrationCode.id != old.id)
    ).one()
    assert (new.label, new.max_uses, new.uses) == ("Open day", 2, 0)
    assert new.expires_at == old.expires_at
    assert (history(session, "registration_code", new.id)[0].actor or "").startswith(
        "admin:"
    )
    devices.register(session, other, "192.0.2.53")
    devices.register(session, phrase, "192.0.2.54")


def test_another_is_offered_while_a_code_has_uses_and_time_left(
    admin_client: TestClient, session: Session
) -> None:
    """Revoked too, as revoking the lost one may come first."""
    _, phrase = make_code(admin_client, uses="1")
    code = session.scalars(select(RegistrationCode)).one()
    path = f"{CODES}/{code.id}"
    admin_client.post(f"{path}/revoke")
    assert ("post", f"{path}/another") in forms(admin_client.get(path).text)
    code.revoked_at = None
    devices.register(session, phrase, "192.0.2.55")
    for _ in ("used up", "expired"):
        assert ("post", f"{path}/another") not in forms(admin_client.get(path).text)
        refused = admin_client.post(f"{path}/another", data=single_use())
        assert refused.headers["location"] == path
        assert session.scalars(select(RegistrationCode)).all() == [code]
        code.uses, code.expires_at = 0, datetime.now(UTC) - timedelta(minutes=1)
        session.flush()
    assert (
        admin_client.post(f"{CODES}/999999/another").status_code == HTTPStatus.NOT_FOUND
    )


def test_another_asks_for_a_fresh_code_and_is_made_once(
    admin_client: TestClient, session: Session
) -> None:
    make_code(admin_client)
    code = session.scalars(select(RegistrationCode)).one()
    form = single_use()
    assert (
        admin_client.post(f"{CODES}/{code.id}/another", data=form).status_code
        == HTTPStatus.OK
    )
    again = admin_client.post(f"{CODES}/{code.id}/another", data=form)
    assert again.status_code == HTTPStatus.CONFLICT
    it_and_another = 2
    assert len(session.scalars(select(RegistrationCode)).all()) == it_and_another
    confirmed_long_ago(session)
    asked, _ = make_another(admin_client, code.id)
    assert asked.status_code == HTTPStatus.FORBIDDEN
    assert len(session.scalars(select(RegistrationCode)).all()) == it_and_another


def test_unknown_codes_and_devices_are_not_found(admin_client: TestClient) -> None:
    assert admin_client.get(f"{CODES}/999999").status_code == HTTPStatus.NOT_FOUND
    assert (
        admin_client.post(f"{CODES}/999999/revoke").status_code == HTTPStatus.NOT_FOUND
    )
    assert (
        admin_client.post(f"{DEVICES}/999999/revoke").status_code
        == HTTPStatus.NOT_FOUND
    )


# Every device, filtered, and revoking many at once (ph9)


def device_at(session: Session, at: datetime) -> Device:
    """A registered device, as if registered `at`."""
    device, _ = new_device(session)
    device.created_at = at
    session.flush()
    return device


def test_devices_are_listed_by_when_they_registered(
    admin_client: TestClient, session: Session
) -> None:
    """Since is typed in the site's time zone (America/New_York here)."""
    old = device_at(session, datetime(2026, 11, 1, 12, tzinfo=UTC))
    new = device_at(session, datetime(2026, 11, 5, 12, tzinfo=UTC))
    listed = text(admin_client.get(DEVICE_LIST, params={"since": "2026-11-03T00:00"}))
    assert f"Device {new.id}" in listed
    assert f"Device {old.id}" not in listed
    by_code = admin_client.get(
        DEVICE_LIST, params={"code": str(old.registration_code_id)}
    )
    assert f"Device {old.id}" in text(by_code)
    assert f"Device {new.id}" not in text(by_code)
    bad = admin_client.get(DEVICE_LIST, params={"since": "soon", "code": "x"})
    assert bad.status_code == HTTPStatus.BAD_REQUEST
    assert "A date and time" in text(bad)
    assert "A code's number" in words_on(bad.text)


def test_revoking_the_ticked_ones_asks_first(
    admin_client: TestClient, session: Session
) -> None:
    """With how many, then only those ticked that the filter still matches."""
    a = device_at(session, datetime(2026, 11, 5, 12, tzinfo=UTC))
    b = device_at(session, datetime(2026, 11, 5, 13, tzinfo=UTC))
    kept = device_at(session, datetime(2026, 11, 5, 14, tzinfo=UTC))
    old = device_at(session, datetime(2026, 11, 1, 12, tzinfo=UTC))
    form = single_use(since="2026-11-03T00:00", code="", state="current")
    ticked = form | {"device": [str(a.id), str(b.id), str(old.id)]}
    asked = admin_client.post(BULK_REVOKE, data=ticked)
    assert revoke_many_title(2) in text(asked)
    assert a.revoked_at is None
    done = admin_client.post(BULK_REVOKE, data=ticked | {"sure": "yes"})
    assert done.status_code == HTTPStatus.SEE_OTHER
    assert "notice=devices_revoked" in done.headers["location"]
    assert a.revoked_at is not None
    assert b.revoked_at is not None
    assert kept.revoked_at is None
    # Out of the filter: not revoked, though ticked.
    assert old.revoked_at is None
    # Sent again: those ticked are revoked already, so nothing is done again.
    again = admin_client.post(BULK_REVOKE, data=ticked | {"sure": "yes"})
    assert again.headers["location"].startswith(DEVICE_LIST)
    nothing = admin_client.post(BULK_REVOKE, data=form)
    assert nothing.headers["location"].startswith(DEVICE_LIST)


def test_one_device_is_asked_about_in_the_singular(
    admin_client: TestClient, session: Session
) -> None:
    a = device_at(session, datetime(2026, 11, 5, 12, tzinfo=UTC))
    asked = admin_client.post(BULK_REVOKE, data=single_use(device=str(a.id)))
    assert revoke_many_title(1) in text(asked)


def test_a_date_past_what_a_time_holds_is_refused(admin_client: TestClient) -> None:
    refused = admin_client.get(DEVICE_LIST, params={"since": "9999-12-31T23:59"})
    assert refused.status_code == HTTPStatus.BAD_REQUEST


def test_the_devices_page_links_to_every_device(admin_client: TestClient) -> None:
    assert DEVICE_LIST in addresses(admin_client.get(DEVICES).text)


def test_revoked_and_all_devices_are_listed_too(
    admin_client: TestClient, session: Session
) -> None:
    current = device_at(session, datetime(2026, 11, 5, 12, tzinfo=UTC))
    gone = device_at(session, datetime(2026, 11, 5, 13, tzinfo=UTC))
    devices.revoke_device(session, gone.id)
    # Revoking it again finds no current device.
    assert not devices.revoke_device(session, gone.id)
    revoked = text(admin_client.get(DEVICE_LIST, params={"state": "revoked"}))
    assert f"Device {gone.id}" in revoked
    assert f"Device {current.id}" not in revoked
    every = text(admin_client.get(DEVICE_LIST, params={"state": "all"}))
    assert f"Device {gone.id}" in every
    assert f"Device {current.id}" in every
    # Nothing current among those ticked: nothing revoked, nothing counted.
    none = devices.revoke_devices(
        session, devices.DeviceFilter(), [gone.id], datetime.now(UTC)
    )
    assert none == 0


def test_a_bulk_revoke_is_sent_once(admin_client: TestClient, session: Session) -> None:
    """Its key spent, the same form names a device still current: refused."""
    a = device_at(session, datetime(2026, 11, 5, 12, tzinfo=UTC))
    b = device_at(session, datetime(2026, 11, 5, 13, tzinfo=UTC))
    form = single_use(sure="yes")
    assert (
        admin_client.post(BULK_REVOKE, data=form | {"device": str(a.id)}).status_code
        == HTTPStatus.SEE_OTHER
    )
    again = admin_client.post(BULK_REVOKE, data=form | {"device": str(b.id)})
    assert again.status_code == HTTPStatus.CONFLICT
    assert b.revoked_at is None


def test_a_bulk_revoke_sent_again_goes_back_to_the_list_as_it_was(
    admin_client: TestClient, session: Session
) -> None:
    """Its way back, from the list and from the page asking first, is the
    list in the view it was sent from: so says the page answering it sent
    again, by its route or, the window closed, before a code is asked for
    (inventory-tng-v57l)."""
    a = device_at(session, datetime(2026, 11, 5, 12, tzinfo=UTC))
    b = device_at(session, datetime(2026, 11, 5, 13, tzinfo=UTC))
    listed = f"{DEVICE_LIST}?sort=used&per=25"
    page = admin_client.get(listed)
    assert page.status_code == HTTPStatus.OK
    assert ("back", listed) in hidden_fields(page.text)
    form = single_use(sort="used", per="25", back=listed)
    asked = admin_client.post(BULK_REVOKE, data=form | {"device": str(a.id)})
    assert ("back", listed) in hidden_fields(asked.text)
    assert ("Keep them", listed) in links(asked.text)
    sure = form | {"sure": "yes"}
    done = admin_client.post(BULK_REVOKE, data=sure | {"device": str(a.id)})
    assert done.status_code == HTTPStatus.SEE_OTHER
    for closed in (False, True):
        if closed:
            confirmed_long_ago(session)
        again = admin_client.post(BULK_REVOKE, data=sure | {"device": str(b.id)})
        assert again.status_code == HTTPStatus.CONFLICT, closed
        assert ("Go back", listed) in links(again.text), closed
    assert b.revoked_at is None


def test_each_device_has_a_page_reached_from_both_lists(
    admin_client: TestClient, session: Session
) -> None:
    device, _ = new_device(session)
    link = (device.name, f"{DEVICES}/{device.id}")
    assert link in links(admin_client.get(DEVICE_LIST).text)
    assert link in links(
        admin_client.get(f"{CODES}/{device.registration_code_id}").text
    )
    page = admin_client.get(f"{DEVICES}/{device.id}").text
    assert f"{CODES}/{device.registration_code_id}" in addresses(page)
    assert "Revoke this device" in words_on(page)
    assert admin_client.get(f"{DEVICES}/999999").status_code == HTTPStatus.NOT_FOUND


def test_naming_a_device(admin_client: TestClient, session: Session) -> None:
    device, _ = new_device(session)
    path = f"{DEVICES}/{device.id}"
    version = str(device.edit_version)
    done = admin_client.post(path, data={"label": " Store tablet ", "version": version})
    assert done.headers["location"] == f"{path}?notice=saved"
    session.refresh(device)
    assert device.label == "Store tablet"
    # A form shown before that save is refused, not undoing it.
    stale = admin_client.post(path, data={"label": "Old", "version": version})
    assert stale.status_code == HTTPStatus.CONFLICT
    long = admin_client.post(
        path, data={"label": "x" * (NAME_MAX + 1), "version": str(device.edit_version)}
    )
    assert long.status_code == HTTPStatus.BAD_REQUEST
    # Blank, it goes by its number again.
    admin_client.post(path, data={"label": "", "version": str(device.edit_version)})
    session.refresh(device)
    assert device.label is None
    assert (
        admin_client.post(f"{DEVICES}/999999", data={"label": "x"}).status_code
        == HTTPStatus.NOT_FOUND
    )


def test_a_device_is_revoked_after_a_confirmation(
    admin_client: TestClient, session: Session
) -> None:
    device, _ = new_device(session)
    path = f"{DEVICES}/{device.id}"
    asked = read(admin_client.get(f"{path}/revoke").text)
    assert "danger" in button(asked, "Revoke").classes
    assert ("Keep it", path) in links(asked)
    assert device.revoked_at is None
    admin_client.post(f"{path}/revoke")
    session.refresh(device)
    assert device.revoked_at is not None
    # Revoked: read only, and not asked about again.
    page = admin_client.get(path).text
    assert read(page).all("span", "Revoked", class_="tag")
    assert "Revoke this device" not in page
    assert not read(page).all("button", "Save")
    assert admin_client.get(f"{path}/revoke").status_code == HTTPStatus.NOT_FOUND
    refused = admin_client.post(
        path, data={"label": "Lost", "version": str(device.edit_version)}
    )
    assert refused.status_code == HTTPStatus.CONFLICT


def listed_ids(page: str | Element) -> list[int]:
    """The devices a list shows, in its order."""
    return [
        int(found[1])
        for _, href in links(page)
        if (found := re.fullmatch(rf"{re.escape(DEVICES)}/(\d+)", href))
    ]


def test_devices_are_listed_between_two_times(
    admin_client: TestClient, session: Session
) -> None:
    """In the site's zone (America/New_York, UTC-5 in November); the end
    takes in the whole minute it names."""
    before = device_at(session, datetime(2026, 11, 5, 13, 59, tzinfo=UTC))
    first = device_at(session, datetime(2026, 11, 5, 14, 0, tzinfo=UTC))
    last = device_at(session, datetime(2026, 11, 5, 15, 30, 59, tzinfo=UTC))
    after = device_at(session, datetime(2026, 11, 5, 15, 31, tzinfo=UTC))
    window = {"since": "2026-11-05T09:00", "until": "2026-11-05T10:30"}
    listed = admin_client.get(DEVICE_LIST, params=window)
    page = text(listed)
    shown = listed_ids(listed.text)
    assert first.id in shown
    assert last.id in shown
    assert before.id not in shown
    assert after.id not in shown
    assert f"{len(shown)} listed" in page
    backwards = {"since": "2026-11-05T10:30", "until": "2026-11-05T09:00"}
    refused = admin_client.get(DEVICE_LIST, params=backwards)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert str(AFTER_FROM) in text(refused)
    bad = admin_client.get(DEVICE_LIST, params={"until": "later"})
    assert bad.status_code == HTTPStatus.BAD_REQUEST


def test_devices_are_sorted_by_registered_or_last_used(
    admin_client: TestClient, session: Session
) -> None:
    early = device_at(session, datetime(2026, 11, 5, 12, tzinfo=UTC))
    late = device_at(session, datetime(2026, 11, 5, 13, tzinfo=UTC))
    early.last_seen_at = datetime(2026, 11, 6, 12, tzinfo=UTC)
    late.last_seen_at = datetime(2026, 11, 5, 13, tzinfo=UTC)
    session.flush()
    window = {"since": "2026-11-05T07:00", "until": "2026-11-05T08:00"}

    def order(sort: str, way: str = "") -> list[int]:
        asked = window | {"sort": sort, "order": way}
        page = admin_client.get(DEVICE_LIST, params=asked).text
        return [i for i in listed_ids(page) if i in (early.id, late.id)]

    assert order("") == [late.id, early.id]
    assert order("registered") == [late.id, early.id]
    assert order("registered", "asc") == [early.id, late.id]
    assert order("used") == [early.id, late.id]
    assert order("used", "asc") == [late.id, early.id]
    assert order("nonsense", "sideways") == [late.id, early.id]
    # The headings sort, the filter kept, and say how it is sorted now:
    # newest registered first, so pressed again, oldest first.
    page = admin_client.get(DEVICE_LIST, params=window).text
    kept = f"{DEVICE_LIST}?since=2026-11-05T07%3A00&until=2026-11-05T08%3A00"
    assert sorted_columns(page) == [
        ("descending", "Registered", f"{kept}&sort=registered&order=asc")
    ]
    assert f"{kept}&sort=used" in addresses(page)


def test_devices_come_in_pages_of_the_size_asked(
    admin_client: TestClient, session: Session
) -> None:
    """Pages of 25, 50, 100 or All, not a cap (Ali, 2026-11-15,
    inventory-tng-qwb); the filter kept, and cleared by Clear."""
    start = datetime(2026, 11, 7, 12, tzinfo=UTC)
    made = [device_at(session, start + timedelta(minutes=n)) for n in range(26)]
    window = {"since": "2026-11-07T07:00", "until": "2026-11-07T08:00"}
    listed = admin_client.get(DEVICE_LIST, params=window)
    assert len(listed_ids(listed.text)) == len(made)
    assert "26 listed." in text(listed)
    listed = admin_client.get(DEVICE_LIST, params=window | {"per": "25"})
    page = text(listed)
    assert listed_ids(listed.text) == [d.id for d in reversed(made)][:25]
    assert "26 listed." in page
    assert "Page 1 of 2" in page
    # Revoke selected reaches this page's alone, and says so.
    assert "Every current one on this page is selected" in page
    shown = read(admin_client.get(DEVICE_LIST, params=window | {"per": "25"}).text)
    (offer,) = [
        p
        for p in shown.all("p")
        if p.text.endswith("Show All to revoke those on the other pages too.")
    ]
    show_all = offer.one("a", "Show All").attrs["href"]
    assert re.fullmatch(rf"{DEVICE_LIST}\?.*per=all", show_all)
    second = read(
        admin_client.get(DEVICE_LIST, params=window | {"per": "25", "page": "2"}).text
    )
    assert listed_ids(second) == [made[0].id]
    # Revoking from a page keeps its page and size.
    assert ("per", "25") in hidden_fields(second)
    assert ("page", "2") in hidden_fields(second)
    every = admin_client.get(DEVICE_LIST, params=window | {"per": "all"}).text
    assert len(listed_ids(every)) == len(made)
    assert "Every current one listed is selected" in words_on(every)
    assert "other pages" not in words_on(every)
    # Clear drops the filter, not the size.
    assert ("Clear", f"{DEVICE_LIST}?per=all") in links(every)


def test_a_revoke_keeps_the_window_and_sort(
    admin_client: TestClient, session: Session
) -> None:
    device = device_at(session, datetime(2026, 11, 5, 12, tzinfo=UTC))
    form = single_use(
        since="2026-11-05T06:00",
        until="2026-11-05T08:00",
        code="",
        state="current",
        sort="used",
    )
    asked = admin_client.post(BULK_REVOKE, data=form | {"device": str(device.id)})
    assert "2026-11-05T08:00" in box_values(asked.text, "until")
    assert "used" in box_values(asked.text, "sort")
    done = admin_client.post(
        BULK_REVOKE, data=form | {"device": str(device.id), "sure": "yes"}
    )
    assert "until=2026-11-05T08%3A00" in done.headers["location"]
    assert "sort=used" in done.headers["location"]
    new_device(session)
    page = text(admin_client.get(DEVICE_LIST))
    assert "Every current one listed is selected: clear any to keep." in page
    assert "Revoke selected" in page


def test_an_end_at_the_last_minute_there_is_lists_without_an_end(
    admin_client: TestClient, session: Session
) -> None:
    """In UTC, the last minute a time holds has no minute after it."""
    session.get_one(SiteSettings, 1).time_zone = "UTC"
    session.flush()
    device = device_at(session, datetime(2026, 11, 5, 12, tzinfo=UTC))
    listed = admin_client.get(DEVICE_LIST, params={"until": "9999-12-31T23:59"})
    assert listed.status_code == HTTPStatus.OK
    assert device.id in listed_ids(listed.text)


def test_codes_sort_filter_by_state_and_come_in_pages(
    admin_client: TestClient, session: Session
) -> None:
    """Newest first unless a heading sorts them; filtered by state (open,
    used up, expired, revoked: the words the table shows); in pages of 25,
    50, 100 or all (Ali, 2026-11-15, inventory-tng-qwb)."""
    at = datetime.now(UTC)
    made: dict[str, RegistrationCode] = {}
    for label, uses, days, revoked in (
        ("Bravo", 0, 3, False),
        ("Alpha", 2, 2, False),
        ("Charlie", 0, -1, False),
        ("Delta", 0, 1, True),
    ):
        code, _phrase = devices.create_code(
            session, max_uses=2, lifetime=timedelta(days=1), label=label
        )
        code.uses = uses
        code.expires_at = at + timedelta(days=days)
        code.created_at = at - timedelta(days=len(made))
        code.revoked_at = at if revoked else None
        made[label] = code
    session.commit()

    def listed(**query: str) -> list[str]:
        page = admin_client.get(DEVICES, params=query).text
        return row_links(page, CODES)

    assert listed() == ["Bravo", "Alpha", "Charlie", "Delta"]
    assert listed(sort="code") == ["Alpha", "Bravo", "Charlie", "Delta"]
    assert listed(sort="code", order="desc") == ["Delta", "Charlie", "Bravo", "Alpha"]
    assert listed(sort="state") == ["Charlie", "Bravo", "Delta", "Alpha"]
    # By the state's words in the language spoken, not English.
    catalogue = Catalog()
    catalogue.add("Expired", "Verfallen")
    with speaking(compiled(catalogue)):
        assert listed(sort="state") == ["Bravo", "Delta", "Alpha", "Charlie"]
    assert listed(sort="used", order="desc")[0] == "Alpha"
    assert listed(sort="until") == ["Charlie", "Delta", "Alpha", "Bravo"]
    assert listed(state="open") == ["Bravo"]
    assert listed(state="used up") == ["Alpha"]
    assert listed(state="expired") == ["Charlie"]
    assert listed(state="revoked") == ["Delta"]
    assert listed(state="lost") == listed()
    assert listed(state="usable") == listed()
    page = read(admin_client.get(DEVICES, params={"state": "expired"}).text)
    assert ("open", "Open", False) in options(page)
    assert ("expired", "Expired", True) in options(page)
    assert ("Clear", DEVICES) in links(page)
    assert ("Until", f"{DEVICES}?state=expired&sort=until") in links(page)
    before, more, per_page = len(listed()), 26, 25
    for number in range(more):
        devices.create_code(
            session, max_uses=1, lifetime=timedelta(days=1), label=f"More {number}"
        )
    session.commit()
    paged = admin_client.get(DEVICES, params={"per": str(per_page)}).text
    assert len(row_links(paged, CODES)) == per_page
    assert "Page 1 of 2" in paged
    assert len(listed(per="all")) == before + more


def test_a_refused_code_draws_the_list_again_as_it_was(
    admin_client: TestClient, session: Session
) -> None:
    """The form making codes sends the codes list's view, so a setting
    refused comes back above the same filter and page, sorted as it was;
    sent again, it goes back to that view too (inventory-tng-ue1e)."""
    for number in range(30):
        devices.create_code(
            session, max_uses=1, lifetime=timedelta(days=1), label=f"Kept {number:03}"
        )
    session.commit()
    view = "state=open&sort=code&per=25&page=2"
    page = admin_client.get(f"{DEVICES}?{view}").text
    assert ("post", f"{CODES}?{view}") in forms(page)
    refused, _ = posted_phrase(admin_client, f"{CODES}?{view}", uses="0", days="1")
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert str(uses_problem(500)) in text(refused)
    assert "Page 2 of 2" in text(refused)
    assert row_links(refused.text, CODES) == row_links(page, CODES)
    assert ("post", f"{CODES}?{view}") in forms(refused.text)
    assert ("back", f"{DEVICES}?{view}") in hidden_fields(refused.text)
    sent = single_use(uses="1", days="1")
    assert admin_client.post(f"{CODES}?{view}", data=sent).status_code == HTTPStatus.OK
    again = admin_client.post(f"{CODES}?{view}", data=sent)
    assert again.status_code == HTTPStatus.CONFLICT
    assert ("Go back", f"{DEVICES}?{view}") in links(again.text)
