import { afterEach, expect, test } from "vitest";
import { showLocalTimes } from "./local-times";

afterEach(() => document.body.replaceChildren());

/** A deadline as templates/admins/_deadline.html writes it, the server's words in it. */
const deadline = (moment: Date) => {
  document.body.innerHTML = `<p>Press Continue by <time datetime="${moment.toISOString()}"
    data-local-time data-tomorrow="{time} tomorrow"
    data-on-day="{time} on {day}">14:30 EST</time>.</p>`;
  return document.querySelector("time") as HTMLTimeElement;
};

/** `hours`:`minutes` in the browser's zone, `days` after `from`'s day. */
const at = (from: Date, days: number, hours: number, minutes: number) =>
  new Date(
    from.getFullYear(),
    from.getMonth(),
    from.getDate() + days,
    hours,
    minutes,
  );

const now = new Date(2026, 10, 30, 9, 0);

test("a deadline today shows its time in the browser's zone alone", () => {
  const time = deadline(at(now, 0, 14, 37));
  showLocalTimes(document, now);
  expect(time.textContent).toBe("14:37");
});

test("a deadline tomorrow says so, in the page's words", () => {
  const time = deadline(at(now, 1, 8, 5));
  showLocalTimes(document, now);
  expect(time.textContent).toBe("08:05 tomorrow");
});

test("a later deadline says its day", () => {
  const time = deadline(at(now, 2, 23, 59));
  showLocalTimes(document, now);
  expect(time.textContent).toBe("23:59 on 2 Dec");
});

test("a time it can't read is left as the server wrote it", () => {
  document.body.innerHTML = `<time datetime="soon" data-local-time>14:30 EST</time>`;
  showLocalTimes(document, now);
  expect(document.querySelector("time")?.textContent).toBe("14:30 EST");
});

test("a page with no deadline is left as it is", () => {
  document.body.innerHTML = "<p>Signed in at <time>14:30</time>.</p>";
  showLocalTimes(document, now);
  expect(document.body.textContent).toBe("Signed in at 14:30.");
});
