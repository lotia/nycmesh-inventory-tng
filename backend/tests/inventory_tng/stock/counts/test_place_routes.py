"""A place's count form (place_routes.py)."""

import uuid
from collections.abc import Callable, MutableMapping
from decimal import Decimal
from http import HTTPStatus
from typing import Any, Final

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy import text as sql_text
from sqlalchemy.orm import Session
from structlog.testing import capture_logs

from inventory_tng.core.db.errors import RuleBroken
from inventory_tng.core.phrases import speaking
from inventory_tng.models.admins import Admin
from inventory_tng.models.base import INTEGER_MAX
from inventory_tng.models.stock import Movement
from inventory_tng.stock.counts import place_routes, refusals
from inventory_tng.stock.counts.counts import Counted, record_count
from inventory_tng.stock.counts.forms import (
    CLOSED_MEANWHILE,
    ON_THE_FORM_TWICE,
    TYPE_IT_HERE,
)
from inventory_tng.stock.counts.place_routes import SAVED_AS_SHOWN
from inventory_tng.stock.ledger import LOOSE, Entry, lock_place
from inventory_tng.stock.moments import Moment, expected, moment
from inventory_tng.stock.paths import COUNTS, NEEDS_COUNTING
from inventory_tng.web.forms import RULES, WHOLE_UNITS, type_a_number

from helpers.concurrency import Committed, isolation_seen
from helpers.locales import ENGLISH, GERMAN
from helpers.markup import (
    alerts_on,
    box_values,
    forms,
    links,
    options,
    read,
    text,
    words_on,
)
from helpers.over_recorded import opening_raised
from helpers.query_counts import counting
from helpers.sign_in import new_admin, sign_in_with
from helpers.stock import (
    Place,
    Spools,
    committed_place,
    count_at,
    count_form,
    count_form_at,
    counts_written,
    held_by_form,
    netted_retired,
    received,
    retire,
    stocked,
    write,
)


def counted_box(page: str, item_id: int) -> str | None:
    """What the one box counting the item holds."""
    box = read(page).one("input", name=f"counted_{item_id}")
    return box.attrs.get("value")


def test_the_count_page_writes_an_amount_as_its_box_holds_it(
    admin_client: TestClient, session: Session
) -> None:
    """Ungrouped in the page's separator on a point page and a comma page
    (Ali, 2026-11-24, inventory-tng-ua04); whatever the words' locale, the
    box holds what the form reads back (inventory-tng-31q3)."""
    place = Place(session)
    received(
        session,
        place,
        [{"item_id": place.cable.id, "quantity": "1234.5", "unit": place.cable.unit}],
    )
    field = f"counted_{place.cable.id}"
    pages = (("en", "1234.5"), ("de", "1234,5"))
    for catalogue in (ENGLISH, GERMAN):
        for language, written in pages:
            with speaking(catalogue):
                shown = admin_client.get(
                    f"{COUNTS}/{place.store.id}",
                    headers={"Accept-Language": language},
                )
            assert box_values(shown.text, field) == [written]
            assert f"{written} m" in text(shown)
    # Metres, perhaps with a decimal point: the keypad with one.
    assert read(shown.text).one("input", name=field, inputmode="decimal")


def test_a_count_puts_the_records_right(
    admin_client: TestClient, session: Session
) -> None:
    place = stocked(session)
    page = admin_client.get(f"{COUNTS}/{place.store.id}").text
    assert counted_box(page, place.item.id) == "5"
    # Counted each, so whole: the number keypad.
    assert read(page).one("input", name=f"counted_{place.item.id}", inputmode="numeric")
    done = count_at(
        admin_client,
        place.store.id,
        {
            f"counted_{place.item.id}": "3",
            "extra_item_id": str(place.cable.id),
            "extra_quantity": "10.5",
        },
    )
    assert done.headers["location"] == f"{COUNTS}?notice=counted&section=count#count"
    assert expected(session, place.store.id) == {
        place.item.id: Decimal(3),
        place.cable.id: Decimal("10.5"),
    }
    found, lost = counts_written(session)
    ada = session.scalars(select(Admin)).one()
    assert (found.to_location_id, lost.from_location_id) == (place.store.id,) * 2
    assert {found.admin_id, lost.admin_id} == {ada.id}
    assert "Count" in text(admin_client.get(COUNTS))


def test_a_count_that_matches_is_still_recorded(
    admin_client: TestClient, session: Session
) -> None:
    place = stocked(session)
    done = count_at(admin_client, place.store.id, {f"counted_{place.item.id}": "5"})
    assert (
        done.headers["location"] == f"{COUNTS}?notice=counted_same&section=count#count"
    )
    (clean,) = counts_written(session)
    assert clean.to_location_id == place.store.id
    assert (
        session.scalars(
            select(Movement).where(Movement.transaction_id == clean.id)
        ).all()
        == []
    )
    assert "as the records said" in text(admin_client.get(COUNTS))


def test_a_count_sent_twice_is_written_once(
    admin_client: TestClient, session: Session
) -> None:
    place = stocked(session)
    path = f"{COUNTS}/{place.store.id}"
    form = count_form(admin_client.get(path)) | {f"counted_{place.item.id}": "2"}
    admin_client.post(path, data=form)
    admin_client.post(path, data=form)
    assert len(counts_written(session)) == 1
    assert expected(session, place.store.id) == {place.item.id: Decimal(2)}


def boxes_refused(logs: list[MutableMapping[str, Any]]) -> list[str]:
    """The reasons a count was refused for its boxes, each logged
    (inventory-tng-0k3a): a package closed meanwhile, and the kinds of
    the boxes' own problems (web/form_problems.py)."""
    return [
        each["reason"]
        for each in logs
        if each["event"] == "count refused: a package closed meanwhile"
    ] + [each["kind"] for each in logs if each["event"] == "form refused for its boxes"]


def test_a_count_refuses_what_is_not_a_quantity(
    admin_client: TestClient, session: Session
) -> None:
    """Logged with its box and a kind from a fixed list, never what was
    typed (inventory-tng-0k3a, inventory-tng-v8sq)."""
    place = stocked(session)
    path = f"{COUNTS}/{place.store.id}"
    shown = count_form(admin_client.get(path))
    cases = (("lots", type_a_number(), "number"), ("1.5", WHOLE_UNITS, "not_whole"))
    for typed, problem, kind in cases:
        box = f"counted_{place.item.id}"
        with capture_logs() as logs:
            refused = admin_client.post(path, data=shown | {box: typed})
        assert refused.status_code == HTTPStatus.BAD_REQUEST
        assert str(problem) in text(refused)
        assert {
            "event": "form refused for its boxes",
            "form": "stock/count",
            "kind": kind,
            "boxes": [box],
            "log_level": "info",
        } in logs
    assert counts_written(session) == []


def test_a_count_naming_an_item_twice_is_refused(
    admin_client: TestClient, session: Session
) -> None:
    """The page cannot send this; a hand-made form can. Nothing is written,
    and the page says why, and the same key saves the count put right."""
    place = stocked(session)
    path = f"{COUNTS}/{place.store.id}"
    shown = count_form(admin_client.get(path)) | {f"counted_{place.item.id}": "3"}
    with capture_logs() as logs:
        refused = admin_client.post(
            path, data=shown | {f"counted_0{place.item.id}": "2"}
        )
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert {
        "event": "count refused: an item named twice",
        "reason": "named_twice",
        "location_id": place.store.id,
        "item_ids": [place.item.id],
        "log_level": "info",
    } in logs
    page = text(refused)
    assert "An item is on this form more than once." in page
    assert "Each item is counted once" in page
    assert str(ON_THE_FORM_TWICE) in page
    assert counts_written(session) == []
    assert expected(session, place.store.id) == {place.item.id: Decimal(5)}
    done = admin_client.post(path, data=shown)
    assert done.headers["location"] == f"{COUNTS}?notice=counted&section=count#count"
    assert expected(session, place.store.id) == {place.item.id: Decimal(3)}


@pytest.mark.parametrize(
    ("twice", "closed"),
    [(True, True), (True, False), (False, True)],
    ids=["both", "twice", "closed"],
)
def test_a_count_named_twice_and_closed_meanwhile_says_both_alerts(
    admin_client: TestClient, session: Session, twice: bool, closed: bool
) -> None:
    """Radios named on two lines, and an open spool counted though another
    copy of the form said it used up meanwhile: above the form, that an
    item is named twice, then that the spool was closed, each once
    (inventory-tng-nk28). Each alone is said alone, as before. Nothing is
    written."""
    spools = Spools(session)
    store, radio = spools.store.id, spools.place.item.id
    made = spools.opened()
    at = count_form_at(admin_client, store)
    if closed:
        used_up = {f"opened_{made.id}": "", f"state_{made.id}": "used_up"}
        assert (
            admin_client.post(f"{COUNTS}/{store}", data=at | used_up).status_code
            == HTTPStatus.SEE_OTHER
        )
    written = counts_written(session)
    form = at | {"key": str(uuid.uuid4()), f"opened_{made.id}": "300"}
    if twice:
        form |= {f"counted_{radio}": "3", f"counted_0{radio}": "2"}
    with capture_logs() as logs:
        refused = admin_client.post(f"{COUNTS}/{store}", data=form)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert (
        alerts_on(refused.text)
        == [str(place_routes.TWICE)] * twice + [str(RULES[CLOSED_MEANWHILE])] * closed
    )
    # Closed meanwhile is logged as that; named twice has a line of its
    # own, so its boxes are not logged again (inventory-tng-0k3a).
    assert boxes_refused(logs) == ([refusals.CLOSED] if closed else [])
    assert counts_written(session) == written


def test_something_else_here_listed_on_a_count_of_one_place_is_refused(
    admin_client: TestClient, session: Session
) -> None:
    """The page offers no item listed here; a hand-made form may name one,
    counted by form: it is said as on a store's count, with the place's
    name, its loose line marked (inventory-tng-fh0e). Nothing is written."""
    spools = Spools(session)
    cable = spools.cable.id
    path = f"{COUNTS}/{spools.store.id}"
    form = count_form(admin_client.get(path)) | {
        f"sealed_{cable}_{spools.spool.id}": "2",
        f"loose_{cable}": "0",
        "extra_item_id": str(cable),
        "extra_quantity": "3",
    }
    with capture_logs() as logs:
        refused = admin_client.post(path, data=form)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert {
        "event": "count refused: something else here listed there",
        "reason": "listed_elsewhere",
        "location_id": spools.store.id,
        "found_location_id": spools.store.id,
        "item_id": cable,
        "log_level": "info",
    } in logs
    # Its line marked, but logged once, as listed (inventory-tng-0k3a).
    assert boxes_refused(logs) == []
    page = read(refused.text)
    assert page.one("span", id=f"loose_{cable}-problem").text == str(TYPE_IT_HERE)
    assert (
        page.one("span", id="extra_item_id-problem").text
        == f"Listed under {spools.store.name} already."
    )
    assert (
        f"{spools.cable.name_shown} is already listed under {spools.store.name}."
        in text(refused)
    )
    assert "An item is on this form more than once." not in text(refused)
    assert counts_written(session) == []


def with_cable(session: Session, place: Place) -> None:
    """Twenty metres of cable received into the store, beside the radios."""
    received(
        session,
        place,
        [{"item_id": place.cable.id, "quantity": "20", "unit": place.cable.unit}],
    )


def test_a_save_during_a_count_still_applies(
    admin_client: TestClient, session: Session
) -> None:
    """The count is true for when its form was shown: three radios moved to
    the van meanwhile, and only the cable was counted, so it saves in one go
    and the move stands."""
    place = stocked(session)
    with_cable(session, place)
    path = f"{COUNTS}/{place.store.id}"
    shown = count_form(admin_client.get(path))
    write(session, place)  # Three radios to the van.
    done = admin_client.post(
        path,
        data=shown
        | {f"counted_{place.item.id}": "", f"counted_{place.cable.id}": "18"},
    )
    assert done.headers["location"] == f"{COUNTS}?notice=counted&section=count#count"
    assert expected(session, place.store.id) == {
        place.item.id: Decimal(2),
        place.cable.id: Decimal(18),
    }


def test_an_item_that_moved_while_counted_is_counted_again(
    admin_client: TestClient, session: Session
) -> None:
    """Three radios went to the van after the page was shown: the count of
    radios may be from before or after, so only the cable is saved, and the
    page asks for the radios again, as they are now."""
    place = stocked(session)
    with_cable(session, place)
    path = f"{COUNTS}/{place.store.id}"
    shown = count_form(admin_client.get(path))
    write(session, place)  # Three radios to the van.
    asked = admin_client.post(
        path,
        data=shown
        | {f"counted_{place.item.id}": "5", f"counted_{place.cable.id}": "18"},
    )
    assert asked.status_code == HTTPStatus.CONFLICT
    page = text(asked)
    assert "Saved 1 line. These moved while you counted" in page
    assert "0 in, 3 out; you typed 5" in page
    assert place.cable.name not in page.split("Something else here")[0]
    assert expected(session, place.store.id) == {
        place.item.id: Decimal(2),
        place.cable.id: Decimal(18),
    }
    again = count_form(asked)
    assert again["key"] != shown["key"]
    assert again["as_of"] != shown["as_of"]
    done = admin_client.post(path, data=again | {f"counted_{place.item.id}": "1"})
    assert done.headers["location"] == f"{COUNTS}?notice=counted&section=count#count"
    assert expected(session, place.store.id)[place.item.id] == Decimal(1)


def test_a_recount_sent_back_with_a_problem_asks_for_its_items_only(
    admin_client: TestClient, session: Session
) -> None:
    place = stocked(session)
    with_cable(session, place)
    path = f"{COUNTS}/{place.store.id}"
    shown = count_form(admin_client.get(path))
    write(session, place)  # Three radios to the van.
    asked = admin_client.post(
        path,
        data=shown
        | {f"counted_{place.item.id}": "5", f"counted_{place.cable.id}": "18"},
    )
    again = count_form(asked)
    refused = admin_client.post(
        path, data=again | {f"counted_{place.item.id}": "x", "counted_bad": "1"}
    )
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    page = refused.text
    assert box_values(page, f"counted_{place.item.id}")
    assert not box_values(page, f"counted_{place.cable.id}")
    assert "Count them again now." in text(refused)


def test_a_recount_refused_for_a_bad_number_keeps_its_figures(
    admin_client: TestClient, session: Session
) -> None:
    """Refused for a problem, the recount is shown again with what was
    typed, came in and went out while it was counted, as first shown
    (inventory-tng-up4h)."""
    place = stocked(session)
    path = f"{COUNTS}/{place.store.id}"
    shown = count_form(admin_client.get(path))
    write(session, place)  # Three radios to the van.
    asked = admin_client.post(path, data=shown | {f"counted_{place.item.id}": "5"})
    again = count_form(asked)
    refused = admin_client.post(path, data=again | {f"counted_{place.item.id}": "x"})
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    page = text(refused)
    assert "While you counted" in page
    assert "0 in, 3 out; you typed 5" in page
    assert count_form(refused) == again
    done = admin_client.post(path, data=again | {f"counted_{place.item.id}": "1"})
    assert done.status_code == HTTPStatus.SEE_OTHER
    assert expected(session, place.store.id)[place.item.id] == Decimal(1)


def test_a_recount_figures_sent_changed_change_only_what_is_shown(
    admin_client: TestClient, session: Session
) -> None:
    """A hand-made form's figures are only shown, and only of the items the
    recount asks for; one that is no number is left blank, and the count
    is written as typed."""
    place = stocked(session)
    with_cable(session, place)
    path = f"{COUNTS}/{place.store.id}"
    shown = count_form(admin_client.get(path))
    write(session, place)  # Three radios to the van.
    asked = admin_client.post(
        path,
        data=shown
        | {f"counted_{place.item.id}": "5", f"counted_{place.cable.id}": "18"},
    )
    again = count_form(asked)
    item = f"counted_{place.item.id}"
    made = again | {
        f"while_{place.item.id}": "7 8 9",
        f"while_{place.cable.id}": "1 2 3",
        "while_x": "4 5 6",
    }
    refused = admin_client.post(path, data=made | {item: "x"})
    assert "8 in, 9 out; you typed 7" in text(refused)
    assert "2 in, 3 out" not in text(refused)
    assert "5 in, 6 out" not in text(refused)
    assert not box_values(refused.text, f"counted_{place.cable.id}")
    for wrong in ("7 8", "x 8 9", "-1 8 9"):
        page = admin_client.post(
            path, data=again | {f"while_{place.item.id}": wrong, item: "x"}
        )
        assert " in, " not in text(page), wrong
    done = admin_client.post(path, data=made | {item: "1"})
    assert done.status_code == HTTPStatus.SEE_OTHER
    assert expected(session, place.store.id) == {
        place.item.id: Decimal(1),
        place.cable.id: Decimal(18),
    }


def test_a_recount_sent_back_leaves_out_an_item_there_is_not(
    admin_client: TestClient, session: Session
) -> None:
    place = stocked(session)
    path = f"{COUNTS}/{place.store.id}"
    shown = count_form(admin_client.get(path))
    write(session, place)  # Three radios to the van.
    asked = admin_client.post(path, data=shown | {f"counted_{place.item.id}": "5"})
    again = count_form(asked)
    again["items"] += f" {INTEGER_MAX}"
    refused = admin_client.post(path, data=again | {f"counted_{place.item.id}": "x"})
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert box_values(refused.text, f"counted_{place.item.id}")
    assert not box_values(refused.text, f"counted_{INTEGER_MAX}")


def test_something_else_here_held_but_not_recounted_is_refused_with_its_line(
    admin_client: TestClient, session: Session
) -> None:
    """The recount asks for the radios only; something else here names the
    cable the store holds: refused as on a full count, the cable's line
    added under the store to type it on, nothing written, everything typed
    kept (Ali, 2026-11-22, inventory-tng-oazl)."""
    place = stocked(session)
    with_cable(session, place)
    radio, cable = place.item.id, place.cable.id
    path = f"{COUNTS}/{place.store.id}"
    shown = count_form(admin_client.get(path))
    write(session, place)  # Three radios to the van.
    asked = admin_client.post(
        path, data=shown | {f"counted_{radio}": "5", f"counted_{cable}": "20"}
    )
    assert asked.status_code == HTTPStatus.CONFLICT
    again = count_form(asked)
    assert again["items"] == str(radio)
    form = again | {
        f"counted_{radio}": "1",
        "extra_item_id": str(cable),
        "extra_quantity": "2",
    }
    with capture_logs() as logs:
        refused = admin_client.post(path, data=form)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert {
        "event": "count refused: something else here listed there",
        "reason": "listed_elsewhere",
        "location_id": place.store.id,
        "found_location_id": place.store.id,
        "item_id": cable,
        "log_level": "info",
    } in logs
    assert (
        f"{place.cable.name_shown} is already listed under {place.store.name}. "
        "Type what you found on its line there. Nothing was saved, and what "
        "you typed is kept."
    ) in text(refused)
    page = read(refused.text)
    assert page.one("span", id=f"counted_{cable}-problem").text == str(TYPE_IT_HERE)
    assert (
        page.one("span", id="extra_item_id-problem").text
        == f"Listed under {place.store.name} already."
    )
    assert f"{place.cable.name_shown} 20 m" in words_on(refused.text)
    assert counted_box(refused.text, radio) == "1"
    assert page.one("input", name="extra_quantity").attrs["value"] == "2"
    picked = options(page.one("select", name="extra_item_id"))
    assert [value for value, _, chosen in picked if chosen] == [str(cable)]
    assert sorted(count_form(refused)["items"].split()) == sorted(
        [str(radio), str(cable)]
    )
    assert expected(session, place.store.id) == {
        radio: Decimal(2),
        cable: Decimal(20),
    }
    # Typed on its line, the recount saves both.
    done = admin_client.post(
        path,
        data=count_form(refused)
        | {
            f"counted_{radio}": "1",
            f"counted_{cable}": "22",
            "extra_item_id": "",
            "extra_quantity": "",
        },
    )
    assert done.headers["location"] == f"{COUNTS}?notice=counted&section=count#count"
    assert expected(session, place.store.id) == {
        radio: Decimal(1),
        cable: Decimal(22),
    }


def test_something_else_here_held_by_form_but_not_recounted_marks_its_loose_line(
    admin_client: TestClient, session: Session
) -> None:
    """The cable, held in sealed spools, is counted by form: the line added
    for it is marked on its loose units (inventory-tng-oazl)."""
    spools = Spools(session)
    radio, cable = spools.place.item.id, spools.cable.id
    received(
        session,
        spools.place,
        [{"item_id": radio, "quantity": "5", "unit": spools.place.item.unit}],
    )
    path = f"{COUNTS}/{spools.store.id}"
    form = count_form(admin_client.get(path)) | {
        "items": str(radio),
        f"counted_{radio}": "5",
        "extra_item_id": str(cable),
        "extra_quantity": "3",
    }
    refused = admin_client.post(path, data=form)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    page = read(refused.text)
    assert page.one("span", id=f"loose_{cable}-problem").text == str(TYPE_IT_HERE)
    assert page.all("input", name=f"sealed_{cable}_{spools.spool.id}")
    assert counts_written(session) == []


def test_something_else_here_with_an_opening_waiting_but_not_recounted_is_refused(
    admin_client: TestClient, registered_client: TestClient, session: Session
) -> None:
    """An opening waits in the store, all its cable moved out since: the
    records hold none there, but a full count asks for it by form, so the
    recount refuses it too, its loose line marked (inventory-tng-oazl)."""
    spools = Spools(session, tracked=False)
    opening_raised(registered_client, spools)
    spools.move(
        Entry(spools.cable.id, Decimal(305), spools.sealed, spools.sealed),
        Entry(spools.cable.id, Decimal(305), LOOSE, LOOSE),
    )
    radio, cable = spools.place.item.id, spools.cable.id
    path = f"{COUNTS}/{spools.store.id}"
    shown = count_form(admin_client.get(path))
    assert cable not in expected(session, spools.store.id)
    form = shown | {
        "items": str(radio),
        f"counted_{radio}": "5",
        "extra_item_id": str(cable),
        "extra_quantity": "3",
    }
    refused = admin_client.post(path, data=form)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    page = read(refused.text)
    assert page.one("span", id=f"loose_{cable}-problem").text == str(TYPE_IT_HERE)
    assert counts_written(session) == []


def test_a_count_whose_every_line_moved_writes_nothing(
    admin_client: TestClient, session: Session
) -> None:
    place = stocked(session)
    path = f"{COUNTS}/{place.store.id}"
    shown = count_form(admin_client.get(path))
    write(session, place)  # Three radios to the van.
    asked = admin_client.post(path, data=shown | {f"counted_{place.item.id}": "5"})
    assert asked.status_code == HTTPStatus.CONFLICT
    assert "Saved" not in text(asked)
    assert counts_written(session) == []


@pytest.mark.parametrize("field", ["as_of", "seen"])
def test_a_count_needs_the_moment_it_was_shown(
    admin_client: TestClient, session: Session, field: str
) -> None:
    place = stocked(session)
    path = f"{COUNTS}/{place.store.id}"
    shown = count_form(admin_client.get(path))
    for sent in ("", "²", "-1", str(2**31)):
        refused = admin_client.post(
            path, data=shown | {field: sent, f"counted_{place.item.id}": "5"}
        )
        assert refused.status_code == HTTPStatus.NOT_FOUND
    assert counts_written(session) == []


def test_a_count_shown_again_for_a_problem_keeps_its_moment(
    admin_client: TestClient, session: Session
) -> None:
    """What was typed is as of when the form was first shown, so the form
    shown again to fix a line keeps that moment, not a later one."""
    place = stocked(session)
    with_cable(session, place)
    path = f"{COUNTS}/{place.store.id}"
    shown = count_form(admin_client.get(path))
    write(
        session,
        place,
        lines=[{"item_id": place.item.id, "quantity": "5", "unit": place.item.unit}],
    )
    refused = admin_client.post(
        path,
        data=shown
        | {f"counted_{place.item.id}": "5", f"counted_{place.cable.id}": "x"},
    )
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert count_form(refused)["as_of"] == shown["as_of"]
    # No recount: no While you counted column (inventory-tng-up4h).
    assert "While you counted" not in refused.text
    # Every radio has gone since, but the radios' line is still there.
    assert counted_box(refused.text, place.item.id) == "5"


def test_a_count_sent_again_after_a_later_move_is_not_asked_again(
    admin_client: TestClient, session: Session
) -> None:
    """The first send saved every line: a move after it does not make the
    second send ask for the radios again."""
    place = stocked(session)
    path = f"{COUNTS}/{place.store.id}"
    form = count_form(admin_client.get(path)) | {f"counted_{place.item.id}": "4"}
    assert admin_client.post(path, data=form).status_code == HTTPStatus.SEE_OTHER
    write(session, place)  # Three radios to the van.
    again = admin_client.post(path, data=form)
    assert again.headers["location"] == f"{COUNTS}?notice=counted&section=count#count"
    assert expected(session, place.store.id) == {place.item.id: Decimal(1)}


def test_showing_a_count_form_locks_nothing(
    admin_client: TestClient, session: Session
) -> None:
    """Its moment is read, not held (inventory-tng-0um): volunteers' saves
    at the place go on while it is shown."""
    place = stocked(session)
    with counting(session) as sent:
        assert (
            admin_client.get(f"{COUNTS}/{place.store.id}").status_code == HTTPStatus.OK
        )
    assert not [each for each in sent if " FOR " in each]


def test_a_count_of_a_place_changed_before_its_moment_is_shown_again(
    admin_client: TestClient, session: Session
) -> None:
    """A save there older than the form's moment that it did not see (one
    under way as it was shown, committed after, as
    test_a_save_under_way_as_the_form_was_shown_refuses_the_count makes):
    nothing is written, and the form is shown again as it is now, keeping
    what was typed, to check and send again."""
    place = stocked(session)
    path = f"{COUNTS}/{place.store.id}"
    shown = count_form(admin_client.get(path))
    unseen = shown | {"seen": str(int(shown["seen"]) - 1)}
    with capture_logs() as logs:
        refused = admin_client.post(
            path, data=unseen | {f"counted_{place.item.id}": "4"}
        )
    assert refused.status_code == HTTPStatus.CONFLICT
    assert str(SAVED_AS_SHOWN) in text(refused)
    assert counts_written(session) == []
    again = count_form(refused)
    assert again["key"] != shown["key"]
    assert (again["as_of"], again["seen"]) == (shown["as_of"], shown["seen"])
    assert counted_box(refused.text, place.item.id) == "4"
    assert {
        "event": "change refused by a rule",
        "rule": "changed_since_shown",
        "location_id": place.store.id,
        "log_level": "info",
    } in logs
    done = admin_client.post(path, data=again | {f"counted_{place.item.id}": "4"})
    assert done.headers["location"] == f"{COUNTS}?notice=counted&section=count#count"


def receive(session: Session, place: Place) -> None:
    """Three radios received into the store. Committed tests may not write
    the ledger (APPEND_ONLY), so the caller rolls it back."""
    received(session, place)


@pytest.mark.concurrency
def test_a_count_form_does_not_wait_for_a_save_under_way_at_the_place(
    committed: Committed,
) -> None:
    """Its moment is read without the place's lock (inventory-tng-0um): a
    save under way there is left out of it, not waited for."""
    place = committed_place(committed)
    saving = committed.session()
    receive(saving, place)
    counting = committed.session()
    counting.execute(sql_text("SET LOCAL lock_timeout = '100ms'"))
    assert moment(counting, place.store.id) == Moment(as_of=0, seen=0)
    counting.rollback()
    saving.rollback()


def _into_store(place: Place) -> dict[str, object]:
    return {
        "kind": "receipt",
        "from_location_id": None,
        "to_location_id": place.store.id,
    }


def _into_van(place: Place) -> dict[str, object]:
    return _into_store(place) | {"to_location_id": place.van.id}


# A save under way as a count form of the store is shown, drawing its id
# before a later save there that commits first: its fields (Place.batch's
# default is a move out of the store), whether it commits, and whether the
# count is refused.
UNDER_WAY: Final[dict[str, tuple[Callable[[Place], dict[str, object]], bool, bool]]] = {
    "into the place": (_into_store, True, True),
    "out of the place": (lambda _: {}, True, True),
    "at another place": (_into_van, True, False),
    "rolled back": (_into_store, False, False),
}


@pytest.mark.concurrency
@pytest.mark.parametrize("case", UNDER_WAY)
def test_a_save_under_way_as_the_form_was_shown_refuses_the_count(
    own_committed: Committed, case: str
) -> None:
    """A save at the place that drew its id before a later one there, and
    commits after the form was shown, is older than the form's moment but
    was not in it: the count, holding the place, finds it and is refused,
    writing nothing. One at another place, or one rolled back, leaving a
    gap in the ids, refuses nothing."""
    fields, commits, refuses = UNDER_WAY[case]
    setup = own_committed.session()
    place = Place(setup)
    admin, _ = new_admin(setup)
    setup.commit()
    saving = own_committed.session()
    early = write(saving, place, **fields(place))
    later = own_committed.session()
    late = received(
        later,
        place,
        [{"item_id": place.cable.id, "quantity": "20", "unit": place.cable.unit}],
    )
    later.commit()
    assert early.id < late.id
    counting = own_committed.session()
    shown = moment(counting, place.store.id)
    assert shown == Moment(as_of=late.id, seen=1)
    counting.rollback()
    if commits:
        saving.commit()
    else:
        saving.rollback()

    def count() -> Counted:
        return record_count(
            counting,
            uuid.uuid4(),
            admin.id,
            place.store.id,
            [(place.cable.id, Decimal(18))],
            shown,
        )

    if refuses:
        with pytest.raises(RuleBroken) as refused:
            count()
        assert refused.value.rule == "changed_since_shown"
        counting.rollback()
        assert counts_written(counting) == []
    else:
        count()
        assert len(counts_written(counting)) == 1
        counting.rollback()


@pytest.mark.concurrency
def test_a_count_form_does_not_hold_up_saves(committed: Committed) -> None:
    """The form keeps its moment, not the lock: a save at the place goes
    ahead while the form is still being made."""
    place = committed_place(committed)
    counting = committed.session()
    moment(counting, place.store.id)
    saving = committed.session()
    receive(saving, place)
    saving.rollback()
    counting.rollback()


@pytest.mark.concurrency
def test_a_save_at_the_place_waits_for_a_count(
    committed: Committed, owner_engine: Engine
) -> None:
    """Before it has an id: one drawn first could be committed after the
    count's moment, though lower (inventory-tng-099)."""
    place = committed_place(committed)
    counting = committed.session()
    lock_place(counting, place.store.id)
    before = ids_drawn(owner_engine)
    saving = committed.session()
    worker = committed.blocked(saving, lambda: receive(saving, place))
    assert ids_drawn(owner_engine) == before
    counting.rollback()
    assert worker.finished().error is None
    saving.rollback()


def ids_drawn(owner_engine: Engine) -> tuple[int, bool]:
    """How far the ledger's ids have been handed out: read as the owner, as
    the app has no privileges on the sequence, nor needs any."""
    with owner_engine.connect() as connection:
        last, called = connection.execute(
            sql_text("SELECT last_value, is_called FROM ledger_transaction_id_seq")
        ).one()
    return last, called


@pytest.mark.concurrency
@pytest.mark.end_to_end
def test_a_count_form_reads_its_moment_and_figures_on_one_snapshot(
    committed: Committed,
    make_client: Callable[..., TestClient],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """On a session of its own, as in production: REPEATABLE READ, so a
    save committing between its moment and its figures is in neither, and
    a count of what it shows is not refused for one it did."""
    place = committed_place(committed)
    setup = committed.session()
    _, totp = new_admin(setup)
    setup.commit()
    seen = isolation_seen(monkeypatch, place_routes, "moment")
    client = make_client(own_sessions=True)
    assert sign_in_with(client, key=totp).status_code == HTTPStatus.SEE_OTHER
    assert client.get(f"{COUNTS}/{place.store.id}").status_code == HTTPStatus.OK
    assert seen == [("repeatable read", "on")]


def test_a_key_written_at_another_place_lets_no_other_place_through(
    admin_client: TestClient, session: Session
) -> None:
    """A form sent again gets its first answer, but only at the place it
    was written for: its key opens no other place that cannot be counted."""
    place = stocked(session)
    retire(session, place.van)
    path = f"{COUNTS}/{place.store.id}"
    form = count_form(admin_client.get(path)) | {f"counted_{place.item.id}": "5"}
    assert admin_client.post(path, data=form).status_code == HTTPStatus.SEE_OTHER
    elsewhere = admin_client.post(f"{COUNTS}/{place.van.id}", data=form)
    assert elsewhere.status_code == HTTPStatus.NOT_FOUND
    assert len(counts_written(session)) == 1


# A count of some items only (Ali, 2026-11-15, inventory-tng-hnv).


def test_a_count_can_show_one_item(admin_client: TestClient, session: Session) -> None:
    place = stocked(session)
    with_cable(session, place)
    path = f"{COUNTS}/{place.store.id}"
    page = admin_client.get(f"{path}?item={place.cable.id}")
    assert box_values(page.text, f"counted_{place.cable.id}")
    assert not box_values(page.text, f"counted_{place.item.id}")
    assert ("post", f"{path}?item={place.cable.id}") in forms(page.text)
    words = text(page)
    assert f"Only {place.cable.name}. Only these are counted" in words
    assert ("Show all", path) in links(page.text)
    # Nothing else of it to add at the foot.
    assert "Something else here" not in words


def test_an_item_asked_for_is_shown_though_none_is_there(
    admin_client: TestClient, session: Session
) -> None:
    place = stocked(session)
    page = admin_client.get(f"{COUNTS}/{place.store.id}?item={place.cable.id}").text
    assert counted_box(page, place.cable.id) == "0"
    assert not box_values(page, f"counted_{place.item.id}")


def test_a_count_can_show_the_items_a_search_finds(
    admin_client: TestClient, session: Session
) -> None:
    """As the items list searches: typos forgiven."""
    place = stocked(session)
    with_cable(session, place)
    path = f"{COUNTS}/{place.store.id}"
    page = admin_client.get(f"{path}?q=litebeem")
    assert box_values(page.text, f"counted_{place.item.id}")
    assert not box_values(page.text, f"counted_{place.cable.id}")
    assert ("post", f"{path}?q=litebeem") in forms(page.text)
    assert "Only items matching “litebeem”." in text(page)
    nothing = admin_client.get(f"{path}?q=zzzzzzzz")
    assert "Nothing here matches." in text(nothing)
    # Saved, it would record the place counted, though nothing was.
    assert "Save the count" not in text(nothing)
    # A search of nothing once folded, or an item there is not: all shown.
    for odd in ("?q=%CC%81", "?item=x", f"?item={INTEGER_MAX}"):
        every = admin_client.get(f"{path}{odd}").text
        assert box_values(every, f"counted_{place.cable.id}"), odd
        assert box_values(every, f"counted_{place.item.id}"), odd
        assert "Show all" not in every, odd


def test_a_count_of_one_item_leaves_the_others_as_they_are(
    admin_client: TestClient, session: Session
) -> None:
    place = stocked(session)
    with_cable(session, place)
    path = f"{COUNTS}/{place.store.id}?item={place.cable.id}"
    done = admin_client.post(
        path,
        data=count_form(admin_client.get(path)) | {f"counted_{place.cable.id}": "18"},
    )
    assert done.headers["location"] == f"{COUNTS}?notice=counted&section=count#count"
    assert expected(session, place.store.id) == {
        place.item.id: Decimal(5),
        place.cable.id: Decimal(18),
    }


def test_a_count_sent_back_keeps_its_filter(
    admin_client: TestClient, session: Session
) -> None:
    place = stocked(session)
    with_cable(session, place)
    path = f"{COUNTS}/{place.store.id}?item={place.cable.id}&q=cable"
    refused = admin_client.post(
        path,
        data=count_form(admin_client.get(path)) | {f"counted_{place.cable.id}": "x"},
    )
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert counted_box(refused.text, place.cable.id) == "x"
    assert not box_values(refused.text, f"counted_{place.item.id}")
    assert ("post", path) in forms(refused.text)
    assert f"Only {place.cable.name} matching “cable”." in text(refused)


def test_a_recount_keeps_its_filter(admin_client: TestClient, session: Session) -> None:
    place = stocked(session)
    with_cable(session, place)
    path = f"{COUNTS}/{place.store.id}?q=litebeam"
    shown = count_form(admin_client.get(path))
    write(session, place)  # Three radios to the van.
    asked = admin_client.post(path, data=shown | {f"counted_{place.item.id}": "5"})
    assert asked.status_code == HTTPStatus.CONFLICT
    assert ("post", path) in forms(asked.text)
    assert "Only items matching “litebeam”." in text(asked)


def test_a_recount_shows_each_item_it_asks_for_though_the_search_no_longer_finds_it(
    admin_client: TestClient, session: Session
) -> None:
    """Renamed meanwhile, a moved item is still asked for again, not left
    out of sight with its line unwritten."""
    place = stocked(session)
    path = f"{COUNTS}/{place.store.id}?q=litebeam"
    shown = count_form(admin_client.get(path))
    write(session, place)  # Three radios to the van.
    place.item.search_text = "renamed"
    session.commit()
    asked = admin_client.post(path, data=shown | {f"counted_{place.item.id}": "5"})
    assert asked.status_code == HTTPStatus.CONFLICT
    assert box_values(asked.text, f"counted_{place.item.id}")
    assert "Nothing here matches." not in text(asked)


# A retired item a count may bring to zero (Ali, 2026-11-24,
# inventory-tng-a97r).


def short_of_retired(admin_client: TestClient, session: Session) -> Place:
    """The bead's example: the store is counted at 2 radios, written off
    to nothing, and the radio retired; then a take of 2 queued on a phone
    before the retire is saved, so the store holds -2."""
    place = stocked(session, "2")
    count_at(admin_client, place.store.id, {f"counted_{place.item.id}": "0"})
    retire(session, place.item)
    line = {"item_id": place.item.id, "quantity": "2", "unit": place.item.unit}
    write(
        session,
        place,
        kind="install",
        to_location_id=None,
        install_number=1234,
        lines=[line],
    )
    assert expected(session, place.store.id) == {place.item.id: Decimal(-2)}
    return place


def test_a_retired_item_short_at_a_place_is_counted_to_zero(
    admin_client: TestClient, session: Session
) -> None:
    place = short_of_retired(admin_client, session)
    assert place.store.name in text(admin_client.get(NEEDS_COUNTING))
    path = f"{COUNTS}/{place.store.id}"
    for shown in (path, f"{path}?item={place.item.id}", f"{path}?q=litebeam"):
        page = admin_client.get(shown)
        assert box_values(page.text, f"counted_{place.item.id}"), shown
        assert f"{place.item.name} -2 each less than nothing" in words_on(page.text)
    count_at(admin_client, place.store.id, {f"counted_{place.item.id}": "0"})
    assert expected(session, place.store.id) == {}
    assert place.store.name not in text(admin_client.get(NEEDS_COUNTING))


def test_a_retired_item_with_stock_left_is_counted_to_zero(
    admin_client: TestClient, session: Session
) -> None:
    place = stocked(session)
    retire(session, place.item)
    page = admin_client.get(f"{COUNTS}/{place.store.id}").text
    assert counted_box(page, place.item.id) == "5"
    count_at(admin_client, place.store.id, {f"counted_{place.item.id}": "0"})
    assert expected(session, place.store.id) == {}


def test_a_retired_item_at_zero_is_not_offered(
    admin_client: TestClient, session: Session
) -> None:
    place = stocked(session)
    count_at(admin_client, place.store.id, {f"counted_{place.item.id}": "0"})
    retire(session, place.item)
    path = f"{COUNTS}/{place.store.id}"
    for shown in (path, f"{path}?item={place.item.id}"):
        page = admin_client.get(shown).text
        assert not box_values(page, f"counted_{place.item.id}"), shown
        picker = read(page).all("select", name="extra_item_id")
        choices = [value for each in picker for value, _, _ in options(each)]
        assert str(place.item.id) not in choices, shown


def test_a_retired_item_netted_to_nothing_but_not_by_form_is_counted_to_zero(
    admin_client: TestClient, session: Session
) -> None:
    """Loose cable taken from a store holding only sealed spools, after the
    cable was retired: nothing in all, but sealed and loose are wrong, so
    the form still offers it, by form, to count to zero."""
    spools = netted_retired(session)
    cable = spools.cable.id
    shown = admin_client.get(f"{COUNTS}/{spools.store.id}?item={cable}")
    assert box_values(shown.text, f"sealed_{cable}_{spools.spool.id}")
    assert box_values(shown.text, f"loose_{cable}")
    lines = {f"sealed_{cable}_{spools.spool.id}": "0", f"loose_{cable}": "0"}
    count_at(admin_client, spools.store.id, lines, count_form(shown))
    assert held_by_form(session, spools.store.id, cable) == {}
