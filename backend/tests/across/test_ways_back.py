"""Every page with a danger button has a way back marked data-settle, so
the page's script ignores taps as it loads and an ignored one lands on that
way back, never on the danger button: the second tap of the double tap that
brought the page up changes nothing (docs/decisions/0019, Actions and
Double taps; frontend/src/admin/settle-on-load.ts).

The pages read are every page the sweeps visit, in each state
helpers.swept_states names. Among them are the confirmations to remove an
authenticator, recount an item in a new unit, close an open package, revoke
a label, merge a volunteer, revoke a device, devices or a registration code,
and reset an administrator."""

from helpers.swept_states import Read


def test_every_page_with_a_danger_button_has_a_way_back_marked_to_settle(
    swept: list[Read],
) -> None:
    dangerous = [(name, page) for name, page in swept if page.all("*", class_="danger")]
    assert dangerous, "no page with a danger button read: the sweep reads none"
    # The script settles on the first element marked, whatever its value.
    without_way_back = [
        name
        for name, page in dangerous
        if (first := page.select_one("[data-settle]")) is None
        or first.name != "a"
        or not first.get("href")
    ]
    assert without_way_back == []
