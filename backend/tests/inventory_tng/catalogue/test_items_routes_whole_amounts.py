"""An item counted each has whole amounts on its page: its Reorder at
refuses a decimal, and its amount boxes show the number keypad, while an
item in another unit keeps decimals and the decimal keypad (Ali,
2026-11-22; inventory-tng-qt6z). Nor is an item changed to each while a
current package of it holds, or is too short to use below, a fraction
(Ali, 2026-11-23; inventory-tng-fa5i)."""

from collections.abc import Callable
from decimal import Decimal
from http import HTTPStatus
from typing import Final

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy.orm import Session
from structlog.testing import capture_logs

from inventory_tng.catalogue import items
from inventory_tng.catalogue.paths import ITEMS
from inventory_tng.models.catalogue import Category, Item, ItemPackage
from inventory_tng.web import forms as web_forms
from inventory_tng.web.forms import CHANGED, RULES, WHOLE_UNITS

from helpers.items import NOW, new_item, shown_item_form
from helpers.markup import problem, read, text
from helpers.rows import add, history, item_fields, shown


@pytest.mark.parametrize(("unit", "keyboard"), [("each", "numeric"), ("m", "decimal")])
def test_its_amount_boxes_show_the_keypad_its_unit_takes(
    admin_client: TestClient,
    session: Session,
    radios: Category,
    unit: str,
    keyboard: str,
) -> None:
    item = new_item(session, radios, unit=unit)
    item.track_opened = True  # Else it has no Too short to use box.
    add(session, ItemPackage(item_id=item.id, name="Box", size=Decimal(10)))
    boxes = read(admin_client.get(f"{ITEMS}/{item.id}").text)
    assert boxes.one("input", name="minimum").attrs["inputmode"] == keyboard
    assert boxes.one("input", name="short_below").attrs["inputmode"] == keyboard
    # The package's Contains, and the new package's.
    sizes = boxes.all("input", name="size")
    assert [box.attrs["inputmode"] for box in sizes] == [keyboard, keyboard]


@pytest.mark.parametrize(
    ("unit", "status", "kept"),
    [
        ("each", HTTPStatus.BAD_REQUEST, None),
        ("m", HTTPStatus.SEE_OTHER, Decimal("2.5")),
    ],
)
def test_reorder_at_is_whole_for_an_item_counted_each(
    admin_client: TestClient,
    session: Session,
    radios: Category,
    unit: str,
    status: int,
    kept: Decimal | None,
) -> None:
    item = new_item(session, radios, unit=unit)
    sent = admin_client.post(
        f"{ITEMS}/{item.id}", data=shown_item_form(item, minimum="2.5")
    )
    session.refresh(item)
    assert sent.status_code == status
    assert item.minimum == kept


def test_the_database_refusing_a_fractional_reorder_at_says_so_beside_it(
    admin_client: TestClient,
    session: Session,
    radios: Category,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Should the form let one by, the database's check refuses it, in the
    form's words beside the box (inventory-tng-gfes)."""
    monkeypatch.setattr(web_forms, "whole_enough", lambda _unit, _amount: True)
    item = new_item(session, radios, unit="each")
    form = shown_item_form(item, minimum="2.5")
    with capture_logs() as logs:
        refused = admin_client.post(f"{ITEMS}/{item.id}", data=form)
    session.refresh(item)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert problem(refused.text, "minimum") == str(WHOLE_UNITS)
    assert item.minimum is None
    # The form's own check let it by: said, by id.
    (line,) = [line for line in logs if line["log_level"] == "warning"]
    assert line["item_id"] == item.id


def test_reorder_at_is_checked_against_the_unit_sent(
    admin_client: TestClient, session: Session, radios: Category
) -> None:
    """A change to each with a decimal Reorder at is refused, and the box
    comes back with the keypad of the unit it was checked against."""
    item = new_item(session, radios, unit="m")
    form = shown_item_form(item, unit="each", minimum="2.5")
    refused = admin_client.post(f"{ITEMS}/{item.id}", data=form)
    session.refresh(item)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert problem(refused.text, "minimum") == str(WHOLE_UNITS)
    assert (item.unit, item.minimum) == ("m", None)
    box = read(refused.text).one("input", name="minimum")
    assert box.attrs["inputmode"] == "numeric"


def _packaged(
    session: Session, radios: Category, **package: object
) -> tuple[Item, ItemPackage]:
    """A cable in m, its opened ones followed, so each package has a Too
    short to use box, with a Reel package, as `package` says."""
    cable = new_item(session, radios, name="Cable", unit="m")
    cable.track_opened = True
    reel = ItemPackage(item_id=cable.id, name="Reel", size=Decimal(305))
    for column, value in package.items():
        setattr(reel, column, value)
    return cable, add(session, reel)


# What a refused switch to each says of the Reel package as each case
# leaves it (Ali, 2026-11-23).
FRACTIONS: Final = [
    pytest.param(
        {"size": Decimal("30.5"), "short_below": Decimal("1.5")},
        "The Reel package contains 30.5: change that to a whole number, or retire "
        "the package, before switching the item count to each.",
        id="contains",
    ),
    pytest.param(
        {"short_below": Decimal("1.5")},
        "The Reel package has a fraction (1.5): set it to a whole number from 1 "
        "to 304 before switching the item count to each.",
        id="too-short",
    ),
]


@pytest.mark.parametrize(("package", "switching"), FRACTIONS)
def test_a_change_to_each_is_refused_while_a_package_has_a_fraction(
    admin_client: TestClient,
    session: Session,
    radios: Category,
    package: dict[str, object],
    switching: str,
) -> None:
    """Said beside the unit, naming the package and the amount, with a
    decimal Reorder at refused beside it too."""
    cable, _reel = _packaged(session, radios, **package)
    form = shown_item_form(cable, unit="each", minimum="2.5")
    refused = admin_client.post(f"{ITEMS}/{cable.id}", data=form)
    session.refresh(cable)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert problem(refused.text, "unit") == switching
    assert problem(refused.text, "minimum") == str(WHOLE_UNITS)
    assert cable.unit == "m"


def _outlined(page: str) -> list[dict[str, str]]:
    """The Too short to use boxes outlined on the page, as their
    attributes."""
    boxes = read(page).all("input", name="short_below")
    return [box.attrs for box in boxes if box.attrs.get("aria-invalid")]


@pytest.mark.parametrize(
    ("package", "outlined"),
    [
        ({"short_below": Decimal("1.5")}, True),
        # Its Contains is said instead.
        ({"size": Decimal("30.5"), "short_below": Decimal("1.5")}, False),
    ],
)
def test_the_too_short_box_a_refused_switch_means_is_outlined(
    admin_client: TestClient,
    session: Session,
    radios: Category,
    package: dict[str, object],
    outlined: bool,
) -> None:
    """Only that package's, tied to the words beside the unit; none on
    the page as first shown."""
    cable, reel = _packaged(session, radios, **package)
    add(session, ItemPackage(item_id=cable.id, name="Drum", size=Decimal(500)))
    assert _outlined(admin_client.get(f"{ITEMS}/{cable.id}").text) == []
    form = shown_item_form(cable, unit="each")
    refused = admin_client.post(f"{ITEMS}/{cable.id}", data=form)
    boxes = _outlined(refused.text)
    if not outlined:
        assert boxes == []
        return
    [box] = boxes
    assert box["aria-invalid"] == "true"
    # The problem first, then the box's unit (inventory-tng-0mor).
    unit = f"unit-short_below-{reel.id}"
    assert box["aria-describedby"] == f"unit-problem {unit}"
    assert box["value"] == str(package["short_below"])


@pytest.mark.parametrize(
    ("unit", "package"),
    [
        # A retired package may keep its fraction.
        ("each", {"size": Decimal("30.5"), "retired_at": NOW}),
        ("each", {"short_below": Decimal(2)}),
        # Only each is counted whole.
        ("ft", {"size": Decimal("30.5"), "short_below": Decimal("1.5")}),
    ],
)
def test_a_unit_change_is_saved_while_no_current_package_breaks_it(
    admin_client: TestClient,
    session: Session,
    radios: Category,
    unit: str,
    package: dict[str, object],
) -> None:
    cable, _ = _packaged(session, radios, **package)
    form = shown_item_form(cable, unit=unit)
    assert (
        admin_client.post(f"{ITEMS}/{cable.id}", data=form).status_code
        == HTTPStatus.SEE_OTHER
    )
    session.refresh(cable)
    assert cable.unit == unit


def _first(
    monkeypatch: pytest.MonkeyPatch, name: str, meanwhile: Callable[[Session], object]
) -> None:
    """items' `name` does `meanwhile` first, as another request committed
    just before it took the catalogue lock."""
    real = getattr(items, name)

    def after(session: Session, *args: object, **kwargs: object) -> object:
        meanwhile(session)
        return real(session, *args, **kwargs)

    monkeypatch.setattr(items, name, after)


def test_a_fraction_on_a_package_meanwhile_refuses_a_change_to_each(
    admin_client: TestClient,
    session: Session,
    radios: Category,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Checked again under the lock: a package given a fraction after the
    form was checked."""
    cable, reel = _packaged(session, radios)

    def short(s: Session) -> None:
        items.package_settings(
            s,
            s.get_one(ItemPackage, reel.id),
            Decimal("1.5"),
            None,
            shown_unit=None,
            seen=None,
        )

    _first(monkeypatch, "save", short)
    form = shown_item_form(cable, unit="each")
    refused = admin_client.post(f"{ITEMS}/{cable.id}", data=form)
    session.refresh(cable)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    # The savepoint undid that too, so none is named now.
    assert problem(refused.text, "unit") == str(WHOLE_UNITS)
    assert cable.unit == "m"


def test_a_package_fraction_is_refused_once_its_item_is_each_meanwhile(
    admin_client: TestClient,
    session: Session,
    radios: Category,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Its form checked the amount against the unit before the lock: the
    unit is read again under it."""
    cable, reel = _packaged(session, radios)
    _first(monkeypatch, "add_package", _to_each(cable))
    refused = admin_client.post(
        f"{ITEMS}/{cable.id}/packages",
        data={"package_name": "Drum", "size": "30.5", "unit_shown": "m"},
    )
    session.refresh(reel)
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert problem(refused.text, "size") == str(WHOLE_UNITS)
    assert (reel.size, reel.short_below) == (Decimal(305), None)


def test_a_package_settings_form_is_refused_once_its_item_is_each_meanwhile(
    admin_client: TestClient,
    session: Session,
    radios: Category,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A package's own form is refused before its amounts are checked, as
    changed since: the switch moved its unit, and so its version
    (test_items_routes_editing)."""
    cable, reel = _packaged(session, radios)
    _first(monkeypatch, "package_settings", _to_each(cable))
    refused = admin_client.post(
        f"{ITEMS}/{cable.id}/packages/{reel.id}/settings",
        data={
            "short_below": "1.5",
            "minimum_sealed": "",
            "package_version": shown(reel),
            "unit_shown": "m",
        },
    )
    session.refresh(reel)
    assert refused.status_code == HTTPStatus.CONFLICT
    assert str(RULES[CHANGED]) in text(refused)
    assert (reel.size, reel.short_below) == (Decimal(305), None)


def _to_each(cable: Item) -> Callable[[Session], None]:
    """A save switching `cable` to each, as another admin's meanwhile."""

    def to_each(s: Session) -> None:
        item = s.get_one(Item, cable.id)
        items.save(s, item, item_fields(item, unit="each"), seen=None)

    return to_each


def test_a_switch_to_each_clears_a_too_short_length_no_whole_number_fits(
    admin_client: TestClient, session: Session, radios: Category
) -> None:
    """A package holding 1 can only be too short to use below a fraction,
    which catches only an empty one: cleared by itself as the item saves,
    with nothing said, its history keeping it (Ali, 2026-11-23)."""
    cable, reel = _packaged(
        session, radios, size=Decimal(1), short_below=Decimal("0.5")
    )
    form = shown_item_form(cable, unit="each")
    done = admin_client.post(f"{ITEMS}/{cable.id}", data=form)
    session.refresh(cable)
    session.refresh(reel)
    assert done.headers["location"] == f"{ITEMS}/{cable.id}?notice=saved"
    assert (cable.unit, reel.short_below) == ("each", None)
    # Then its unit follows its item's, a change of its own.
    cleared, followed = history(session, "item_package", reel.id)[-2:]
    assert followed.new_row is not None
    assert followed.new_row["unit"] == "each"
    assert cleared.old_row is not None
    assert cleared.new_row is not None
    assert (cleared.old_row["short_below"], cleared.new_row["short_below"]) == (
        0.5,
        None,
    )


def _restore(
    admin_client: TestClient, session: Session, radios: Category, **package: object
) -> tuple[Response, ItemPackage]:
    """The retired Reel package, as `package` says, brought back to a cable
    counted each."""
    cable, reel = _packaged(session, radios, retired_at=NOW, **package)
    cable.unit = "each"
    session.flush()
    sent = admin_client.post(f"{ITEMS}/{cable.id}/packages/{reel.id}/restore")
    session.refresh(reel)
    return sent, reel


def test_a_retired_package_too_short_to_use_below_a_fraction_comes_back_to_set(
    admin_client: TestClient, session: Session, radios: Category
) -> None:
    """Brought back, then its Too short to use box outlined and focused,
    the whole numbers it may be beside it (Ali, 2026-11-23); saving the
    box refuses the fraction until it is whole."""
    done, reel = _restore(admin_client, session, radios, short_below=Decimal("1.5"))
    here = f"{ITEMS}/{reel.item_id}"
    assert done.headers["location"] == (
        f"{here}?short={reel.id}&notice=package_restored&section=packages#packages"
    )
    assert (reel.retired_at, reel.short_below) == (None, Decimal("1.5"))
    page = read(admin_client.get(done.headers["location"]).text)
    box = page.one("input", name="short_below").attrs
    assert box["value"] == "1.5"
    assert (box["aria-invalid"], box["aria-describedby"]) == (
        "true",
        f"short-to-set unit-short_below-{reel.id}",
    )
    assert "autofocus" in box
    beside = page.one("span", id="short-to-set").text
    assert beside == "Set it to a whole number from 1 to 304."
    refused = admin_client.post(
        f"{here}/packages/{reel.id}/settings",
        data={
            "short_below": "1.5",
            "unit_shown": reel.unit,
            "package_version": shown(reel),
        },
    )
    assert refused.status_code == HTTPStatus.BAD_REQUEST
    assert problem(refused.text, "short_below") == str(WHOLE_UNITS)


@pytest.mark.parametrize(
    ("unit", "short_below"), [("each", Decimal(2)), ("m", Decimal("1.5"))]
)
def test_a_package_whole_for_its_item_is_not_outlined_once_back(
    admin_client: TestClient,
    session: Session,
    radios: Category,
    unit: str,
    short_below: Decimal,
) -> None:
    """Not on an item in another unit, nor once set whole: a reload of
    the page it came back to outlines nothing."""
    cable, reel = _packaged(session, radios, retired_at=NOW, short_below=short_below)
    cable.unit = unit
    session.flush()
    done = admin_client.post(f"{ITEMS}/{cable.id}/packages/{reel.id}/restore")
    assert "short=" not in done.headers["location"]
    again = admin_client.get(f"{ITEMS}/{cable.id}?short={reel.id}").text
    assert _outlined(again) == []
    assert read(again).all("span", id="short-to-set") == []


@pytest.mark.parametrize("which", ["retired", "none", "not a number"])
def test_only_a_current_package_of_the_item_is_outlined_to_set(
    admin_client: TestClient, session: Session, radios: Category, which: str
) -> None:
    """A link naming a package retired again, or none, outlines nothing."""
    cable, reel = _packaged(session, radios, retired_at=NOW, short_below=Decimal("1.5"))
    cable.unit = "each"
    session.flush()
    short = {"retired": reel.id, "none": reel.id + 1, "not a number": "x"}[which]
    page = admin_client.get(f"{ITEMS}/{cable.id}?short={short}").text
    assert read(page).all("span", id="short-to-set") == []


def test_a_retired_package_holding_a_fraction_is_added_again_instead(
    admin_client: TestClient, session: Session, radios: Category
) -> None:
    """It has no Contains box while retired: the alert links to the Add
    package form, whose Contains box is outlined and focused (Ali,
    2026-11-23). Its name is still its own, retired ones' too, so the
    form's Package box is left empty."""
    refused, reel = _restore(
        admin_client, session, radios, size=Decimal("30.5"), short_below=Decimal("1.5")
    )
    page = read(refused.text)
    alert = page.one("p", role="alert")
    assert refused.status_code == HTTPStatus.CONFLICT
    assert alert.text == (
        "The Reel package contains 30.5, which an item counted in each can't hold: "
        "add a new package with a whole number."
    )
    assert alert.attrs["id"] == "held-back"
    link = alert.one("a")
    assert (link.text, link.attrs["href"]) == (
        "add a new package with a whole number",
        "#add-package",
    )
    form = page.one("form", id="add-package")
    assert form.one("input", name="package_name").attrs["value"] == ""
    contains = form.one("input", name="size").attrs
    assert contains["aria-invalid"] == "true"
    assert contains["aria-describedby"] == "held-back unit-size"
    assert "autofocus" in contains
    assert (reel.retired_at, reel.size) == (NOW, Decimal("30.5"))


def test_a_retired_package_holding_1_comes_back_without_its_too_short_length(
    admin_client: TestClient, session: Session, radios: Category
) -> None:
    """As a switch to each clears it: nothing said, its history keeping
    it."""
    short_below = "0.5"
    done, reel = _restore(
        admin_client, session, radios, size=Decimal(1), short_below=Decimal(short_below)
    )
    assert done.status_code == HTTPStatus.SEE_OTHER
    assert (reel.retired_at, reel.short_below) == (None, None)
    brought_back = history(session, "item_package", reel.id)[-1]
    assert brought_back.old_row is not None
    assert brought_back.old_row["short_below"] == float(short_below)


def test_the_add_package_forms_holds_box_is_not_outlined_on_first_show(
    admin_client: TestClient, session: Session, radios: Category
) -> None:
    cable = new_item(session, radios, unit="each")
    form = read(admin_client.get(f"{ITEMS}/{cable.id}").text).one(
        "form", id="add-package"
    )
    attrs = form.one("input", name="size").attrs
    assert not {"aria-invalid", "autofocus"} & attrs.keys()
