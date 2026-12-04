"""The boxes on swept pages (helpers.swept_states), read as the server
renders them, for the tests of what each box carries (across/test_boxes)."""

from helpers.markup import Element
from helpers.swept_states import Read

# A box's page and state, the box, and the address of the form it is in,
# if it is in one.
type Box = tuple[str, Element, str]


def boxes(pages: list[Read]) -> list[Box]:
    """Each input and text area on `pages`."""
    return [
        (name, box, _form_of(box))
        for name, page in pages
        for box in [*page.all("input"), *page.all("textarea")]
    ]


def kind(box: Element) -> str:
    """A box's type, as the browser reads it: text unless it says another."""
    return (box.attrs.get("type") or "text").lower()


def _form_of(box: Element) -> str:
    """The address of the form `box` is in; none if in none."""
    form = box.find_parent("form")
    return form.attrs.get("action", "") if isinstance(form, Element) else ""
