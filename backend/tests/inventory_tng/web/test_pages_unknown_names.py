"""A name a template is not given is an error, not a blank
(web/pages.templates, inventory-tng-ld3x)."""

import pytest
from jinja2 import UndefinedError

from inventory_tng.web.pages import templates


@pytest.mark.parametrize(
    "source",
    [
        "{{ codes_max }}",
        "{% trans most=codes_max %}up to {{ most }}{% endtrans %}",
        "{% if codes_max %}shown{% endif %}",
        "{% for each in codes %}{{ each }}{% endfor %}",
        "{{ limits.no_such_limit }}",
    ],
)
def test_a_name_not_given_fails_the_render(source: str) -> None:
    """Printed, tested, looped over, or looked up in a value given: a
    renamed key fails the page's test instead of leaving it blank."""
    with pytest.raises(UndefinedError):
        templates.env.from_string(source).render()


def test_a_name_given_as_none_is_still_false() -> None:
    """What a page may leave out, its route passes as None."""
    said = templates.env.from_string("{% if alert %}{{ alert }}{% endif %}.")
    assert said.render(alert=None) == "."
