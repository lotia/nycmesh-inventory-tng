"""The notice that a change made open packages loose units, said after
the page's own on the items list and an item's page: the routes that may
make them loose put the count in the redirect's address (loose_query),
and the page reads it back (loose_said)."""

from typing import Final

from fastapi import Request

from inventory_tng.core.phrases import ngettext
from inventory_tng.models.base import INTEGER_MAX, whole
from inventory_tng.web.pages import notice_named


def made_loose(count: int) -> str:
    """After turning following off made what was left on `count` open
    packages loose units (open_packages.unfollowing): never called closing,
    which is for write-offs, and no amounts or places (Ali, 2026-11-24,
    inventory-tng-j89e)."""
    return ngettext(
        "What was left on %(num)s open package is now loose units, where it was.",
        "What was left on %(num)s open packages is now loose units, where each "
        "one was.",
        count,
    )


# The notices of the changes that may make open packages loose (loose_said).
MAY_MAKE_LOOSE: Final = ("saved", "item_renamed", "package_tracking", "tracking_off")


def loose_said(request: Request) -> dict[str, str]:
    """The page's notice and, after it, made_loose for the open packages
    its address says a change made loose; nothing to add if none, or if
    no such change says so."""
    key = request.query_params.get("notice", "")
    said = notice_named(key) if key in MAY_MAKE_LOOSE else None
    count = whole(request.query_params.get("loose", ""), 1, INTEGER_MAX)
    if said is None or count is None:
        return {}
    return {"notice": f"{said} {made_loose(count)}"}


def loose_query(count: int) -> dict[str, str]:
    """What a redirect's address says of the open packages a change made
    loose, for loose_said."""
    return {"loose": str(count)} if count else {}
