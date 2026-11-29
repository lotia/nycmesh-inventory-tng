"""Catalogues the tests speak in (core/phrases.speaking) to see how a
language writes numbers: none of their phrases is translated."""

from typing import Final

from babel.messages.catalog import Catalog

from inventory_tng.core.phrases import compiled

ENGLISH: Final = compiled(Catalog(locale="en"))
GERMAN: Final = compiled(Catalog(locale="de"))
