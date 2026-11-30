"""A deadline as a page says it, in the site's zone (web/deadlines.py)."""

from datetime import UTC, datetime
from typing import Final
from zoneinfo import ZoneInfo

import pytest

from inventory_tng.web.deadlines import Deadline, deadline

NEW_YORK: Final = ZoneInfo("America/New_York")
# 09:00 in New York, in winter: EST.
NOW: Final = datetime(2026, 11, 30, 14, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("moment", "words"),
    [
        (datetime(2026, 11, 30, 19, 37, tzinfo=UTC), "14:37 EST"),
        # Past midnight in New York, though still the same day in UTC.
        (datetime(2026, 12, 1, 4, 59, tzinfo=UTC), "23:59 EST"),
        (datetime(2026, 12, 1, 5, 0, tzinfo=UTC), "00:00 EST tomorrow"),
        (datetime(2026, 12, 2, 19, 30, tzinfo=UTC), "14:30 EST on 2 Dec"),
    ],
)
def test_a_deadline_says_its_day_only_when_not_today(
    moment: datetime, words: str
) -> None:
    assert deadline(moment, NOW, NEW_YORK).words == words


def test_a_deadline_gives_the_script_its_moment_in_utc() -> None:
    moment = datetime(2026, 11, 30, 19, 37, 12, tzinfo=UTC)
    assert deadline(moment.astimezone(NEW_YORK), NOW, NEW_YORK) == Deadline(
        "2026-11-30T19:37:12Z", "14:37 EST"
    )
