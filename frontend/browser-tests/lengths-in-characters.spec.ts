/**
 * The server counts a length in characters; a browser's minlength and
 * maxlength count UTF-16 units, an emoji as two (inventory-tng-6jpe). So a
 * box never refuses what the server takes: no box has a maxlength,
 * and the new-password box's minlength lets through what the server then
 * refuses, marked on the box (backend/tests/codebase/
 * test_box_lengths_as_server_counts.py). A box over the server's limit,
 * counted as the server counts, says so and holds Save back until it fits
 * (frontend/src/admin/too-long.ts, inventory-tng-k3ku).
 */
import { expect, type Locator, type Page } from "@playwright/test";
import { assertNone, watch } from "./csp-violations";
import { invite, test, unique } from "./own-rows";
import { settled } from "./taps";

/** A character the browser counts twice. */
const EMOJI = "\u{1F600}";

/** The longest text `box` takes, as the page says it. */
async function mostOf(box: Locator): Promise<number> {
  const most = Number(await box.getAttribute("data-most-characters"));
  expect(most).toBeGreaterThan(1);
  return most;
}

/** The page's words for a box one character over `most`. */
function oneOver(page: Page, most: number): Locator {
  return page.getByText(`Too long: ${most + 1} of ${most} characters`);
}

/**
 * Fills `box` with `over`, one character more than it takes, and checks
 * the page says so, marks it and holds `save` back; then with `within`,
 * and checks all that is gone.
 */
async function heldBackUntilItFits(
  page: Page,
  box: Locator,
  save: Locator,
  { over, within, most }: { over: string; within: string; most: number },
): Promise<void> {
  await box.fill(over);
  const said = oneOver(page, most);
  await expect(said).toBeVisible();
  await expect(box).toHaveAttribute("aria-invalid", "true");
  const sent = page.url();
  await save.click();
  // The browser refuses to send the form, and takes one to the box.
  await expect(box).toBeFocused();
  expect(page.url()).toBe(sent);
  await expect(said).toBeVisible();

  await box.fill(within);
  await expect(said).toBeHidden();
  await expect(box).not.toHaveAttribute("aria-invalid");
  expect(
    await box.evaluate((input: HTMLInputElement) => input.validity.valid),
  ).toBe(true);
}

test("a name one emoji over says so and holds Add back; one within is saved", async ({
  page,
}) => {
  await page.goto("/admin/volunteers");
  const box = page.getByLabel(/^Name/);
  const most = await mostOf(box);
  const start = unique("Volunteer");
  // At the boundary, each emoji is one character, as the server counts.
  const name = start + EMOJI.repeat(most - start.length);
  const add = page.getByRole("button", { name: "Add", exact: true });
  await heldBackUntilItFits(page, box, add, {
    over: name + EMOJI,
    within: name,
    most,
  });
  await add.click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(name);
});

test("a code's label is counted as typed, not as a name is spelt", async ({
  page,
}) => {
  await page.goto("/admin/devices");
  const box = page.getByLabel(/^What it's for/);
  const most = await mostOf(box);
  // An e and its accent typed apart: two characters as typed, which a
  // name would count as one.
  const within = "e\u0301".repeat(most / 2);
  await heldBackUntilItFits(
    page,
    box,
    page.getByRole("button", { name: "Make a code" }),
    { over: `${within}e`, within, most },
  );
});

test("a username one letter over says so and holds Invite back", async ({
  page,
}) => {
  await page.goto("/admin/admins");
  const box = page.getByLabel(/^Username/);
  const most = await mostOf(box);
  await heldBackUntilItFits(
    page,
    box,
    page.getByRole("button", { name: "Invite" }),
    { over: "a".repeat(most + 1), within: "a".repeat(most), most },
  );
});

test("an email one character over says so and holds Invite back", async ({
  page,
}) => {
  await page.goto("/admin/admins");
  // Filled, so the browser takes one to the email box, not this one.
  await page.getByLabel(/^Username/).fill("someone");
  const box = page.getByLabel(/^Email/);
  const most = await mostOf(box);
  const domain = "@example.org";
  const within = "a".repeat(most - domain.length) + domain;
  await heldBackUntilItFits(
    page,
    box,
    page.getByRole("button", { name: "Invite" }),
    { over: `b${within}`, within, most },
  );
});

test("a new password's spaces are counted, as the server keeps them", async ({
  page,
}) => {
  await page.goto("/admin/account");
  const box = page.getByLabel(/^New password(?! again)/);
  const most = await mostOf(box);
  const within = `${"a".repeat(most - 1)} `;
  await heldBackUntilItFits(
    page,
    box,
    page.getByRole("button", { name: "Change password" }),
    { over: ` ${within}`, within, most },
  );
});

test("a reason's Retire is sent though its box holds too much", async ({
  page,
}) => {
  const reason = unique("Found");
  await page.goto("/admin/settings");
  await page.getByLabel("New reason").fill(reason);
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page).toHaveURL(/notice=added/);
  await settled(page);
  const retire = page.getByRole("button", { name: `Retire ${reason}` });
  const box = page.locator("form").filter({ has: retire }).getByRole("textbox");
  const most = await mostOf(box);
  await box.fill("a".repeat(most + 1));
  await expect(oneOver(page, most)).toBeVisible();
  await retire.click();
  await expect(page).toHaveURL(/notice=reason_retired/);
});

test("a password of emoji is counted in characters: one short is refused by the server, one long enough is saved", async ({
  page,
  browser,
}) => {
  const { link } = await invite(page);
  const context = await browser.newContext({
    storageState: { cookies: [], origins: [] },
  });
  const violations = await watch(context);
  try {
    const theirs = await context.newPage();
    await theirs.goto(link);
    await theirs.getByRole("button", { name: "Continue" }).click();
    await expect(theirs).toHaveURL(/\/admin\/password$/);
    await settled(theirs);
    const password = theirs.getByLabel(/^New password(?! again)/);
    const shortest = Number(await password.getAttribute("minlength"));
    expect(shortest).toBeGreaterThan(1);

    const short = EMOJI.repeat(shortest - 1);
    await password.fill(short);
    await theirs.getByLabel("New password again").fill(short);
    // Long enough by the browser's count, so it is sent.
    expect(
      await password.evaluate((box: HTMLInputElement) => box.validity.valid),
    ).toBe(true);
    await theirs.getByRole("button", { name: "Save password" }).click();
    await expect(
      theirs.getByText(`Use at least ${shortest} characters.`),
    ).toBeVisible();
    await expect(password).toHaveAttribute("aria-invalid", "true");
    await settled(theirs);

    const enough = EMOJI.repeat(shortest);
    await password.fill(enough);
    await theirs.getByLabel("New password again").fill(enough);
    await theirs.getByRole("button", { name: "Save password" }).click();
    await expect(
      theirs.getByText("Your password is set: sign in."),
    ).toBeVisible();
    await assertNone(context, violations);
  } finally {
    await context.close();
  }
});
