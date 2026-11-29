"""A page showing one item alone, as `?item=` asks: each kind of
decision's page (waiting.py) and a place's count page."""

from collections.abc import Sequence
from typing import Annotated
from urllib.parse import urlencode

from fastapi import Depends
from sqlalchemy import ColumnElement

from inventory_tng.core.db.sessions import DbSession
from inventory_tng.models.catalogue import Item
from inventory_tng.models.stock import OpenPackage
from inventory_tng.web.forms import row_id


def only_item(session: DbSession, item: str = "") -> Item | None:
    """The item a page shows alone (`?item=`); None for all, as for one
    that is no id or no item."""
    ident = row_id(item)
    return session.get(Item, ident) if ident else None


OnlyItem = Annotated[Item | None, Depends(only_item)]


def of_only(
    where: Sequence[ColumnElement[bool]], only: Item | None
) -> list[ColumnElement[bool]]:
    """A kind's open packages, `where`, of only one item, if one."""
    return [*where, OpenPackage.item_id == only.id] if only else list(where)


def query(only: Item | None) -> dict[str, str]:
    """The query that shows a page as it was: one item, or all."""
    return {"item": str(only.id)} if only else {}


def query_string(only: Item | None) -> str:
    """query(), for a form's action."""
    return f"?{urlencode(query(only))}" if only else ""
