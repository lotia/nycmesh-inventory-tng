import { DAY_MS } from "../shared/durations";

/**
 * A deadline a page gives (`<time data-local-time>`,
 * templates/admins/_deadline.html), said again in the browser's own time zone
 * (Ali, 2026-11-29, New York time): "14:30" today, else in the page's own phrases for
 * tomorrow and a later day, `data-tomorrow` and `data-on-day`, whose
 * {time} and {day} this fills. Without this, the page says it in the
 * site's zone, with the zone's abbreviation.
 */
export function showLocalTimes(document: Document, now = new Date()): void {
  const times = document.querySelectorAll<HTMLTimeElement>(
    "time[data-local-time]",
  );
  if (times.length === 0) return;
  const language = document.documentElement.lang || undefined;
  const clock = new Intl.DateTimeFormat(language, {
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  });
  const month = new Intl.DateTimeFormat(language, { month: "short" });
  for (const time of times) {
    const moment = new Date(time.dateTime);
    if (Number.isNaN(moment.getTime())) continue;
    const at = clock.format(moment);
    const { tomorrow = "", onDay = "" } = time.dataset;
    const days = dayNumber(moment) - dayNumber(now);
    time.textContent =
      days === 0
        ? at
        : days === 1
          ? tomorrow.replace("{time}", at)
          : onDay
              .replace("{time}", at)
              .replace("{day}", `${moment.getDate()} ${month.format(moment)}`);
  }
}

/** The day `moment` falls on in the browser's zone, counted in days. */
const dayNumber = (moment: Date) =>
  Date.UTC(moment.getFullYear(), moment.getMonth(), moment.getDate()) / DAY_MS;
