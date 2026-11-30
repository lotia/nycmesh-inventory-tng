"""The settings page: how the scan page behaves
(site_settings/site_settings_routes.py)."""

from collections.abc import Callable
from datetime import UTC, datetime
from http import HTTPStatus
from typing import Final

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from structlog.testing import capture_logs

from inventory_tng.admins import activity, mail_messages
from inventory_tng.core.masking import is_secret_name
from inventory_tng.models.names import NAME_MAX
from inventory_tng.models.site_settings import (
    NAME_CHECK_MINUTES,
    PASSWORD_MIN_CHARACTERS,
    ScanSettings,
    SignInSettings,
    SiteSettings,
)
from inventory_tng.models.stock import AdjustmentReason
from inventory_tng.site_settings.forms import REASON_TAKEN, whole_minutes
from inventory_tng.site_settings.paths import SETTINGS
from inventory_tng.web.forms import PICK_A_ZONE

from helpers.mail import SentMail
from helpers.markup import (
    Element,
    box_values,
    described_and_invalid,
    hidden_fields,
    marked,
    options,
    read,
    text,
)
from helpers.rows import add, history, shown
from helpers.sign_in import confirmed_long_ago, new_admin, sign_in_with, with_code


def test_shows_and_changes_the_name_check(
    admin_client: TestClient, session: Session
) -> None:
    page = admin_client.get(SETTINGS).text
    assert box_values(page, "name_check_minutes") == ["15"]
    scan = session.get_one(ScanSettings, 1)
    minutes = 30
    form = {"name_check_minutes": str(minutes), "scan_version": shown(scan)}
    done = admin_client.post(f"{SETTINGS}/scan", data=form)
    assert (
        done.headers["location"]
        == f"{SETTINGS}?notice=settings_saved&section=scan-page#scan-page"
    )
    assert session.get_one(ScanSettings, 1).name_check_minutes == minutes
    change = history(session, "scan_settings")[-1]
    assert (change.actor or "").startswith("admin:")
    # The scan page reads it with the catalogue.
    assert "within ten minutes" in text(admin_client.get(done.headers["location"]))


@pytest.mark.parametrize("typed", ["", "-1", "soon", "1441"])
def test_refuses_what_is_not_minutes(
    admin_client: TestClient, session: Session, typed: str
) -> None:
    form = {
        "name_check_minutes": typed,
        "scan_version": shown(session.get_one(ScanSettings, 1)),
    }
    refused = admin_client.post(f"{SETTINGS}/scan", data=form)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert whole_minutes(*NAME_CHECK_MINUTES) in refused.text


def test_zero_never_asks(admin_client: TestClient, session: Session) -> None:
    form = {
        "name_check_minutes": "0",
        "scan_version": shown(session.get_one(ScanSettings, 1)),
    }
    admin_client.post(f"{SETTINGS}/scan", data=form)
    assert session.get_one(ScanSettings, 1).name_check_minutes == 0


# Signing in and the time zone


SIGN_IN_FORM: Final = {
    "totp_policy": "optional",
    "session_days": "3",
    "confirm_hours": "12",
    "confirm_idle_minutes": "30",
    "account_change_minutes": "5",
    "password_link_minutes": "7",
    "password_min_characters": "12",
}


def test_every_sign_in_setting_is_said_and_logged() -> None:
    """A setting added without its activity words would be left out of the
    activity list unsaid; one whose name reads as a secret (such as
    password_min_characters) would be masked in the log and refused by the
    fresh-code page (masking.NOT_SECRETS)."""
    settings = {
        column.name
        for column in SignInSettings.__table__.columns
        if column.name not in {"id", "created_at", "edit_version"}
    }
    assert settings == set(activity.SETTING_WORDS)
    assert [name for name in settings if is_secret_name(name)] == []


def test_sign_in_settings_change_and_everyone_is_told(
    make_client: Callable[..., TestClient], session: Session, sent_mail: SentMail
) -> None:
    """Mailed to those who asked; in the feed, with what changed, for all."""
    client = make_client(mailer=sent_mail)
    _, key = new_admin(session, email="ada@example.org", activity_mail=True)
    new_admin(session, "ben", email="ben@example.org", activity_mail=True)
    new_admin(session, "carol", activity_mail=True)  # No address: not mailed.
    new_admin(session, "dan", email="dan@example.org")  # Never asked.
    sign_in_with(client, key=key)
    version = shown(session.get_one(SignInSettings, 1))
    done = client.post(
        f"{SETTINGS}/sign-in", data=SIGN_IN_FORM | {"sign_in_version": version}
    )
    assert (
        done.headers["location"] == f"{SETTINGS}?notice=saved&section=sign-in#sign-in"
    )
    settings = session.get_one(SignInSettings, 1)
    assert (
        settings.totp_policy,
        settings.session_days,
        settings.confirm_hours,
        settings.confirm_idle_minutes,
        settings.account_change_minutes,
        settings.password_link_minutes,
        settings.password_min_characters,
    ) == ("optional", 3, 12, 30, 5, 7, 12)
    assert sorted(m.to for m in sent_mail) == ["ada@example.org", "ben@example.org"]
    assert sent_mail[0] == mail_messages.sign_in_settings_changed(settings)(
        sent_mail[0].to, sent_mail[0].admin_id
    )
    assert (history(session, "sign_in_settings")[-1].actor or "").startswith("admin:")
    # And in the feed, for carol and dan, old values and new, in the
    # page's order.
    assert activity.recent(session)[0].words == (
        "ada changed the sign-in settings: TOTP from required to optional, "
        "sessions from 7 days to 3 days, a code for a sensitive change from "
        "24 hours to 12 hours, how long a code lasts unused from 60 minutes "
        "to 30 minutes, the code for changing another administrator from 30 "
        "minutes to 5 minutes, a password link's form from 5 minutes to "
        "7 minutes, and the shortest new password from 10 characters to 12 "
        "characters"
    )


@pytest.mark.parametrize(
    ("field", "typed"),
    [
        ("totp_policy", "sometimes"),
        ("session_days", "0"),
        ("session_days", "401"),
        ("confirm_hours", "lots"),
        ("confirm_idle_minutes", ""),
        ("session_days", "²"),
        ("confirm_hours", "9" * 5000),
        ("password_link_minutes", "1"),
        ("password_link_minutes", "31"),
        # Never below 8 (Ali, 2026-11-29, New York time), nor past the
        # longest password taken.
        ("password_min_characters", "7"),
        ("password_min_characters", "257"),
    ],
)
def test_sign_in_settings_refuse_what_cannot_be(
    admin_client: TestClient, session: Session, field: str, typed: str
) -> None:
    version = shown(session.get_one(SignInSettings, 1))
    form = SIGN_IN_FORM | {field: typed, "sign_in_version": version}
    refused = admin_client.post(f"{SETTINGS}/sign-in", data=form)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert session.get_one(SignInSettings, 1).totp_policy == "required"


def test_the_password_links_minutes_say_their_limits(admin_client: TestClient) -> None:
    """From 2 to 30 (Ali, 2026-11-29, New York time), on the page as in its check."""
    page = read(admin_client.get(SETTINGS).text)
    box = page.one("input", name="password_link_minutes")
    assert (box.get("min"), box.get("max"), box.get("value")) == ("2", "30", "5")
    assert "minutes, from 2 to 30, even past the link's own time" in page.text


def test_the_shortest_password_says_its_least_and_default(
    admin_client: TestClient,
) -> None:
    """10 by default, never below 8, and the page says both (Ali,
    2026-11-29, New York time)."""
    page = read(admin_client.get(SETTINGS).text)
    box = page.one("input", name="password_min_characters")
    assert (box.get("min"), box.get("max"), box.get("value")) == ("8", "256", "10")
    assert "characters; 10 by default, and never fewer than 8." in page.text


def test_the_shortest_password_may_be_8(
    admin_client: TestClient, session: Session
) -> None:
    version = shown(session.get_one(SignInSettings, 1))
    form = SIGN_IN_FORM | {"password_min_characters": "8", "sign_in_version": version}
    done = admin_client.post(f"{SETTINGS}/sign-in", data=form)
    assert done.status_code == HTTPStatus.SEE_OTHER
    least = session.get_one(SignInSettings, 1).password_min_characters
    assert least == PASSWORD_MIN_CHARACTERS[0]


def test_refused_totp_policy_radios_are_tied_to_their_problem(
    admin_client: TestClient, session: Session
) -> None:
    """Its problem follows the radios' labels, so each radio is described
    by it and marked invalid; unrefused, neither (Ali, 2026-11-26,
    inventory-tng-l361)."""
    radios = read(admin_client.get(SETTINGS).text).all("input", name="totp_policy")
    assert {described_and_invalid(each) for each in radios} == {(None, None)}
    version = shown(session.get_one(SignInSettings, 1))
    form = SIGN_IN_FORM | {"totp_policy": "sometimes", "sign_in_version": version}
    refused = read(admin_client.post(f"{SETTINGS}/sign-in", data=form).text)
    radios = refused.all("input", name="totp_policy")
    tied = {described_and_invalid(each) for each in radios}
    assert tied == {("totp_policy-problem", "true")}
    assert refused.one("*", id="totp_policy-problem").text


def test_a_refused_reason_rename_is_tied_to_its_problem(
    admin_client: TestClient, session: Session
) -> None:
    """Its problem follows its form, so only that reason's box is described
    by it and marked invalid (Ali, 2026-11-26, inventory-tng-l361)."""
    given = add(session, AdjustmentReason(name="Given away"))
    other = add(session, AdjustmentReason(name="Donated"))
    form = {"name": "Donated", "version": shown(given), "action": "rename"}
    refused = admin_client.post(f"{SETTINGS}/reasons/{given.id}", data=form)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    page = read(refused.text)

    def box(reason: AdjustmentReason) -> Element:
        return page.one("form", action=f"{SETTINGS}/reasons/{reason.id}").one(
            "input", name="name"
        )

    problem = f"reason_{given.id}-problem"
    assert marked({"given": box(given), "other": box(other)}) == (
        {"given": problem, "other": None},
        ["given"],
    )
    assert page.one("*", id=problem).text == str(REASON_TAKEN)


def test_a_refused_reason_rename_keeps_the_name_typed(
    admin_client: TestClient, session: Session
) -> None:
    """Refused for its own problem, its box holds what was typed, and
    another reason's its stored name; refused as changed since shown, the
    page is shown as it is now, its box holding the name stored
    (inventory-tng-jlsi, inventory-tng-ryjv)."""
    given = add(session, AdjustmentReason(name="Given away"))
    other = add(session, AdjustmentReason(name="Lent out"))
    add(session, AdjustmentReason(name="Donated"))
    form = {"name": "Donated", "version": shown(given), "action": "rename"}
    path = f"{SETTINGS}/reasons/{given.id}"

    def names(page: str) -> list[list[str | None]]:
        whole = read(page)
        return [
            box_values(whole.one("form", action=f"{SETTINGS}/reasons/{each}"), "name")
            for each in (given.id, other.id)
        ]

    refused = admin_client.post(path, data=form)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert names(refused.text) == [["Donated"], ["Lent out"]]
    given.name = "Gifted"
    session.flush()
    stale = admin_client.post(path, data=form | {"name": "Dropped"})
    assert stale.status_code == HTTPStatus.CONFLICT
    assert names(stale.text) == [["Gifted"], ["Lent out"]]


@pytest.mark.parametrize("typed", ["  Donated  ", '"<b>' + "x" * NAME_MAX])
def test_a_refused_new_reason_keeps_the_name_typed(
    admin_client: TestClient, session: Session, typed: str
) -> None:
    """Refused as taken or too long, the New reason box holds what was
    typed, trimmed and escaped; added, the page comes back with it empty
    (inventory-tng-ikx2)."""
    add(session, AdjustmentReason(name="Donated"))
    path = f"{SETTINGS}/reasons"

    def new_box(page: str) -> list[str | None]:
        return box_values(read(page).one("form", action=path), "name")

    refused = admin_client.post(path, data={"name": typed})
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert new_box(refused.text) == [typed.strip()]
    assert (
        admin_client.post(path, data={"name": "Lent out"}).status_code
        == HTTPStatus.SEE_OTHER
    )
    assert new_box(admin_client.get(SETTINGS).text) == [""]


@pytest.mark.parametrize("typed", ["Borrowed", "x" * (NAME_MAX + 1)])
def test_a_refused_bring_back_shows_the_name_stored(
    admin_client: TestClient, session: Session, typed: str
) -> None:
    """Refused as another current reason has its name, a Bring it back
    shows the reason's stored name, not what was typed in its box: it did
    not use it, and the box kept would refuse it again
    (inventory-tng-jlsi)."""
    given = add(session, AdjustmentReason(name="Lent out"))
    given.retired_at = datetime.now(UTC)
    add(session, AdjustmentReason(name="Lent out"))
    form = {"name": typed, "version": shown(given), "action": "restore"}
    refused = admin_client.post(f"{SETTINGS}/reasons/{given.id}", data=form)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert text(refused).count(str(REASON_TAKEN)) == 1
    box = read(refused.text).one("form", action=f"{SETTINGS}/reasons/{given.id}")
    assert box_values(box, "name") == ["Lent out"]


@pytest.mark.parametrize("typed", ["", "Donated", "x" * (NAME_MAX + 1), "℃" * NAME_MAX])
def test_retire_and_bring_back_ignore_the_name_box(
    admin_client: TestClient, session: Session, typed: str
) -> None:
    """Retire and Bring it back do not use the name in the box, so are
    never refused for it, blank, taken or too long; a rename with the same
    name is (inventory-tng-j4ao)."""
    given = add(session, AdjustmentReason(name="Lent out"))
    add(session, AdjustmentReason(name="Donated"))
    path = f"{SETTINGS}/reasons/{given.id}"

    def send(action: str) -> int:
        form = {"name": typed, "version": shown(given), "action": action}
        return admin_client.post(path, data=form).status_code

    assert send("retire") == HTTPStatus.SEE_OTHER
    assert given.retired_at is not None
    assert send("restore") == HTTPStatus.SEE_OTHER
    assert given.retired_at is None
    assert given.name == "Lent out"
    if typed:  # A blank rename keeps the name stored.
        assert send("rename") == HTTPStatus.BAD_REQUEST
        assert given.name == "Lent out"


def test_sign_in_settings_ask_for_a_fresh_code(
    admin_client: TestClient, session: Session
) -> None:
    confirmed_long_ago(session)
    asked = admin_client.post(f"{SETTINGS}/sign-in", data=SIGN_IN_FORM)
    assert asked.status_code == HTTPStatus.FORBIDDEN
    assert session.get_one(SignInSettings, 1).totp_policy == "required"


def test_sign_in_settings_go_on_through_the_confirm_page(
    admin_client: TestClient, session: Session
) -> None:
    """Only a password typed is asked for again: the settings' own fields
    are carried, though the log masker masks their values (inventory-tng-pem)."""
    confirmed_long_ago(session)
    version = shown(session.get_one(SignInSettings, 1))
    form = SIGN_IN_FORM | {"sign_in_version": version}
    asked = admin_client.post(f"{SETTINGS}/sign-in", data=form)
    assert asked.status_code == HTTPStatus.FORBIDDEN
    assert not read(asked.text).all("input", autocomplete="new-password")  # None.
    carried = dict(hidden_fields(asked.text))
    assert carried == form
    done = admin_client.post(f"{SETTINGS}/sign-in", data=with_code(session, **carried))
    assert (
        done.headers["location"] == f"{SETTINGS}?notice=saved&section=sign-in#sign-in"
    )
    settings = session.get_one(SignInSettings, 1)
    assert (settings.totp_policy, settings.session_days) == ("optional", 3)


def test_the_time_zone(admin_client: TestClient, session: Session) -> None:
    page = admin_client.get(SETTINGS).text
    assert (None, "America/New_York", True) in options(page)
    site = session.get_one(SiteSettings, 1)
    form = {"time_zone": "Europe/London", "site_version": shown(site)}
    done = admin_client.post(f"{SETTINGS}/site", data=form)
    assert (
        done.headers["location"]
        == f"{SETTINGS}?notice=site_saved&section=time-zone#time-zone"
    )
    assert session.get_one(SiteSettings, 1).time_zone == "Europe/London"
    with capture_logs() as logs:
        again = admin_client.post(
            f"{SETTINGS}/site", data=form | {"site_version": shown(site)}
        )
    assert (
        again.headers["location"]
        == f"{SETTINGS}?notice=site_saved&section=time-zone#time-zone"
    )
    assert not any(line["event"] == "site time zone changed" for line in logs)
    form = {"time_zone": "Mars/Olympus", "site_version": shown(site)}
    refused = admin_client.post(f"{SETTINGS}/site", data=form)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert str(PICK_A_ZONE) in refused.text


def test_saving_the_same_sign_in_settings_tells_nobody(
    make_client: Callable[..., TestClient], session: Session, sent_mail: SentMail
) -> None:
    client = make_client(mailer=sent_mail)
    _, key = new_admin(session, email="ada@example.org")
    sign_in_with(client, key=key)
    same = SIGN_IN_FORM | {"totp_policy": "required", "session_days": "7"}
    same |= {"confirm_hours": "24", "confirm_idle_minutes": "60"}
    same |= {"account_change_minutes": "30", "password_link_minutes": "5"}
    same |= {"password_min_characters": "10"}
    same |= {"sign_in_version": shown(session.get_one(SignInSettings, 1))}
    assert (
        client.post(f"{SETTINGS}/sign-in", data=same).status_code
        == HTTPStatus.SEE_OTHER
    )
    assert list(sent_mail) == []


def test_a_zone_set_elsewhere_still_shows(
    admin_client: TestClient, session: Session
) -> None:
    session.get_one(SiteSettings, 1).time_zone = "UTC"
    session.flush()
    assert (None, "UTC", True) in options(admin_client.get(SETTINGS).text)
