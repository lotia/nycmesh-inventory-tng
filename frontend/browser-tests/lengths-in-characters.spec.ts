/**
 * The server counts a length in characters; a browser's minlength and
 * maxlength count UTF-16 units, an emoji as two (inventory-tng-6jpe). So a
 * box never refuses what the server takes: no box has a maxlength,
 * and the new-password box's minlength lets through what the server then
 * refuses, marked on the box (backend/tests/codebase/
 * test_box_lengths_as_server_counts.py).
 */
import { expect } from "@playwright/test";
import { assertNone, watch } from "./csp-violations";
import { invite, test, unique } from "./own-rows";
import { settled } from "./taps";

/** A character the browser counts twice. */
const EMOJI = "\u{1F600}";
/** As long a name as the server takes (models/names.py NAME_MAX). */
const NAME_MAX = 200;

test("a name of emoji as long as the server takes is typed and saved whole", async ({
  page,
}) => {
  const start = unique("Volunteer");
  const name = start + EMOJI.repeat(NAME_MAX - start.length);
  await page.goto("/admin/volunteers");
  const box = page.getByLabel(/^Name/);
  await box.fill(name);
  await expect(box).toHaveValue(name);
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(name);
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
