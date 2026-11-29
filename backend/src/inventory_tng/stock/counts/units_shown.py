"""A count form against the units and package sizes it was shown in
(stock/units_shown.py): what it shows otherwise now, and the words it is shown
again with, beside each box of one changed since and above the form, so
what was typed in the old unit or size is not saved in the new one
unawares (Ali, 2026-11-23, inventory-tng-57u8). The routes are
place_routes.py's."""

import uuid
from collections.abc import Collection, Mapping

import structlog
from sqlalchemy.orm import Session

from inventory_tng.core.phrases import Separator, Words
from inventory_tng.core.sent_forms import digest_spent
from inventory_tng.stock.counts.forms import PlaceCount, changed_words, typed_named
from inventory_tng.stock.counts.store_counts import amounts_named
from inventory_tng.stock.forms import now_contains, now_counted_in, shown_in
from inventory_tng.stock.units_shown import Now, changed_since, refusing

log = structlog.get_logger(__name__)


def asked_again(
    session: Session,
    form: Mapping[str, str],
    root_id: int,
    place_ids: Collection[int],
    now: Now,
    *,
    separator: Separator,
    others: Mapping[str, Words] | None = None,
) -> tuple[dict[str, Words], str]:
    """A count form shown again as one of its items or packages changed
    since it was shown: the words beside each box of one
    (counts/forms.changed_words), and above the form what one is now, as a
    sealed row of a package held nowhere has no box to say it beside. Its
    boxes are in the decimal `separator`; `others`, what else read_count
    found wrong with them, by field."""
    if now.units:
        alert = now_counted_in(min(now.units.items())[1])
    else:
        alert = now_contains(*min(now.sizes.items())[1])
    return changed_words(
        session, form, root_id, place_ids, now, separator=separator, others=others
    ), alert


def changed_since_sent(
    session: Session,
    form: Mapping[str, str],
    key: uuid.UUID,
    counts: Collection[PlaceCount],
    root_id: int,
    place_ids: Collection[int],
) -> Now:
    """What a count form, of `counts` as read, shows in a unit or package
    size changed since (stock/units_shown.changed_since), as it is now, a box
    typed in but not read too (counts/forms.typed_named), as it is shown
    again with its new unit; nothing for a form saved before, which is
    answered as it was (store_counts.record_store_count)."""
    if digest_spent(session, key) is not None:
        return Now({}, {})
    items, packages = amounts_named(counts, {})
    typed_items, typed_packages = typed_named(session, form, root_id, place_ids)
    return changed_since(
        session, shown_in(form), items | typed_items, packages | typed_packages
    )


def kept_as_now(
    session: Session,
    form: Mapping[str, str],
    key: uuid.UUID,
    counts: Collection[PlaceCount],
    root_id: int,
    place_ids: Collection[int],
    *,
    separator: Separator,
    refused: bool = False,
    others: Mapping[str, Words] | None = None,
) -> tuple[dict[str, Words], Words | None]:
    """A count form shown again keeping what was typed: the words of
    asked_again for each item or package shown otherwise since, as it
    shows them as they are now, with `others`, read_count's problems.
    None for none. `refused` when the save is refused for them
    (stock/units_shown.refusing); otherwise it was not saved for another reason
    (Bring it back, a save refused by another rule)."""
    now = changed_since_sent(session, form, key, counts, root_id, place_ids)
    if not now:
        return {}, None
    if refused:
        refusing("count", now)
    else:
        log.info(
            "count shown again in units changed since",
            location_id=root_id,
            item_ids=sorted(now.units),
            item_package_ids=sorted(now.sizes),
        )
    return asked_again(
        session, form, root_id, place_ids, now, separator=separator, others=others
    )
