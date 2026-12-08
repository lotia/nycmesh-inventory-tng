"""What an open package really has (docs/decisions/0020, 2026-11-12;
inventory-tng-wy7): a volunteer reports it, a save below zero raises a
check, and an administrator sets it or leaves it."""

import re
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from functools import partial
from http import HTTPStatus
from typing import Final

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from inventory_tng.core.local_env import CLONE
from inventory_tng.models.catalogue import Item, ItemPackage
from inventory_tng.models.stock import LedgerTransaction, OpenPackage
from inventory_tng.scan import batch as scan_batch
from inventory_tng.stock import balance, moments
from inventory_tng.stock.counts import counts
from inventory_tng.stock.ledger import Entry, Form
from inventory_tng.stock.open_packages import (
    length_checks_list_page,
    length_checks_routes,
    open_packages,
    used_up_routes,
)
from inventory_tng.web import formatting

from helpers.api_json import as_sent
from helpers.markup import box_values, forms, links, read, text, unit_beside, words_on
from helpers.query_counts import counting
from helpers.rows import add, tag
from helpers.sign_in import new_admin_id
from helpers.stock import (
    SPOOL_LENGTH,
    URL,
    Spools,
    count_form_at,
    cut,
    length,
    report,
)

LENGTHS: Final = "/admin/stock/length-checks"


def left_on(session: Session, made: OpenPackage) -> Decimal:
    return balance.left_on(session, [made])[made.id]


def seen(session: Session, made: OpenPackage) -> str:
    """What the check page shows of its check."""
    session.refresh(made)
    return open_packages.check_seen(made, session.get_one(Item, made.item_id).unit)


def set_form(session: Session, made: OpenPackage, left: str) -> dict[str, str]:
    """The check page's own Set form for it, as shown now."""
    moment = session.scalar(select(func.max(LedgerTransaction.id))) or 0
    return {
        "left": left,
        "seen": seen(session, made),
        "showed": str(left_on(session, made)),
        "as_of": str(moment),
    }


def ticked(session: Session, *made: OpenPackage) -> list[str]:
    """Boxes ticked on the check page."""
    return [f"{each.id} {seen(session, each)}" for each in made]


def test_the_check_page_hints_at_the_printed_length(
    admin_client: TestClient,
    registered_client: TestClient,
    spools: Spools,
) -> None:
    made = spools.opened()
    registered_client.post(URL, json=as_sent(report(spools, length(made, "250"))))
    page = admin_client.get(LENGTHS).text
    assert str(formatting.PRINTED_LENGTH) in words_on(page)
    described = read(page).one("input", name="left").attrs["aria-describedby"]
    assert f"hint-{made.id}" in described.split()


@pytest.mark.parametrize("unit", ["m", "ft", "each"])
def test_the_check_page_says_the_unit_after_the_box(
    admin_client: TestClient, session: Session, unit: str
) -> None:
    """'Really on it [box] m': the unit after the box, and described to a
    screen reader before the printed-length hint, not in the box's name
    (decision 0019, Amounts; Ali, 2026-11-26, inventory-tng-0mor). An
    item counted each is checked once below zero, as it has no length to
    report."""
    made = Spools(session, cable_unit=unit).opened()
    made.below_zero_at = datetime.now(UTC)
    session.flush()
    page = admin_client.get(LENGTHS).text
    box = read(page).one("input", name="left")
    hint = [str(formatting.PRINTED_LENGTH)] if unit != "each" else []
    assert unit_beside(page, box) == (unit, [unit, *hint], "Really on it")


def test_the_check_page_writes_lengths_ungrouped_in_its_separator(
    admin_client: TestClient,
    registered_client: TestClient,
    spools: Spools,
) -> None:
    """In its sentences and its box, on a point page and a comma page (Ali,
    2026-11-24, inventory-tng-ua04). The Set button's length follows the
    box in the browser (frontend/src/admin/hints.ts)."""
    made = spools.opened()
    registered_client.post(URL, json=as_sent(report(spools, length(made, "1234.5"))))
    for language, written in (("en", "1234.5"), ("de", "1234,5")):
        page = admin_client.get(LENGTHS, headers={"Accept-Language": language})
        assert f"said {written} m is on it" in words_on(page.text), language
        assert box_values(page.text, "left") == [written]
        button = read(page.text).one("span", data_follows=f"left-{made.id}")
        assert button.attrs["data-unit"] == "m"


def test_a_volunteer_reports_what_is_on_it_and_nothing_moves(
    registered_client: TestClient, session: Session, spools: Spools
) -> None:
    made = spools.opened()
    batch = report(spools, length(made, "250.5"))
    assert (
        registered_client.post(URL, json=as_sent(batch)).status_code
        == HTTPStatus.CREATED
    )
    # Sent again, as sent: the same transaction.
    assert registered_client.post(URL, json=as_sent(batch)).status_code == HTTPStatus.OK
    session.refresh(made)
    assert made.length_reported == Decimal("250.5")
    assert made.length_reported_by_volunteer_id == spools.place.volunteer.id
    assert made.length_reported_in_id is not None
    # A report, not an adjustment: it still shows all of the spool.
    assert left_on(session, made) == SPOOL_LENGTH
    # Sent again with another figure: refused as the key reused.
    other = batch | {"lengths": [length(made, "200")]}
    assert (
        registered_client.post(URL, json=as_sent(other)).status_code
        == HTTPStatus.CONFLICT
    )
    # Or in another unit (inventory-tng-fs50).
    in_ft = batch | {"lengths": [length(made, "250.5", "ft")]}
    assert (
        registered_client.post(URL, json=as_sent(in_ft)).status_code
        == HTTPStatus.CONFLICT
    )


def test_a_resend_of_a_report_kept_without_its_unit_is_refused(
    registered_client: TestClient, spools: Spools, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A transaction an earlier build kept says no unit of its reports: a
    resend under its key is refused as the key reused, as one in another
    unit is, never a server error (inventory-tng-fs50)."""
    made = spools.opened()
    batch = report(spools, length(made, "250.5"))
    as_kept = {"open_package_key": str(made.key), "left": "250.5"}
    with monkeypatch.context() as earlier:
        earlier.setattr(scan_batch, "_lengths_as_kept", lambda _: [as_kept])
        assert (
            registered_client.post(URL, json=as_sent(batch)).status_code
            == HTTPStatus.CREATED
        )
    resent = registered_client.post(URL, json=as_sent(batch))
    assert resent.status_code == HTTPStatus.CONFLICT
    assert resent.json()["recorded"]["lengths"] == [
        {"openPackageKey": str(made.key), "left": "250.5", "unit": ""}
    ]


def test_a_report_rides_with_a_cut(
    registered_client: TestClient, session: Session, spools: Spools
) -> None:
    made = spools.opened()
    batch = spools.place.batch(lines=[cut(made, "310")], lengths=[length(made, "12")])
    assert (
        registered_client.post(URL, json=as_sent(batch)).status_code
        == HTTPStatus.CREATED
    )
    session.refresh(made)
    assert (made.length_reported, made.below_zero_at is not None) == (12, True)


def test_a_report_that_cannot_be_is_refused(
    registered_client: TestClient, spools: Spools
) -> None:
    made = spools.opened()

    def refused(batch: dict[str, object]) -> list[tuple[list[object], str]]:
        response = registered_client.post(URL, json=as_sent(batch))
        assert response.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
        return [(p["loc"][1:], p["type"]) for p in response.json()["detail"]]

    nobody = {"open_package_key": str(uuid.uuid4()), "left": "1", "unit": "m"}
    assert refused(report(spools, nobody)) == [
        (["lengths", 0, "openPackageKey"], "not_found")
    ]
    assert refused(report(spools, length(made, "1"), length(made, "2"))) == [
        (["lengths", 0, "openPackageKey"], "repeated"),
        (["lengths", 1, "openPackageKey"], "repeated"),
    ]
    elsewhere = report(spools, length(made, "1")) | {"from_location_id": spools.van.id}
    assert refused(elsewhere) == [
        (["lengths", 0, "openPackageKey"], "open_package_elsewhere")
    ]
    # Only from where it is: never a receipt; never less than nothing.
    receipt = spools.place.batch(
        kind="receipt", from_location_id=None, lengths=[length(made, "1")]
    )
    negative = report(spools, length(made, "-1"))
    empty = spools.place.batch(kind="report", to_location_id=None, lines=[])
    for batch in (receipt, negative, empty):
        assert (
            registered_client.post(URL, json=as_sent(batch)).status_code
            == HTTPStatus.UNPROCESSABLE_CONTENT
        )


def test_a_cut_below_zero_raises_a_check_once(
    registered_client: TestClient, session: Session, spools: Spools
) -> None:
    made = spools.opened()
    assert (
        registered_client.post(
            URL, json=as_sent(spools.place.batch(lines=[cut(made, "305")]))
        ).status_code
        == HTTPStatus.CREATED
    )
    session.refresh(made)
    # Nothing left is not less than nothing.
    assert made.below_zero_at is None
    below = spools.place.batch(lines=[cut(made, "5")])
    assert (
        registered_client.post(URL, json=as_sent(below)).status_code
        == HTTPStatus.CREATED
    )
    session.refresh(made)
    raised = made.below_zero_at
    assert raised is not None
    again = spools.place.batch(lines=[cut(made, "5")])
    assert (
        registered_client.post(URL, json=as_sent(again)).status_code
        == HTTPStatus.CREATED
    )
    session.refresh(made)
    assert made.below_zero_at == raised


def test_needs_your_action_lists_lengths_to_check(
    admin_client: TestClient,
    registered_client: TestClient,
    session: Session,
    spools: Spools,
) -> None:
    reported, below = spools.opened(), spools.opened()
    registered_client.post(URL, json=as_sent(report(spools, length(reported, "250"))))
    registered_client.post(
        URL, json=as_sent(spools.place.batch(lines=[cut(below, "310")]))
    )
    home = admin_client.get("/admin").text
    assert "Needs your action (2)" in home
    assert str(length_checks_routes.KINDS[0].title) in home
    assert str(length_checks_routes.KINDS[1].title) in home
    spool = f"{spools.cable.name}: 1 \N{MULTIPLICATION SIGN} Spool"
    assert spool in [words for words, _ in links(home)]
    assert f"{spool}, 5 m below zero" in read(home).text
    response = admin_client.get(f"{LENGTHS}?item={spools.cable.id}")
    page, shown = text(response), response.text
    assert f"Only {spools.cable.name}." in page
    assert "said 250 m is on it" in page
    # Set against what it showed.
    assert "305" in box_values(shown, "showed")
    moment = session.scalar(select(func.max(LedgerTransaction.id)))
    assert str(moment) in box_values(shown, "as_of")
    assert "310 m" in page  # The recent cut.
    # No such item: all of them.
    assert "Only" not in text(admin_client.get(f"{LENGTHS}?item=999999"))


def test_set_counts_it_at_what_it_really_has(
    admin_client: TestClient,
    registered_client: TestClient,
    session: Session,
    spools: Spools,
) -> None:
    made = spools.opened()
    registered_client.post(URL, json=as_sent(report(spools, length(made, "250"))))
    measured = "260"
    form = set_form(session, made, measured)
    done = admin_client.post(f"{LENGTHS}/{made.id}/set", data=form)
    assert done.headers["location"] == f"{LENGTHS}?notice=length_set"
    session.refresh(made)
    assert made.length_reported is None
    assert left_on(session, made) == Decimal(measured)
    counted = session.scalars(
        select(LedgerTransaction).where(
            LedgerTransaction.kind == "count",
            LedgerTransaction.from_location_id == spools.store.id,
        )
    ).one()
    assert counted.admin_id is not None
    # Asked again, nothing more: it was settled.
    again = admin_client.post(f"{LENGTHS}/{made.id}/set", data=form | {"left": "200"})
    assert again.headers["location"] == f"{LENGTHS}?notice=length_unchanged"
    assert left_on(session, made) == Decimal(measured)


def test_set_finds_what_was_more_than_it_showed(
    admin_client: TestClient,
    registered_client: TestClient,
    session: Session,
    spools: Spools,
) -> None:
    made = spools.opened()
    registered_client.post(
        URL, json=as_sent(spools.place.batch(lines=[cut(made, "310")]))
    )
    measured = "3"
    form = set_form(session, made, measured)
    admin_client.post(f"{LENGTHS}/{made.id}/set", data=form)
    assert left_on(session, made) == Decimal(measured)


def test_set_keeps_a_cut_since_the_report(
    admin_client: TestClient,
    registered_client: TestClient,
    session: Session,
    spools: Spools,
) -> None:
    """The reported figure is set against what it showed at the report, so
    a cut since stays (inventory-tng-b1z)."""
    made, other = spools.opened(), spools.opened()
    said, cut_since, said_of_other = 250, 10, 100
    registered_client.post(URL, json=as_sent(report(spools, length(made, str(said)))))
    registered_client.post(
        URL, json=as_sent(spools.place.batch(lines=[cut(made, str(cut_since))]))
    )
    registered_client.post(
        URL, json=as_sent(report(spools, length(other, str(said_of_other))))
    )
    done = admin_client.post(
        LENGTHS,
        data={"open_package": ticked(session, made, other), "do": "set"},
    )
    assert done.headers["location"] == f"{LENGTHS}?notice=length_set"
    session.refresh(made)
    session.refresh(other)
    assert made.length_reported is None
    assert other.length_reported is None
    assert left_on(session, other) == said_of_other
    # Showed all of the spool at the report, really what was said; cut since.
    assert left_on(session, made) == said - cut_since


def test_leave_it_and_what_is_refused(
    admin_client: TestClient,
    registered_client: TestClient,
    session: Session,
    spools: Spools,
) -> None:
    made = spools.opened()
    registered_client.post(URL, json=as_sent(report(spools, length(made, "250"))))
    only = f"?item={spools.cable.id}"
    for bad in ({"left": "x"}, {"left": ""}):
        refused = admin_client.post(f"{LENGTHS}/{made.id}/set{only}", data=bad)
        assert refused.headers["location"] == (f"{LENGTHS}{only}&notice=length_bad")
    none = admin_client.post(f"{LENGTHS}{only}", data={"do": "leave"})
    assert none.headers["location"] == f"{LENGTHS}{only}&notice=length_none"
    assert (
        admin_client.post(LENGTHS, data={"do": "maybe"}).status_code
        == HTTPStatus.NOT_FOUND
    )
    assert (
        admin_client.post(f"{LENGTHS}/999999/leave").status_code == HTTPStatus.NOT_FOUND
    )
    assert (
        admin_client.post(f"{LENGTHS}/999999/set").status_code == HTTPStatus.NOT_FOUND
    )
    left = admin_client.post(
        LENGTHS, data={"open_package": ticked(session, made), "do": "leave"}
    )
    assert left.headers["location"] == f"{LENGTHS}?notice=length_left"
    session.refresh(made)
    assert made.length_reported is None
    assert left_on(session, made) == SPOOL_LENGTH
    assert str(length_checks_routes.KINDS[0].title) not in text(
        admin_client.get("/admin")
    )


def test_bulk_set_passes_over_one_nobody_said_a_length_of(
    admin_client: TestClient,
    registered_client: TestClient,
    session: Session,
    spools: Spools,
) -> None:
    made = spools.opened()
    registered_client.post(
        URL, json=as_sent(spools.place.batch(lines=[cut(made, "310")]))
    )
    done = admin_client.post(
        LENGTHS, data={"open_package": ticked(session, made), "do": "set"}
    )
    assert done.headers["location"] == f"{LENGTHS}?notice=length_none_said"
    session.refresh(made)
    assert made.below_zero_at is not None


def test_counting_an_open_package_twice_under_its_key_writes_once(
    session: Session, spools: Spools
) -> None:
    made = spools.opened()
    counter = new_admin_id(session)
    key = uuid.uuid4()
    count = partial(counts.count_open_package, session, key, counter, made)
    # What it shows already: nothing differs, nothing is written.
    whole, found = Decimal(SPOOL_LENGTH), Decimal(300)
    assert count(whole, whole) == (whole, [])
    assert left_on(session, made) == whole
    counted = count(found, whole)
    assert counted is not None
    assert (counted.shows, [each.kind for each in counted.written]) == (
        found,
        ["count"],
    )
    # Sent again under its key: written once.
    assert count(Decimal(290), whole) is None
    assert left_on(session, made) == found
    # Nothing to settle: said so.
    assert open_packages.settle_check(session, made.id, "/", how="left") is False


def test_a_report_since_the_page_was_shown_is_not_settled_unseen(
    admin_client: TestClient,
    registered_client: TestClient,
    session: Session,
    spools: Spools,
) -> None:
    made = spools.opened()
    registered_client.post(URL, json=as_sent(report(spools, length(made, "250"))))
    form = set_form(session, made, "250")
    since = "5"
    registered_client.post(URL, json=as_sent(report(spools, length(made, since))))
    for path, sent in (("leave", {"seen": form["seen"]}), ("set", form)):
        done = admin_client.post(f"{LENGTHS}/{made.id}/{path}", data=sent)
        assert done.headers["location"] == f"{LENGTHS}?notice=length_unchanged"
    session.refresh(made)
    assert made.length_reported == Decimal(since)
    assert left_on(session, made) == SPOOL_LENGTH


def test_each_kind_has_its_page(
    admin_client: TestClient,
    registered_client: TestClient,
    spools: Spools,
) -> None:
    reported, below = spools.opened(), spools.opened()
    registered_client.post(URL, json=as_sent(report(spools, length(reported, "250"))))
    registered_client.post(
        URL, json=as_sent(spools.place.batch(lines=[cut(below, "310")]))
    )
    only = f"?item={spools.cable.id}"
    said = text(admin_client.get(f"{LENGTHS}/reported{only}"))
    assert "said 250 m is on it" in said
    # Exact markup on purpose: nowhere in the main part, its attributes
    # included.
    assert str(length_checks_routes.KINDS[1].title) not in said.split("<main", 1)[1]
    gone = admin_client.get(f"{LENGTHS}/below-zero{only}").text
    assert "said 250 m" not in gone
    assert ("Show all", f"{LENGTHS}/below-zero") in links(gone)
    assert admin_client.get(f"{LENGTHS}/nothing").status_code == HTTPStatus.NOT_FOUND


def test_a_count_leaves_a_check_to_be_answered_but_a_close_ends_it(
    admin_client: TestClient,
    registered_client: TestClient,
    session: Session,
    spools: Spools,
) -> None:
    """The count form shows what the records say, not the report: one left
    as it was says nothing of it. Closed, nobody checks it."""
    made = spools.opened()
    said = "250"
    registered_client.post(URL, json=as_sent(report(spools, length(made, said))))
    store = spools.store.id
    count = count_form_at(admin_client, store) | {
        f"opened_{made.id}": str(SPOOL_LENGTH)
    }
    assert (
        admin_client.post(f"/admin/counts/{store}", data=count).status_code
        == HTTPStatus.SEE_OTHER
    )
    session.refresh(made)
    assert made.length_reported == Decimal(said)
    closer = new_admin_id(session)
    open_packages.close(session, made.id, closer, made.opened_at, how="direct")
    session.flush()
    session.refresh(made)
    assert (made.length_reported, made.length_reported_in_id) == (None, None)


def test_one_reported_used_up_is_not_also_below_zero(
    admin_client: TestClient,
    registered_client: TestClient,
    spools: Spools,
) -> None:
    """Its shortfall shows on the confirm page's line."""
    made = spools.opened()
    over = spools.place.batch(lines=[cut(made, "310")], used_up=[str(made.key)])
    assert (
        registered_client.post(URL, json=as_sent(over)).status_code
        == HTTPStatus.CREATED
    )
    home = text(admin_client.get("/admin"))
    assert "Needs your action (1)" in home
    assert str(length_checks_routes.KINDS[1].title) not in home


def test_needs_your_action_reads_the_waiting_open_packages_once(
    admin_client: TestClient,
    registered_client: TestClient,
    session: Session,
    spools: Spools,
) -> None:
    """Once for every kind, not once a kind (inventory-tng-hqk); one in
    two kinds is under each."""
    used_up, reported, below = spools.opened(), spools.opened(), spools.opened()
    registered_client.post(
        URL,
        json=as_sent(
            spools.place.batch(lines=[cut(used_up, "1")], used_up=[str(used_up.key)])
        ),
    )
    lengths = report(spools, length(reported, "250"), length(used_up, "200"))
    registered_client.post(URL, json=as_sent(lengths))
    registered_client.post(
        URL, json=as_sent(spools.place.batch(lines=[cut(below, "310")]))
    )
    with counting(session) as sent:
        home = read(admin_client.get("/admin").text).text
    assert "Needs your action (4)" in home
    for kind, count in zip(
        (used_up_routes.KIND, *length_checks_routes.KINDS), (1, 2, 1), strict=True
    ):
        spools_waiting = f"{spools.cable.name}: {count} \N{MULTIPLICATION SIGN} Spool"
        assert f"{kind.title} {spools_waiting}" in home
    # open_packages.shown: the packages, then what is left on each.
    packages = [each for each in sent if "FROM open_package JOIN item" in each]
    left = [each for each in sent if "SELECT by_form.open_package_id" in each]
    assert (len(packages), len(left)) == (1, 1)


def test_answers_go_back_to_the_page_they_came_from(
    admin_client: TestClient,
    registered_client: TestClient,
    session: Session,
    spools: Spools,
) -> None:
    made = spools.opened()
    registered_client.post(
        URL, json=as_sent(spools.place.batch(lines=[cut(made, "310")]))
    )
    below = f"{LENGTHS}/below-zero"
    done = admin_client.post(
        f"{LENGTHS}/{made.id}/leave",
        data={"seen": seen(session, made), "page": below},
    )
    assert done.headers["location"] == f"{below}?notice=length_left"
    elsewhere = admin_client.post(
        LENGTHS, data={"do": "leave", "page": "https://elsewhere.example"}
    )
    assert elsewhere.headers["location"] == f"{LENGTHS}?notice=length_none"


def test_a_length_of_an_item_counted_each_is_whole(
    admin_client: TestClient, registered_client: TestClient, session: Session
) -> None:
    spools = Spools(session, cable_unit="each")
    made = spools.opened()
    registered_client.post(URL, json=as_sent(report(spools, length(made, "250"))))
    form = set_form(session, made, "2.5")
    done = admin_client.post(f"{LENGTHS}/{made.id}/set", data=form)
    assert done.headers["location"] == f"{LENGTHS}?notice=length_bad"


def test_what_is_in_an_open_box_of_pieces_is_whole(
    admin_client: TestClient, registered_client: TestClient, session: Session
) -> None:
    # Ali, 2026-11-23, inventory-tng-uwi3: the server refuses it, as the
    # scan page does. The spools' item made pieces, counted each.
    spools = Spools(session, cable_unit="each")
    made = spools.opened()
    response = registered_client.post(
        URL, json=as_sent(report(spools, length(made, "2.5", "each")))
    )
    assert response.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    assert [(p["loc"][1:], p["type"]) for p in response.json()["detail"]] == [
        (["lengths", 0, "left"], "not_whole")
    ]
    session.refresh(made)
    assert made.length_reported is None
    said = registered_client.post(
        URL, json=as_sent(report(spools, length(made, "300", "each")))
    )
    assert said.status_code == HTTPStatus.CREATED
    # The check page words it for pieces too, with the number keypad.
    page = admin_client.get(LENGTHS)
    assert "Amounts to check" in text(page)
    assert "said 300 each is on it" in text(page)
    assert read(page.text).all("input", inputmode="numeric", id=f"left-{made.id}")


def test_a_report_of_one_closed_is_not_kept(session: Session, spools: Spools) -> None:
    made = spools.opened()
    closer = new_admin_id(session)
    open_packages.close(session, made.id, closer, made.opened_at, how="direct")
    session.flush()
    transaction = session.scalars(select(LedgerTransaction)).first()
    assert transaction is not None
    open_packages.report_length(
        session, made, Decimal(1), "m", spools.place.volunteer.id, transaction
    )
    session.refresh(made)
    assert made.length_reported is None


# The hint to read the printed length (inventory-tng-pg7).


def test_the_count_page_hints_at_the_printed_length_of_items_in_length(
    admin_client: TestClient, session: Session, spools: Spools
) -> None:
    store = spools.store.id
    first = spools.opened()
    made = spools.opened()
    response = admin_client.get(f"/admin/counts/{store}")
    page, shown = text(response), response.text
    # Each open package's, and under one nobody recorded (inventory-tng-lby).
    assert page.count(str(formatting.PRINTED_LENGTH)) == len((first, made)) + 1
    boxes = read(shown)
    # Among what else describes the box, as its unit (inventory-tng-mdvz).
    described = [
        box.attrs.get("aria-describedby", "").split() for box in boxes.all("input")
    ]
    for hint in (f"hint-opened_{made.id}", "hint-found_left"):
        assert any(hint in ids for ids in described), hint
    # Beside a box of plugs, counted each: only the spool's option is one
    # the hint fits, as the page follows what is picked.
    plugs = add(
        session,
        Item(
            name=f"Plugs {tag()}",
            category_id=spools.cable.category_id,
            track_opened=True,
        ),
    )
    box = add(session, ItemPackage(item_id=plugs.id, name="Box", size=Decimal(100)))
    page = read(admin_client.get(f"/admin/counts/{store}").text)
    picker = page.one("select", name="found_package_id")
    assert "data-hinted" in picker.one("option", value=str(spools.spool.id)).attrs
    assert "data-hinted" not in picker.one("option", value=str(box.id)).attrs
    # Each says its item's unit, which follows Left on it once picked
    # (frontend/src/admin/hints.ts, followUnits; inventory-tng-mdvz).
    units = [
        picker.one("option", value=str(each)).attrs["data-unit"]
        for each in (spools.spool.id, box.id)
    ]
    assert units == ["m", "each"]
    assert page.one("span", data_unit_of="found_package_id").text == ""


def test_the_count_page_hints_at_no_printed_length_of_items_counted_each(
    admin_client: TestClient, session: Session
) -> None:
    """Counted each, as plugs are: none, of the open packages nor under one
    nobody recorded."""
    pieces = Spools(session, cable_unit="each")
    pieces.opened()
    page = text(admin_client.get(f"/admin/counts/{pieces.store.id}"))
    assert str(formatting.PRINTED_LENGTH) not in page
    assert "hint-found_left" not in page


@pytest.mark.clone
def test_the_scan_page_hints_in_the_same_words() -> None:
    catalogue = (CLONE / "frontend" / "src" / "locales" / "en.po").read_text()
    assert f'msgid "{formatting.PRINTED_LENGTH}"' in catalogue


def test_set_moves_it_by_what_it_was_off_so_cuts_since_stay(
    admin_client: TestClient,
    registered_client: TestClient,
    session: Session,
    spools: Spools,
) -> None:
    """What is typed is what it had when the page showed it: a cut since,
    or one under way as the page was read, stays as saved
    (inventory-tng-b1z)."""
    made = spools.opened()
    registered_client.post(
        URL, json=as_sent(spools.place.batch(lines=[cut(made, "310")]))
    )
    had, cut_since = 3, 1
    form = set_form(session, made, str(had))
    registered_client.post(
        URL, json=as_sent(spools.place.batch(lines=[cut(made, str(cut_since))]))
    )
    # A form that does not say what it showed, or when: nothing to set it
    # against.
    for field, stale in (
        ("showed", ""),
        ("showed", "x"),
        ("showed", "NaN"),
        ("as_of", ""),
    ):
        refused = admin_client.post(
            f"{LENGTHS}/{made.id}/set", data=form | {field: stale}
        )
        assert refused.headers["location"] == f"{LENGTHS}?notice=length_reload"
    done = admin_client.post(f"{LENGTHS}/{made.id}/set", data=form)
    assert done.headers["location"] == f"{LENGTHS}?notice=length_set"
    # Showed -5, really had what was typed; the cut since stays.
    assert left_on(session, made) == had - cut_since


def test_a_place_with_no_saves_is_at_nothing(session: Session, spools: Spools) -> None:
    assert moments.moment(session, spools.van.id) == moments.Moment(0, 0)


def test_the_page_locks_nothing(
    admin_client: TestClient,
    registered_client: TestClient,
    session: Session,
    spools: Spools,
) -> None:
    """Each place's latest transaction read, not locked (inventory-tng-a34);
    that it reads alike for one package or eleven is test_query_counts'."""
    for whole in (False, True):
        made = spools.opened()
        registered_client.post(
            URL, json=as_sent(spools.place.batch(lines=[cut(made, "1")]))
        )
        registered_client.post(URL, json=as_sent(report(spools, length(made, "250"))))
        if whole:
            # Moved whole to the van: a place more to read.
            moved = cut(made, "304") | {"whole": True}
            registered_client.post(URL, json=as_sent(spools.place.batch(lines=[moved])))
    at_van = select(OpenPackage).where(OpenPackage.location_id == spools.van.id)
    assert session.scalars(at_van).first() is not None
    with counting(session) as sent:
        assert admin_client.get(LENGTHS).status_code == HTTPStatus.OK
    assert sent
    assert not [each for each in sent if " FOR " in each]


def test_with_nothing_to_check_the_page_says_so(admin_client: TestClient) -> None:
    page = text(admin_client.get(f"{LENGTHS}/below-zero?item=999999"))
    assert "Nothing to check." in page


def test_a_figure_other_than_the_volunteers_is_set_against_the_page(
    admin_client: TestClient,
    registered_client: TestClient,
    session: Session,
    spools: Spools,
) -> None:
    """The volunteer's figure is set against what it showed at the report;
    one the administrator measured, against what the page showed."""
    made = spools.opened()
    registered_client.post(URL, json=as_sent(report(spools, length(made, "250"))))
    registered_client.post(
        URL, json=as_sent(spools.place.batch(lines=[cut(made, "10")]))
    )
    measured = "240"
    form = set_form(session, made, measured)
    done = admin_client.post(f"{LENGTHS}/{made.id}/set", data=form)
    assert done.headers["location"] == f"{LENGTHS}?notice=length_set"
    assert left_on(session, made) == Decimal(measured)


def test_a_set_that_leaves_it_below_zero_asks_again(
    admin_client: TestClient,
    registered_client: TestClient,
    session: Session,
    spools: Spools,
) -> None:
    """Cuts since took more than it really had: still wrong, asked about."""
    made = spools.opened()
    said, cut_since = 250, 300
    registered_client.post(URL, json=as_sent(report(spools, length(made, str(said)))))
    registered_client.post(
        URL, json=as_sent(spools.place.batch(lines=[cut(made, str(cut_since))]))
    )
    done = admin_client.post(
        LENGTHS, data={"open_package": ticked(session, made), "do": "set"}
    )
    assert done.headers["location"] == f"{LENGTHS}?notice=length_set"
    session.refresh(made)
    assert left_on(session, made) == said - cut_since
    assert (made.length_reported, made.below_zero_at is not None) == (None, True)


def test_a_count_since_the_report_is_not_taken_off_twice(
    admin_client: TestClient,
    registered_client: TestClient,
    session: Session,
    spools: Spools,
) -> None:
    """A count since the report put it right already: the report's figure
    is set against what it showed after that count, not before it."""
    made = spools.opened()
    registered_client.post(URL, json=as_sent(report(spools, length(made, "250"))))
    counter = new_admin_id(session)
    found = Decimal(250)
    counts.count_open_package(
        session, uuid.uuid4(), counter, made, found, Decimal(SPOOL_LENGTH)
    )
    assert left_on(session, made) == found
    done = admin_client.post(
        LENGTHS, data={"open_package": ticked(session, made), "do": "set"}
    )
    assert done.headers["location"] == f"{LENGTHS}?notice=length_set"
    assert left_on(session, made) == found


def test_a_count_since_the_page_is_not_taken_off_twice(
    admin_client: TestClient, session: Session, spools: Spools
) -> None:
    """What is typed is what it had when the page showed it: a count of it
    since put that right too, so it is added to what the page showed."""
    made = spools.opened()
    measured = "200"
    form = set_form(session, made, measured)
    counter = new_admin_id(session)
    counts.count_open_package(
        session, uuid.uuid4(), counter, made, Decimal(250), Decimal(305)
    )
    made.below_zero_at = made.opened_at  # A check to settle.
    session.flush()
    form["seen"] = seen(session, made)
    done = admin_client.post(f"{LENGTHS}/{made.id}/set", data=form)
    assert done.headers["location"] == f"{LENGTHS}?notice=length_set"
    # Showed all of the spool on the page, really had what was typed: off by
    # the difference, whatever the count.
    assert left_on(session, made) == Decimal(measured)


def test_a_package_moved_from_the_places_locked_is_not_set(
    session: Session, spools: Spools
) -> None:
    """Its place is not locked: nothing more is locked holding it."""
    setter = new_admin_id(session)
    made = spools.opened()
    made.below_zero_at = made.opened_at
    session.flush()
    answer = length_checks_routes.Answer(
        made.id, seen(session, made), Decimal(1), as_of=0
    )
    assert not length_checks_routes._set(
        session, setter, answer, [made.location_id + 1]
    )
    session.refresh(made)
    assert made.below_zero_at is not None


def test_a_set_whose_count_is_written_already_writes_nothing_more(
    session: Session, spools: Spools
) -> None:
    """Its count's key written before, as by an earlier send: set, once."""
    setter = new_admin_id(session)
    made = spools.opened()
    made.below_zero_at = made.opened_at
    session.flush()
    checked = seen(session, made)
    key = uuid.uuid5(made.key, f"length {checked}")
    counts.count_open_package(session, key, setter, made, Decimal(1), Decimal(305))
    answer = length_checks_routes.Answer(made.id, checked, Decimal(2), Decimal(305), 0)
    assert length_checks_routes._set(session, setter, answer, [made.location_id])
    assert left_on(session, made) == 1


def test_ticked_boxes_that_name_no_package_are_passed_over(
    admin_client: TestClient,
) -> None:
    for sent in ("07 x/", "\N{SUPERSCRIPT TWO} x", "99999999999999999999 x", "x y"):
        done = admin_client.post(LENGTHS, data={"open_package": [sent], "do": "set"})
        assert done.status_code == HTTPStatus.SEE_OTHER


def test_recent_cuts_leave_out_a_move_of_it_whole(
    registered_client: TestClient, session: Session, spools: Spools
) -> None:
    made = spools.opened()
    registered_client.post(
        URL, json=as_sent(spools.place.batch(lines=[cut(made, "5")]))
    )
    moved = cut(made, "300") | {"whole": True}
    registered_client.post(URL, json=as_sent(spools.place.batch(lines=[moved])))
    found = length_checks_list_page.recent_cuts(session, [made.id])[made.id]
    assert [each.quantity for each in found] == [5]


def test_recent_cuts_leave_out_what_was_left_made_loose(
    registered_client: TestClient, session: Session, spools: Spools
) -> None:
    """Following turned off makes the rest loose (open_packages.
    close_unfollowed): a page that read the package as open just before
    shows only the cut, never the loosen kind, which has no words."""
    made = spools.opened()
    registered_client.post(
        URL, json=as_sent(spools.place.batch(lines=[cut(made, "5")]))
    )
    spools.cable.track_opened = False
    session.flush()
    admin_id = new_admin_id(session)
    at = datetime.now(UTC)
    places = [spools.store.id]
    assert (
        open_packages.close_unfollowed(
            session, places, admin_id, at, item_ids=[spools.cable.id]
        )
        == 1
    )
    found = length_checks_list_page.recent_cuts(session, [made.id])[made.id]
    assert [(each.quantity, each.kind) for each in found] == [(5, "move")]


def test_the_volunteers_figure_typed_is_set_against_the_report(
    admin_client: TestClient,
    registered_client: TestClient,
    session: Session,
    spools: Spools,
) -> None:
    """The box filled with what the volunteer said: set against what it
    showed at the report, so a cut since stays, whatever the page showed."""
    made = spools.opened()
    said, cut_since = 250, 10
    registered_client.post(URL, json=as_sent(report(spools, length(made, str(said)))))
    registered_client.post(
        URL, json=as_sent(spools.place.batch(lines=[cut(made, str(cut_since))]))
    )
    form = set_form(session, made, str(said)) | {"showed": "", "as_of": ""}
    done = admin_client.post(f"{LENGTHS}/{made.id}/set", data=form)
    assert done.headers["location"] == f"{LENGTHS}?notice=length_set"
    assert left_on(session, made) == said - cut_since


def test_those_to_check_sort_and_come_in_pages(
    admin_client: TestClient,
    registered_client: TestClient,
    spools: Spools,
) -> None:
    """As listed unless a heading sorts them; in pages of 25, 50, 100 or
    all, on every kind's page (Ali, 2026-11-15, inventory-tng-qwb)."""
    first, second = spools.opened(), spools.opened()
    spools.move(Entry(spools.cable.id, Decimal(100), Form(open_package_id=second.id)))
    registered_client.post(
        URL, json=as_sent(report(spools, length(first, "250"), length(second, "150")))
    )

    def listed(path: str = LENGTHS, **query: str) -> list[int]:
        page = admin_client.get(path, params=query).text
        ticks = read(page).all("input", name="open_package")
        return [int(tick.attrs["value"].split(" ")[0]) for tick in ticks]

    assert listed() == [first.id, second.id]
    assert listed(sort="shows") == [second.id, first.id]
    assert listed(sort="shows", order="desc") == [first.id, second.id]
    assert listed(sort="package") == [first.id, second.id]
    reported = f"{LENGTHS}/reported"
    assert listed(reported, sort="shows") == [second.id, first.id]
    page = read(admin_client.get(reported, params={"item": str(spools.cable.id)}).text)
    by_shows = f"{reported}?item={spools.cable.id}&sort=shows"
    assert ("What it shows, and why", by_shows) in links(page)
    assert ("Show all", reported) in links(page)
    assert len(listed(per="25")) == len((first, second))


def test_an_answer_comes_back_to_the_checks_as_they_were(
    admin_client: TestClient,
    registered_client: TestClient,
    session: Session,
    spools: Spools,
) -> None:
    """The page it came from, with its sort, page size, page and item, goes
    with each answer and comes back (inventory-tng-qwb)."""
    first, second = spools.opened(), spools.opened()
    spools.move(Entry(spools.cable.id, Decimal(100), Form(open_package_id=second.id)))
    registered_client.post(
        URL, json=as_sent(report(spools, length(first, "250"), length(second, "150")))
    )
    reported = f"{LENGTHS}/reported"
    view = f"item={spools.cable.id}&sort=shows&order=desc&per=25&page=2"
    page = admin_client.get(f"{reported}?{view}").text
    # Drawn, the page is 1 of 1: a page past the end shows the last.
    shown = view.removesuffix("&page=2")
    assert ("post", f"{LENGTHS}?{shown}") in forms(page)
    assert ("post", f"{LENGTHS}/{first.id}/set?{shown}") in forms(page)
    assert read(page).all("*", formaction=f"{LENGTHS}/{first.id}/leave?{shown}")
    left = admin_client.post(
        f"{LENGTHS}/{first.id}/leave?{view}",
        data={"seen": seen(session, first), "page": reported},
    )
    assert left.headers["location"] == f"{reported}?{view}&notice=length_left"
    # Page 2 of 25 a page is past the end: the last page, the first.
    page = admin_client.get(left.headers["location"]).text
    ticks = read(page).all("input", name="open_package")
    assert [t for t in ticks if re.match(r"\d+ ", t.attrs["value"])]
    bad = admin_client.post(
        f"{LENGTHS}/{second.id}/set?{view}",
        data=set_form(session, second, "x") | {"page": reported},
    )
    assert bad.headers["location"] == f"{reported}?{view}&notice=length_bad"
    none = admin_client.post(f"{LENGTHS}?{view}", data={"do": "leave"})
    assert none.headers["location"] == f"{LENGTHS}?{view}&notice=length_none"
