"""A time something must be done by, as a page says it ("Press Continue by
14:30 tomorrow."): to the minute, and the day only when it is not today.
The page says it in the site's zone (docs/decisions/0013), with the zone's
abbreviation; the administrator pages' script says it again in the
browser's own zone (frontend/src/admin/local-times.ts), from the same
phrases, which `admins/_deadline.html` gives it (Ali, 2026-11-29, New York time)."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from inventory_tng.core.local_time import local, show_day, show_time
from inventory_tng.core.phrases import gettext


@dataclass(frozen=True)
class Deadline:
    """`moment` in UTC, as ISO 8601 for the script, and `words`, as the site's
    zone says it, for a page shown without the script."""

    moment: str
    words: str


def deadline(moment: datetime, now: datetime, zone: ZoneInfo) -> Deadline:
    """`moment` as a deadline seen at `now`: "14:30 EST", today; "14:30 EST
    tomorrow"; or "14:30 EST on 2 Dec"."""
    at, today = local(moment, zone), local(now, zone).date()
    time = show_time(moment, zone)
    if at.date() == today:
        words = time
    elif at.date() == today + timedelta(days=1):
        # Translators: %(time)s is a time of day, as "14:30".
        words = gettext("%(time)s tomorrow", time=time)
    else:
        # Translators: %(time)s is a time of day, as "14:30"; %(day)s a
        # day, as "2 Dec".
        words = gettext("%(time)s on %(day)s", time=time, day=show_day(moment, zone))
    iso = moment.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    return Deadline(iso, words)
