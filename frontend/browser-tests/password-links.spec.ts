/**
 * A password link's pages in a browser: the deadlines they say, in the
 * browser's own time zone (frontend/src/admin/local-times.ts), and the one
 * Show passwords button that shows both new-password boxes
 * (frontend/src/admin/buttons.ts; Ali, 2026-11-29, New York time). Without
 * scripts, in no-script.spec.ts.
 */
import { type Browser, expect, type Page } from "@playwright/test";
import { assertNone, watch } from "./csp-violations";
import { invite, test } from "./own-rows";
import { settled } from "./taps";

/** Far from the site's zone, so its clock never matches the browser's. */
const ZONE = "Asia/Kolkata";

/** `moment` to the minute, as the clock in ZONE shows it. */
const clockIn = (moment: string) =>
  new Intl.DateTimeFormat("en", {
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
    timeZone: ZONE,
  }).format(new Date(moment));

/** Fails unless the page's deadline is said in ZONE, with no zone named. */
async function expectLocalDeadline(page: Page): Promise<void> {
  const time = page.locator("time[data-local-time]");
  const moment = (await time.getAttribute("datetime")) ?? "";
  await expect(time).toHaveText(new RegExp(`^${clockIn(moment)}( |$)`));
  await expect(time).not.toHaveText(/[A-Z]{3}/);
}

/** A new browser in ZONE, with none of the shared session's cookies. */
async function browserIn(browser: Browser) {
  const context = await browser.newContext({
    timezoneId: ZONE,
    storageState: { cookies: [], origins: [] },
  });
  return { context, violations: await watch(context) };
}

test("a link's pages say their deadlines in the browser's own zone, and Show passwords shows both boxes", async ({
  page,
  browser,
}) => {
  const { link } = await invite(page);
  const { context, violations } = await browserIn(browser);
  try {
    const theirs = await context.newPage();
    await theirs.goto(link);
    await expect(theirs.getByText(/^Press Continue by /)).toBeVisible();
    await expectLocalDeadline(theirs);
    await theirs.getByRole("button", { name: "Continue" }).click();
    await expect(theirs).toHaveURL(/\/admin\/password$/);
    await settled(theirs);
    await expect(theirs.getByText(/^Save by /)).toBeVisible();
    await expectLocalDeadline(theirs);

    const boxes = theirs.locator('input[autocomplete="new-password"]');
    await expect(boxes).toHaveCount(2);
    await theirs.getByLabel(/^New password(?! again)/).fill("shown as typed");
    const show = theirs.getByRole("button", { name: "Show passwords" });
    await show.click();
    await expect(show).toHaveAttribute("aria-pressed", "true");
    for (const box of await boxes.all()) {
      await expect(box).toHaveAttribute("type", "text");
    }
    await expect(theirs.getByLabel(/^New password(?! again)/)).toHaveValue(
      "shown as typed",
    );
    await show.click();
    await expect(show).toHaveAttribute("aria-pressed", "false");
    for (const box of await boxes.all()) {
      await expect(box).toHaveAttribute("type", "password");
    }

    // Opened again in this browser: back to the form, not "already used".
    await theirs.goto(link);
    await expect(theirs).toHaveURL(/\/admin\/password$/);
    await expect(theirs.getByText(/^Save by /)).toBeVisible();
    await assertNone(context, violations);
  } finally {
    await context.close();
  }
});

test("a link opened in another browser says it has been used, and warns", async ({
  page,
  browser,
}) => {
  const { link } = await invite(page);
  const first = await browserIn(browser);
  const second = await browserIn(browser);
  try {
    const opening = await first.context.newPage();
    await opening.goto(link);
    await opening.getByRole("button", { name: "Continue" }).click();
    await expect(opening).toHaveURL(/\/admin\/password$/);
    const other = await second.context.newPage();
    await other.goto(link);
    await expect(
      other.getByRole("heading", { name: "This link has already been used" }),
    ).toBeVisible();
    await expect(other.getByRole("alert")).toContainText(
      "ask an administrator to reset your sign-in now",
    );
    await assertNone(first.context, first.violations);
    await assertNone(second.context, second.violations);
  } finally {
    await first.context.close();
    await second.context.close();
  }
});
