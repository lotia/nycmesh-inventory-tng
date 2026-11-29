"""Open packages reported used up (8i4.133.5, 8i4.133.6): volunteers
report one, a batch sent again is compared with the reports it sent, and
administrators confirm or clear reports, or close one directly."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from http import HTTPStatus
from typing import Final

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from inventory_tng.models.catalogue import ItemPackage
from inventory_tng.models.stock import AdjustmentReason, LedgerTransaction, OpenPackage
from inventory_tng.stock import balance, needs_action
from inventory_tng.stock.counts import adjustment_reasons
from inventory_tng.stock.ledger import (
    Entry,
    Form,
)
from inventory_tng.stock.open_packages import open_packages, used_up_routes

from helpers.api_json import as_sent
from helpers.markup import button, forms, links, read, text, words_on
from helpers.package_forms import quantities_by_form
from helpers.rows import add
from helpers.sign_in import new_admin_id
from helpers.stock import URL, Spools, cut, report

# Volunteers report an open package used up (8i4.133.5).


def test_a_cut_reports_its_open_package_used_up_and_it_is_offered_no_more(
    registered_client: TestClient, session: Session, spools: Spools
) -> None:
    made = spools.opened()
    batch = spools.place.batch(lines=[cut(made, "305")], used_up=[str(made.key)])
    assert (
        registered_client.post(URL, json=as_sent(batch)).status_code
        == HTTPStatus.CREATED
    )
    assert registered_client.post(URL, json=as_sent(batch)).status_code == HTTPStatus.OK
    session.refresh(made)
    assert made.reported_by_volunteer_id == spools.place.volunteer.id
    assert made.reported_at is not None
    listed = registered_client.get("/api/catalogue").json()["openPackages"]
    assert made.id not in [entry["id"] for entry in listed]
    # Its metres stay in stock: no adjustment is written.
    assert not session.scalars(
        select(LedgerTransaction).where(LedgerTransaction.kind == "adjustment")
    ).first()


# A batch sent again is compared with the reports it sent (inventory-tng-ckl).


# The reports sent first and again, of two open packages, a key nobody
# made, and (cutting) whether the batch is a cut from the first, else a report.


REPORTS_CHANGED: Final = {
    "added": ("12", "12x", False),
    "removed": ("12", "1", False),
    "swapped": ("12", "1x", False),
    "none_before": ("", "1", True),
    "none_after": ("1", "", True),
}


@pytest.mark.parametrize(
    ("first", "again", "cutting"), REPORTS_CHANGED.values(), ids=list(REPORTS_CHANGED)
)
def test_a_batch_sent_again_with_other_reports_is_refused(
    registered_client: TestClient, spools: Spools, first: str, again: str, cutting: bool
) -> None:
    one = spools.opened()
    keys = {"1": one.key, "2": spools.opened().key, "x": uuid.uuid4()}
    batch = spools.place.batch(lines=[cut(one, "5")]) if cutting else report(spools)

    def reporting(marks: str) -> dict[str, object]:
        return batch | {"used_up": [str(keys[mark]) for mark in marks]}

    assert (
        registered_client.post(URL, json=as_sent(reporting(first))).status_code
        == HTTPStatus.CREATED
    )
    response = registered_client.post(URL, json=as_sent(reporting(again)))
    assert (response.status_code, response.json()["reason"]) == (
        HTTPStatus.CONFLICT,
        "key_reused",
    )


def test_a_batch_sent_again_with_its_reports_in_another_order_is_replayed(
    registered_client: TestClient, session: Session, spools: Spools
) -> None:
    one, two = spools.opened(), spools.opened()
    first = report(spools, used_up=[one.key, two.key])
    saved = registered_client.post(URL, json=as_sent(first))
    assert saved.status_code == HTTPStatus.CREATED
    again = first | {"used_up": [str(two.key), str(one.key)]}
    replayed = registered_client.post(URL, json=as_sent(again))
    assert (replayed.status_code, replayed.json()) == (HTTPStatus.OK, saved.json())
    # Kept as sent.
    written = session.get_one(LedgerTransaction, saved.json()["transactionId"])
    assert written.used_up == [one.key, two.key]


def test_a_report_sent_again_after_it_was_cleared_is_replayed(
    admin_client: TestClient,
    registered_client: TestClient,
    session: Session,
    spools: Spools,
) -> None:
    """What the batch said, not what became of its package since."""
    made = spools.opened()
    sent = report(spools, used_up=[made.key])
    saved = registered_client.post(URL, json=as_sent(sent))
    assert saved.status_code == HTTPStatus.CREATED
    cleared = admin_client.post(f"{USED_UP}/{made.id}/clear")
    assert cleared.status_code == HTTPStatus.SEE_OTHER
    replayed = registered_client.post(URL, json=as_sent(sent))
    assert (replayed.status_code, replayed.json()) == (HTTPStatus.OK, saved.json())
    # Replayed, not reported again.
    session.refresh(made)
    assert made.reported_at is None


def test_a_report_of_one_reported_already_sent_again_is_replayed(
    registered_client: TestClient, session: Session, spools: Spools
) -> None:
    """Reported by someone else first, so this batch reported nothing."""
    made = reported(session, spools)
    sent = report(spools, used_up=[made.key])
    saved = registered_client.post(URL, json=as_sent(sent))
    assert saved.status_code == HTTPStatus.CREATED
    replayed = registered_client.post(URL, json=as_sent(sent))
    assert (replayed.status_code, replayed.json()) == (HTTPStatus.OK, saved.json())


def test_the_button_reports_one_alone(
    registered_client: TestClient, session: Session, spools: Spools
) -> None:
    made = spools.opened()
    sent = report(spools, used_up=[made.key])
    response = registered_client.post(URL, json=as_sent(sent))
    assert response.status_code == HTTPStatus.CREATED
    written = session.get_one(LedgerTransaction, response.json()["transactionId"])
    assert (written.kind, written.from_location_id) == ("report", spools.store.id)
    session.refresh(made)
    reported_at = made.reported_at
    assert reported_at is not None
    # Reported again, by another batch: as it was.
    again = sent | {"key": str(uuid.uuid4())}
    assert (
        registered_client.post(URL, json=as_sent(again)).status_code
        == HTTPStatus.CREATED
    )
    session.refresh(made)
    assert made.reported_at == reported_at


def test_a_report_that_cannot_be_is_refused(
    registered_client: TestClient, spools: Spools
) -> None:
    unknown = report(spools, used_up=[uuid.uuid4()])
    response = registered_client.post(URL, json=as_sent(unknown))
    assert response.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    assert [(p["loc"][1:], p["type"]) for p in response.json()["detail"]] == [
        (["usedUp", 0], "not_found")
    ]
    made = spools.opened()
    twice = report(spools, used_up=[made.key, made.key])
    response = registered_client.post(URL, json=as_sent(twice))
    assert [(p["loc"][1:], p["type"]) for p in response.json()["detail"]] == [
        (["usedUp", 0], "repeated"),
        (["usedUp", 1], "repeated"),
    ]
    for batch in (
        spools.place.batch(kind="report", to_location_id=None, lines=[]),
        spools.place.batch(lines=[]),
        spools.place.batch(
            kind="report", to_location_id=None, used_up=[str(uuid.uuid4())]
        ),
    ):
        assert (
            registered_client.post(URL, json=as_sent(batch)).status_code
            == HTTPStatus.UNPROCESSABLE_CONTENT
        )


def test_a_report_names_what_is_where_it_is_said_and_not_moving(
    registered_client: TestClient, spools: Spools
) -> None:
    made = spools.opened()
    key = str(made.key)

    def refused(batch: dict[str, object]) -> list[object]:
        response = registered_client.post(URL, json=as_sent(batch))
        assert response.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
        return [(p["loc"][1:], p["type"]) for p in response.json()["detail"]]

    elsewhere = spools.place.batch(
        kind="report",
        from_location_id=spools.van.id,
        to_location_id=None,
        lines=[],
        used_up=[key],
    )
    assert refused(elsewhere) == [(["usedUp", 0], "open_package_elsewhere")]
    moving = spools.place.batch(lines=[cut(made, "305", whole=True)], used_up=[key])
    assert refused(moving) == [(["usedUp", 0], "moved_whole")]
    receipt = spools.place.batch(
        kind="receipt",
        from_location_id=None,
        to_location_id=spools.store.id,
        used_up=[key],
    )
    assert (
        registered_client.post(URL, json=as_sent(receipt)).status_code
        == HTTPStatus.UNPROCESSABLE_CONTENT
    )


# Administrators confirm or clear reports, or close directly (8i4.133.6).


USED_UP: Final = "/admin/stock/used-up"


def reported(session: Session, spools: Spools) -> OpenPackage:
    made = spools.opened()
    spools.move(Entry(spools.cable.id, Decimal(300), Form(open_package_id=made.id)))
    open_packages.report(
        session, [made.id], spools.place.volunteer.id, datetime.now(UTC)
    )
    session.flush()
    return made


def test_needs_your_action_until_each_report_is_answered(
    admin_client: TestClient, session: Session, spools: Spools
) -> None:
    made = reported(session, spools)
    home = admin_client.get("/admin").text
    assert "Needs your action (1)" in home
    spool = f"{spools.cable.name}: 1 \N{MULTIPLICATION SIGN} Spool"
    assert (spool, f"{USED_UP}?item={spools.cable.id}") in links(home)
    assert ("All 1", USED_UP) in links(home)
    page = admin_client.get(USED_UP).text
    assert read(page).all("input", name="open_package", value=str(made.id))
    done = admin_client.post(f"{USED_UP}/{made.id}/confirm")
    assert done.headers["location"] == f"{USED_UP}?notice=used_up_confirmed"
    session.refresh(made)
    assert made.closed_at is not None
    # What it still showed, 5 m, is written off as used up: it shows nothing.
    assert (spools.store.id, None, made.id) not in quantities_by_form(
        session, spools.cable
    )
    adjustment = session.scalars(
        select(LedgerTransaction).where(
            LedgerTransaction.kind == "adjustment",
            LedgerTransaction.from_location_id == spools.store.id,
        )
    ).one()
    reason = session.get_one(AdjustmentReason, adjustment.reason_id)
    assert reason.name == "Used up"
    assert "Needs your action" not in text(admin_client.get("/admin"))
    # Asked again, nothing more is written.
    admin_client.post(f"{USED_UP}/{made.id}/confirm")
    assert (
        len(
            session.scalars(
                select(LedgerTransaction).where(
                    LedgerTransaction.reason_id == reason.id
                )
            ).all()
        )
        == 1
    )


def test_needs_your_action_lists_each_item_and_what_is_below_zero(
    admin_client: TestClient, session: Session, spools: Spools
) -> None:
    """One line per item, its packages in their word, a shortfall said; the
    confirm page shows one item's alone (inventory-tng-pll)."""
    reported(session, spools)
    under = spools.opened()
    spools.move(Entry(spools.cable.id, Decimal(312), Form(open_package_id=under.id)))
    open_packages.report(
        session, [under.id], spools.place.volunteer.id, datetime.now(UTC)
    )
    other = Spools(session)
    theirs = reported(session, other)
    session.flush()
    home = read(admin_client.get("/admin").text)
    assert "Needs your action (3)" in home.text
    spool = f"{spools.cable.name}: 2 \N{MULTIPLICATION SIGN} Spool"
    assert spool in [words for words, _ in links(home)]
    assert f"{spool}, 7 m below zero" in home.text
    # The other's line is its link alone.
    other_spool = f"{other.cable.name}: 1 \N{MULTIPLICATION SIGN} Spool"
    lines = home.all("li")
    assert any(
        [words for words, _ in links(line)] == [line.text] == [other_spool]
        for line in lines
    )
    only = f"{USED_UP}?item={other.cable.id}"
    page = text(admin_client.get(only))
    assert f"Only {other.cable.name}." in page
    assert spools.cable.name not in page.split("Only", 1)[1]
    # Answered there, it shows that item again.
    done = admin_client.post(f"{USED_UP}/{theirs.id}/clear?item={other.cable.id}")
    assert done.headers["location"] == f"{only}&notice=used_up_cleared"
    none = admin_client.post(f"{USED_UP}?item={other.cable.id}", data={"do": "clear"})
    assert none.headers["location"] == f"{only}&notice=used_up_none"
    # Any other item, or none, or no id: all of them.
    for item in ("", "999999", "abc", "99999999999"):
        shown = text(admin_client.get(f"{USED_UP}?item={item}"))
        assert spools.cable.name in shown
        assert "Only" not in shown


def test_an_items_packages_are_counted_by_name(
    session: Session, spools: Spools
) -> None:
    reported(session, spools)
    shorter = add(
        session,
        ItemPackage(item_id=spools.cable.id, name="Spool 150 m", size=Decimal(150)),
    )
    made = open_packages.make(session, uuid.uuid4(), shorter.id, spools.store.id)
    open_packages.report(
        session, [made.id], spools.place.volunteer.id, datetime.now(UTC)
    )
    session.flush()

    def line() -> needs_action.ItemWaiting:
        [found] = [
            each
            for each in needs_action.by_item(
                open_packages.shown(session, *used_up_routes.REPORTED)
            )
            if each.item_id == spools.cable.id
        ]
        return found

    # By name, never a word made from it (inventory-tng-b1z).
    assert (
        line().packages
        == "1 \N{MULTIPLICATION SIGN} Spool, 1 \N{MULTIPLICATION SIGN} Spool 150\u00a0m"
    )
    reel = add(
        session, ItemPackage(item_id=spools.cable.id, name="Reel", size=Decimal(100))
    )
    made = open_packages.make(session, uuid.uuid4(), reel.id, spools.store.id)
    open_packages.report(
        session, [made.id], spools.place.volunteer.id, datetime.now(UTC)
    )
    session.flush()
    every = (
        "1 \N{MULTIPLICATION SIGN} Reel, 1 \N{MULTIPLICATION SIGN} Spool,"
        " 1 \N{MULTIPLICATION SIGN} Spool 150\u00a0m"
    )
    assert (line().packages, line().below) == (every, 0)


def test_a_report_cleared_is_offered_again(
    admin_client: TestClient,
    registered_client: TestClient,
    session: Session,
    spools: Spools,
) -> None:
    made = reported(session, spools)
    admin_client.post(f"{USED_UP}/{made.id}/clear")
    session.refresh(made)
    assert (made.reported_at, made.closed_at) == (None, None)
    listed = registered_client.get("/api/catalogue").json()["openPackages"]
    assert made.id in [entry["id"] for entry in listed]


def test_reports_ticked_are_answered_together(
    admin_client: TestClient, session: Session, spools: Spools
) -> None:
    one, two = reported(session, spools), reported(session, spools)
    done = admin_client.post(
        USED_UP, data={"open_package": [str(one.id), str(two.id)], "do": "confirm"}
    )
    assert done.headers["location"] == f"{USED_UP}?notice=used_up_confirmed"
    for row in (one, two):
        session.refresh(row)
        assert row.closed_at is not None
    none = admin_client.post(USED_UP, data={"do": "clear"})
    assert none.headers["location"] == f"{USED_UP}?notice=used_up_none"
    assert (
        admin_client.post(USED_UP, data={"do": "maybe"}).status_code
        == HTTPStatus.NOT_FOUND
    )
    assert (
        admin_client.post(f"{USED_UP}/{one.id}/maybe").status_code
        == HTTPStatus.NOT_FOUND
    )
    assert (
        admin_client.post(f"{USED_UP}/999999/confirm").status_code
        == HTTPStatus.NOT_FOUND
    )


def test_an_open_package_is_closed_from_its_items_page(
    admin_client: TestClient, session: Session, spools: Spools
) -> None:
    """Reported or not: nothing waits. Less than nothing is found."""
    made = spools.opened()
    spools.move(Entry(spools.cable.id, Decimal(310), Form(open_package_id=made.id)))
    page = f"/admin/items/{spools.cable.id}"
    assert "Close as used up" in text(admin_client.get(page))
    path = f"{page}/open-packages/{made.id}/close"
    # Asked first: it writes off what it shows.
    asked = admin_client.get(path).text
    assert "it shows -5 m" in words_on(asked)
    assert "danger" in button(asked, "Close as used up").classes
    done = admin_client.post(path)
    assert done.headers["location"] == (
        f"{page}?notice=open_package_closed&section=open-packages#open-packages"
    )
    # The last one closed: its section is there to say so.
    shown = admin_client.get(done.headers["location"]).text
    assert read(shown).all("*", id="open-packages")
    assert admin_client.get(path).status_code == HTTPStatus.NOT_FOUND
    session.refresh(made)
    assert made.closed_at is not None
    assert (spools.store.id, None, made.id) not in quantities_by_form(
        session, spools.cable
    )
    other = f"/admin/items/{spools.place.item.id}/open-packages/{made.id}/close"
    assert admin_client.post(other).status_code == HTTPStatus.NOT_FOUND


def test_the_used_up_reason_is_there_whatever_administrators_did(
    session: Session,
) -> None:
    """Seeded by the initial migration; brought back if retired; made again
    if renamed away."""
    reason = adjustment_reasons.seeded(session, adjustment_reasons.USED_UP)
    assert reason.name == "Used up"
    reason.retired_at = datetime.now(UTC)
    session.flush()
    assert adjustment_reasons.seeded(session, adjustment_reasons.USED_UP) is reason
    assert reason.retired_at is None
    reason.name = "Spent"
    session.flush()
    again = adjustment_reasons.seeded(session, adjustment_reasons.USED_UP)
    assert (again.name, again.id != reason.id) == ("Used up", True)


def test_closing_or_clearing_twice_changes_nothing_more(
    admin_client: TestClient, session: Session, spools: Spools
) -> None:
    made = reported(session, spools)
    closer = new_admin_id(session)
    assert not open_packages.close(
        session, 999999, closer, datetime.now(UTC), how="direct"
    )
    assert open_packages.clear(session, made.id) is True
    assert open_packages.clear(session, made.id) is False
    first = open_packages.close(
        session, made.id, closer, datetime.now(UTC), how="direct"
    )
    again = open_packages.close(
        session, made.id, closer, datetime.now(UTC), how="direct"
    )
    assert (first, again) == (True, False)
    # Ticked when no longer reported: left as it is.
    done = admin_client.post(
        USED_UP, data={"open_package": [str(made.id)], "do": "clear"}
    )
    assert done.headers["location"] == f"{USED_UP}?notice=used_up_unchanged"


def test_an_open_package_showing_nothing_closes_with_nothing_written_off(
    session: Session, spools: Spools
) -> None:
    made = spools.opened()
    spools.move(Entry(spools.cable.id, Decimal(305), Form(open_package_id=made.id)))
    closer = new_admin_id(session)
    assert open_packages.close(
        session, made.id, closer, datetime.now(UTC), how="direct"
    )
    assert not session.scalars(
        select(LedgerTransaction).where(LedgerTransaction.admin_id == closer)
    ).first()


def test_a_confirm_after_a_clear_closes_nothing(
    session: Session, spools: Spools
) -> None:
    """Confirming checks the report still stands, once the package is locked."""
    made = spools.opened()
    closer = new_admin_id(session)
    when = datetime.now(UTC)
    assert not open_packages.close(session, made.id, closer, when, how="confirmed")
    assert made.closed_at is None
    assert balance.left_on(session, []) == {}


def test_whats_left_is_where_it_is_now(session: Session, spools: Spools) -> None:
    """Moved whole, its old place keeps a row, at nothing."""
    made = spools.opened()
    whole = Form(open_package_id=made.id)
    spools.move(Entry(spools.cable.id, Decimal(305), whole, whole))
    assert balance.left_on(session, [made]) == {made.id: 305}


def test_those_reported_used_up_sort_and_come_in_pages(
    admin_client: TestClient, session: Session, spools: Spools
) -> None:
    """The first reported first unless a heading sorts them; in pages of
    25, 50, 100 or all (Ali, 2026-11-15, inventory-tng-qwb)."""
    later = reported(session, spools)  # 5 m left.
    earlier = spools.opened()
    spools.move(Entry(spools.cable.id, Decimal(100), Form(open_package_id=earlier.id)))
    open_packages.report(
        session,
        [earlier.id],
        spools.place.volunteer.id,
        datetime(2026, 1, 1, tzinfo=UTC),
    )
    session.flush()

    def listed(**query: str) -> list[int]:
        page = admin_client.get(USED_UP, params=query).text
        ticks = read(page).all("input", name="open_package")
        return [int(tick.attrs["value"]) for tick in ticks]

    assert listed() == [earlier.id, later.id]
    assert listed(sort="reported", order="desc") == [later.id, earlier.id]
    assert listed(sort="shows") == [later.id, earlier.id]
    assert listed(sort="shows", order="desc") == [earlier.id, later.id]
    # One item, package and place: as reported, either way.
    assert listed(sort="package") == [earlier.id, later.id]
    assert listed(sort="package", order="desc") == [earlier.id, later.id]
    assert listed(per="all") == [earlier.id, later.id]
    page = read(admin_client.get(USED_UP, params={"item": str(spools.cable.id)}).text)
    assert ("Shows", f"{USED_UP}?item={spools.cable.id}&sort=shows") in links(page)
    assert ("25", f"{USED_UP}?item={spools.cable.id}&per=25") in links(page)


def test_an_answer_comes_back_to_the_used_up_list_as_it_was(
    admin_client: TestClient, session: Session, spools: Spools
) -> None:
    """Its sort, page size, page and item go with each answer and come
    back; a page past the end, as after the last one on it is answered,
    shows the last there is (inventory-tng-qwb)."""
    one, two = reported(session, spools), reported(session, spools)
    view = f"item={spools.cable.id}&sort=shows&order=desc&per=25&page=2"
    page = admin_client.get(f"{USED_UP}?{view}").text
    # Drawn, the page is 1 of 1: a page past the end shows the last.
    shown = view.removesuffix("&page=2")
    assert ("post", f"{USED_UP}?{shown}") in forms(page)
    assert ("post", f"{USED_UP}/{one.id}/confirm?{shown}") in forms(page)
    assert read(page).all("*", formaction=f"{USED_UP}/{one.id}/clear?{shown}")
    done = admin_client.post(f"{USED_UP}/{one.id}/clear?{view}")
    back = done.headers["location"]
    assert back == f"{USED_UP}?{view}&notice=used_up_cleared"
    # Page 2 of 25 a page is past the end: the last page, the first.
    page = admin_client.get(back).text
    ticks = read(page).all("input", name="open_package")
    assert [t for t in ticks if t.attrs["value"].isdigit()]
    ticked = admin_client.post(
        f"{USED_UP}?{view}", data={"open_package": [str(two.id)], "do": "confirm"}
    )
    assert ticked.headers["location"] == f"{USED_UP}?{view}&notice=used_up_confirmed"
    none = admin_client.post(f"{USED_UP}?{view}", data={"do": "clear"})
    assert none.headers["location"] == f"{USED_UP}?{view}&notice=used_up_none"
