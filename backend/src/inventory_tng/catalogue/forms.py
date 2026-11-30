"""How the item pages' forms are read and checked: an item's or a
package's name as it will be stored, the units in it to ask about, what
to set, and what is wrong, in words, beside the field it is about; and
the readings chosen on the unit readings pages, and a category's name
taken. The handlers in items_routes.py, package_routes.py,
units/reading_rules_routes.py and categories_routes.py read the request
and pass the form's fields."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Final

import structlog
from sqlalchemy.orm import Session

from inventory_tng.catalogue import items
from inventory_tng.catalogue.name_keys import nameless
from inventory_tng.catalogue.units import reading_rules, units
from inventory_tng.catalogue.units.amount_rules import (
    becomes_counted_whole,
    counted_whole,
    is_whole,
)
from inventory_tng.catalogue.units.reading_rules import chosen_rule, read_alike_words
from inventory_tng.core.db.errors import Broken
from inventory_tng.core.phrases import Separator, Words, gettext, lazy_gettext
from inventory_tng.models.base import INTEGER_MAX, whole
from inventory_tng.models.catalogue import (
    UNITS,
    Category,
    Item,
    ItemPackage,
    reading_rules_held,
)
from inventory_tng.models.names import canonical
from inventory_tng.web.form_problems import Problem
from inventory_tng.web.formatting import amount
from inventory_tng.web.forms import chosen, name_problem, quantity

log = structlog.get_logger(__name__)
TEXT_FIELDS: Final = (
    "manufacturer",
    "part_number",
    "old_code",
    "notes",
    "ordering_notes",
)
# The fields of the add form on the items list (templates/catalogue/
# items.html), besides what its name field adds as it asks (add_form):
# an add reads only these, so a new item's others are left as Fields.new
# leaves them, whatever is sent (Ali, 2026-11-24, inventory-tng-iibw).
# The item page's form has every field.
ADD_FIELDS: Final = frozenset(
    {"name", "category_id", "unit", "manufacturer", "part_number"}
)
# Said when another item had what was asked for, but no longer does.
TAKEN: Final = lazy_gettext(
    "Another item, perhaps a retired one, already has that name, that "
    "manufacturer and part number, or that old code."
)
NO_LETTERS: Final = lazy_gettext("A name needs at least one letter or number.")
# A field saying how a unit after a number in a name is read, asked where
# nothing settles it, or corrected ("Not right?"): this, then the unit as
# typed (units.rule_key); its value is str(Reading), or
# NOT_A_UNIT, or blank: as read. Kept as a reading rule
# (reading_rules.decide), so it is asked once.
READING: Final = "unit:"
ASK_UNIT: Final = lazy_gettext("Say below whether it is a unit.")
# The form's field holding the name an administrator was shown close names
# for, and sent again: a different item's, so not asked about again.
DIFFERENT: Final = "different"
# What of another item is taken (items.taken_by), naming it.
TAKEN_FIELDS: Final[dict[str, Callable[[str], str]]] = {
    "name": lambda other: gettext(
        "%(other)s already has that name, or one differing from it only in "
        "case, spaces, punctuation or how its units are spelt.",
        other=other,
    ),
    "part_number": lambda other: gettext(
        "%(other)s already has that manufacturer and part number.", other=other
    ),
    "old_code": lambda other: gettext(
        "%(other)s already has that old code.", other=other
    ),
    "alias": lambda other: gettext(
        "%(other)s has that name, or one differing from it only in case, "
        "spaces, punctuation or how its units are spelt, as an alias.",
        other=other,
    ),
}
# What of another item an alias would be (items.alias_taken_by), naming it.
ALIAS_TAKEN: Final[dict[str, Callable[[str], str]]] = {
    "name": TAKEN_FIELDS["name"],
    "alias": lambda other: gettext(
        "%(other)s already has that alias, or one differing from it only in "
        "case, spaces, punctuation or how its units are spelt.",
        other=other,
    ),
}
# An alias an item has already, as its name or as an alias.
ALIAS_ITS_OWN: Final = {
    "name": lazy_gettext("That is its name already."),
    "alias": lazy_gettext("That is its alias already."),
}
# After another item is named as having what was asked for.
IS_RETIRED: Final = lazy_gettext("It is retired.")


def _retired(other: Item, words: str) -> str:
    """`words` naming `other`, saying so if it is retired."""
    return f"{words} {IS_RETIRED}" if other.retired_at is not None else words


def taken(
    session: Session,
    fields: items.Fields,
    typed: Typed,
    item_id: int | None,
    broken: Broken,
) -> tuple[str, Words]:
    """The field another item already has, by the unique index or rule
    `broken` refused it by, its name's units read as the form's answers
    say too, and words naming that item."""
    refused_by = broken.index or broken.rule
    found = items.taken_by(session, fields, item_id, typed.rules, refused_by)
    field, other = found or ("name", None)
    # Beside the name, whose field "alias" is.
    shown = "name" if field == "alias" else field
    # Detail of the refusal db/errors.py logged and counted.
    log.debug(
        "item field taken",
        field=field,
        item_id=item_id,
        other_item_id=other and other.id,
    )
    if other is None:
        return shown, TAKEN
    return shown, _retired(other, TAKEN_FIELDS[field](other.name_shown))


READ_AS_ONE: Final = lazy_gettext(
    "Read so, names would read as one. Try again, or answer otherwise."
)


def read_as_one(names: str) -> str:
    """Names that answers would read alike, refused."""
    return gettext(
        "Read so, these names would read as one: %(names)s. Rename one of "
        "each, or answer otherwise.",
        names=names,
    )


def read_alike(session: Session, typed: Typed) -> Words:
    """Words for answers refused as they would read names alike, naming
    them by id, the savepoint undone (items.read_alike)."""
    words = read_alike_words(session, typed.answered, typed.rules)
    log.debug("names read alike", read_alike=len(words))
    if not words:  # Renamed meanwhile: none to name now.
        return READ_AS_ONE
    return read_as_one("; ".join(words))


@dataclass(frozen=True)
class Typed:
    """A name as it will be stored, and as typed, stripped and in canonical
    spelling, before any rule respells it (`as_typed`); the units in it still
    to ask about, the answers and corrections given, to keep as reading
    rules, the rules it is read by (those held, with the answers), and the
    rules the answers wrote, once written."""

    name: str
    as_typed: str
    asked: list[units.Found]
    answered: dict[str, units.Rule]
    rules: units.Rules
    decided: list[int] = field(default_factory=list)


def typed_name(session: Session, typed: str, form: Mapping[str, str]) -> Typed:
    """An item's or a package's name as it will be stored: as typed, in
    canonical spelling (models.names.CanonicalName), each unit respelt only
    where its reading rule says (units.spell; Ali, 2026-11-15,
    inventory-tng-c0c.3); the units still to ask about; and how `form` says a
    unit is read, where that is new: an answer, or a correction of what it was
    read as."""
    return read(typed, reading_rules_held(session), form)


def read(typed: str, rules: units.Rules, form: Mapping[str, str]) -> Typed:
    """typed_name, by the reading rules `rules`."""
    name = canonical(typed.strip())
    answered = {}
    for found in units.found_in(name, rules):
        rule = chosen_rule(form.get(READING + found.key, ""), found.offered)
        if rule is None:
            continue
        current = None if found.read is None else str(found.read)
        if found.asks or rule.reading != current:
            # Corrected, a rule respelling it goes on doing so.
            kept = found.rule is not None and found.rule.respell and rule.reading
            answered[found.key] = units.Rule(rule.reading, bool(kept))
    rules = {**rules, **answered}
    found = units.found_in(name, rules)
    asked = [each for each in found if each.asks]
    return Typed(units.spell(name, found), name, asked, answered, rules)


def item_name_problem(
    typed: Typed, item_id: int | None, stored: str | None = None
) -> Words | None:
    """What is wrong with an item's, an alias's or a package's name,
    compared as items' are (name_keys.name_key), or a unit in it to ask
    about. Its length is counted as typed, before any rule respells it, as
    the page counts it: a name that fits only once respelt is refused (Ali,
    2026-11-30, New York time, inventory-tng-k3ku). The name `stored` now,
    sent back as it is, is not counted: a rule may have respelt it
    longer than NAME_MAX, and it stays, as the page lets it."""
    if typed.as_typed != stored and (problem := name_problem(typed.as_typed)):
        return problem
    if nameless(typed.name):
        return Problem(NO_LETTERS, "not_valid")
    if typed.asked:
        log.debug("unit asked about", item_id=item_id, asked=len(typed.asked))
        return ASK_UNIT
    return None


PICK_A_CATEGORY: Final = lazy_gettext("Pick a category.")
PICK_A_UNIT: Final = lazy_gettext("Pick a unit.")


def confirmed(session: Session, form: Mapping[str, str], fields: items.Fields) -> bool:
    """Whether the name was sent before and asked about, then sent again
    unchanged: a different item's, whatever is close."""
    return typed_name(session, form.get(DIFFERENT, ""), form).name == fields.name


def same_name(
    session: Session,
    item: Item,
    form: Mapping[str, str],
    fields: items.Fields,
    typed: Typed,
) -> bool:
    """Whether `item`'s new name asks nothing about close names."""
    # Its own name, or a respelling of it, its units' too, asks
    # nothing: it is the same; nor one of its aliases
    # (items_routes.py's _change_or_note).
    return items.Keys.of(session, fields.name, typed.rules).same(item) or confirmed(
        session, form, fields
    )


def package_fraction(session: Session, item_id: int) -> str | None:
    """Beside the unit: an item changed to each while a current package of
    it holds, or is too short to use below, a fraction
    (items.fractional_package), naming it; None if none does."""
    package = items.fractional_package(session, item_id)
    if package is None:
        return None
    log.debug("package fraction held", item_id=item_id, item_package_id=package.id)
    return fraction_held(package)


def size_has_fraction(package: ItemPackage) -> bool:
    """Whether the package's Contains has a fraction: said before its
    too-short length, which then needs no outline."""
    return not is_whole(package.size)


def _whole_range(package: ItemPackage) -> dict[str, str]:
    """The whole numbers its too-short length may be, its size whole and
    more than 1 (items.fractional_package): more than 0 and less than its
    size."""
    return {"low": amount(Decimal(1)), "high": amount(package.size - 1)}


def fraction_held(package: ItemPackage) -> str:
    """What package_fraction says of the package: its size, if that has a
    fraction, else the whole numbers its too-short length may be, never
    naming Too short to use, a length that no longer applies once the item
    counts pieces (Ali, 2026-11-23, inventory-tng-fa5i)."""
    name = package.name_shown
    if size_has_fraction(package):
        # Translators: refused switching an item's unit to each: a
        # package's size, its "Contains" on the item page, has a fraction;
        # %(package)s is its name, %(amount)s its size.
        return gettext(
            "The %(package)s package contains %(amount)s: change that to a whole "
            "number, or retire the package, before switching the item count "
            "to each.",
            package=name,
            amount=amount(package.size),
        )
    # Translators: refused switching an item's unit to each: a package's
    # "Too short to use" length, outlined on the page, has a fraction;
    # %(package)s is its name, %(amount)s that length, %(low)s and
    # %(high)s the whole numbers it may be.
    return gettext(
        "The %(package)s package has a fraction (%(amount)s): set it to a "
        "whole number from %(low)s to %(high)s before switching the item "
        "count to each.",
        package=name,
        amount=amount(package.short_below),
        **_whole_range(package),
    )


def short_has_fraction(package: ItemPackage) -> bool:
    """Whether the package, holding more than 1, is too short to use below
    a fraction: one holding 1 is cleared instead (items._HOLDS_ONE)."""
    short = package.short_below
    return short is not None and package.size > 1 and not is_whole(short)


def short_to_set(package: ItemPackage) -> str:
    """Beside the Too short to use box of a package brought back to an item
    counted each with a fraction there: the whole numbers it may be (Ali,
    2026-11-23, inventory-tng-fa5i)."""
    # Translators: beside the "Too short to use" box of a package just
    # brought back to an item counted each, whose length has a fraction;
    # %(low)s and %(high)s are the whole numbers it may be.
    return gettext(
        "Set it to a whole number from %(low)s to %(high)s.", **_whole_range(package)
    )


def add_form(form: Mapping[str, str]) -> dict[str, str]:
    """Of `form`, only what the add form sends: ADD_FIELDS, and what its
    name field adds as it asks: the answers saying how the units in the
    name are read (READING), and the name confirmed (DIFFERENT)."""
    kept = {
        key: value
        for key, value in form.items()
        if key in ADD_FIELDS or key == DIFFERENT or key.startswith(READING)
    }
    # How many, not which: a hand-made form's names are free text.
    if ignored := len(form) - len(kept):
        log.debug("add form fields ignored", ignored=ignored)
    return kept


def item_fields(
    session: Session,
    form: Mapping[str, str],
    item: Item | None = None,
    *,
    separator: Separator,
) -> tuple[items.Fields | None, dict[str, Words], Typed]:
    """What to set, unless something is wrong, what is, and the name as
    typed; for `item`'s form, if given, else the add form's, as add_form
    keeps it. Its minimum is in the decimal `separator` of the page's
    boxes."""
    item_id = item.id if item is not None else None
    typed = typed_name(session, form.get("name", ""), form)
    name = typed.name
    problems: dict[str, Words] = {}
    stored = item.name if item is not None else None
    if problem := item_name_problem(typed, item_id, stored):
        problems["name"] = problem
    category = chosen(session, Category, form.get("category_id", ""))
    if category is None:
        problems["category_id"] = Problem(PICK_A_CATEGORY, "not_chosen")
    unit = form.get("unit", "")
    if unit not in UNITS:
        problems["unit"] = Problem(PICK_A_UNIT, "not_chosen")
    # Checked again under the lock (items.save).
    elif (
        item is not None
        and becomes_counted_whole(item.unit, unit)
        and (fraction := package_fraction(session, item.id))
    ):
        problems["unit"] = Problem(fraction, "not_whole")
    minimum = quantity(
        form.get("minimum", ""), positive=False, unit=unit, separator=separator
    )
    if isinstance(minimum, str):
        problems["minimum"] = minimum
    # Each None or str here is a problem already; checked again for the types.
    if problems or category is None or isinstance(minimum, str):
        return None, problems, typed
    texts = {field: form.get(field, "").strip() or None for field in TEXT_FIELDS}
    fields = items.Fields(
        name=name,
        category_id=category.id,
        unit=unit,
        minimum=minimum,
        # A box left unticked is not sent, nor is one the add form has
        # not: a new item does not follow its opened packages.
        track_opened=form.get("track_opened") == "on",
        **texts,
    )
    return fields, problems, typed


# The label of a package's size, on its form and a recount's (Ali,
# 2026-11-25).
# Translators: the label of a package's size box, the unit after the box,
# read as "Contains 305 m": what is in it when it arrives, not what it could
# take.
CONTAINS: Final = lazy_gettext("Contains")
# A package refused as another of its item's, retired ones too, has its name.
PACKAGE_TAKEN: Final = lazy_gettext("It already has a package by that name.")
SHORTER_THAN_WHOLE: Final = lazy_gettext("Shorter than a whole one, or blank.")
WHOLE_PACKAGES: Final = lazy_gettext("A whole number of packages, or blank.")


def size_required(unit: str) -> str:
    """Beside a package's size left blank, in `unit`, its item's: wherever
    a size is required (Ali, 2026-11-25, inventory-tng-9uvs). Counted
    each, it names no unit (Ali, 2026-11-29)."""
    if counted_whole(unit):
        # Translators: a package's size, its "Contains", left blank, for
        # an item counted each: how many of the item are in the package.
        return gettext("Enter how many it contains.")
    # Translators: a package's size, its "Contains", left blank; %(unit)s
    # is its item's unit, as "m".
    return gettext("Enter how much it contains, in %(unit)s.", unit=unit)


def package_fields(
    item: Item,
    typed: Typed,
    size: str,
    *,
    kept: Decimal | None = None,
    stored_name: str | None = None,
    separator: Separator,
) -> tuple[Decimal | None, dict[str, Words]]:
    """A package's size as typed, and what is wrong with its name or size:
    its name as item_name_problem checks it, so it needs a letter or a
    digit, with no unit in it to ask about; its size whole, for an item
    counted each. A blank size is `kept`, if given: a size fixed is not on
    the form, and stays as it is, whatever its item's unit has become
    since. Its name stored now, `stored_name`, sent back as it is, is not
    counted (item_name_problem)."""
    problems: dict[str, Words] = {}
    if problem := item_name_problem(typed, item.id, stored_name):
        problems["package_name"] = problem
    if kept is not None and not size.strip():
        return kept, problems
    parsed = quantity(
        size,
        positive=True,
        unit=item.unit,
        required=size_required(item.unit),
        separator=separator,
    )
    if isinstance(parsed, str):
        problems["size"] = parsed
    return (parsed if isinstance(parsed, Decimal) else None), problems


def package_settings_fields(
    package: ItemPackage,
    unit: str,
    short_below: str | None,
    minimum_sealed: str,
    *,
    separator: Separator,
) -> tuple[Decimal | None, int | None, dict[str, Words]]:
    """A package's too-short-to-use length and minimum sealed as typed,
    each blank for none, and what is wrong with them: the length shorter
    than a whole one, whole for an item counted each. A length not sent,
    as the page shows no box for it, is the package's own, kept."""
    if short_below is None:
        short: Decimal | str | None = package.short_below
    else:
        short = quantity(short_below, positive=True, unit=unit, separator=separator)
    minimum = whole(minimum_sealed, 0, INTEGER_MAX) if minimum_sealed.strip() else None
    problems = {}
    if (problem := short_problem(short, package.size)) is not None:
        problems["short_below"] = problem
    if minimum_sealed.strip() and minimum is None:
        problems["minimum_sealed"] = Problem(WHOLE_PACKAGES, "not_whole")
    return (None if isinstance(short, str) else short), minimum, problems


def short_problem(short: Decimal | str | None, size: Decimal | None) -> Words | None:
    """What is wrong with a too-short-to-use length as read (quantity), if
    anything: unreadable, or not shorter than a whole `size`, if known."""
    if isinstance(short, str):
        return short
    if short is not None and size is not None and short >= size:
        return Problem(SHORTER_THAN_WHOLE, "too_big")
    return None


def alias_problem(session: Session, item: Item, typed: Typed) -> Words:
    """Words for an alias refused as an item's name or another alias, its
    units read as the form's answers say too, naming that item, or what is
    wrong with the name itself."""
    found = items.alias_taken_by(session, typed.name, typed.rules)
    whose, other = found or ("name", None)
    log.debug("alias taken", item_id=item.id, other_item_id=other and other.id)
    # Its holder changed since, as the refusal let go of the lock: rare.
    if other is None:
        return TAKEN
    if other.id == item.id:
        return ALIAS_ITS_OWN[whose]
    return _retired(other, ALIAS_TAKEN[whose](other.name_shown))


# The seeding page's field for each token's reading: this, then the token.
PROPOSED: Final = "reading:"
CHOOSE: Final = lazy_gettext("Choose how to read each one marked “Choose…” first.")
CHOOSE_ONE: Final = lazy_gettext("Choose one of the readings offered.")


def seed_choices(
    form: Mapping[str, str], made: Sequence[reading_rules.Proposal]
) -> tuple[dict[str, units.Rule], bool]:
    """The readings the seeding page sent, of those it proposed (`made`),
    by token, and whether any was left not chosen."""
    proposals = {proposal.found.key: proposal for proposal in made}
    chosen: dict[str, units.Rule] = {}
    unchosen = False
    for key, value in form.items():
        proposal = proposals.get(key.removeprefix(PROPOSED))
        if not key.startswith(PROPOSED) or proposal is None:
            continue
        rule = chosen_rule(value, proposal.found.offered)
        if rule is None:
            unchosen = True
        else:
            chosen[proposal.found.key] = rule
    return chosen, unchosen


# A category's name another has.
CATEGORY_TAKEN: Final = lazy_gettext(
    "There is already a category by that name, perhaps a retired one: "
    "bring that back instead."
)
