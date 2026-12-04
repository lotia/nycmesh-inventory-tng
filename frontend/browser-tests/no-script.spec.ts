/**
 * Without scripts, the buttons that need them stay hidden, as the page's
 * script shows them (frontend/src/admin/buttons.ts), and what they act on is
 * still shown: a code or labels to print by hand, a link to copy by hand
 * (inventory-tng-vxxc, inventory-tng-f8kw). Hidden by the `hidden`
 * attribute the script would remove, not by a style. A password link's
 * pages say their deadlines in the site's zone, which the script says in
 * the browser's own. A name too long is sent, and the server refuses it,
 * as the script would have held it back (inventory-tng-k3ku); so is an
 * accented email address, which the browser's own check, with no type
 * email, does not stop (inventory-tng-0nz2).
 */
import { expect, type Page } from "@playwright/test";
import shared from "../src/admin/email-cases.json" with { type: "json" };
import { assertNone, test, watch } from "./csp-violations";
import { mostOf } from "./most-characters";
import { invite, named } from "./own-rows";
import { prepared } from "./prepared";
import { printLabels } from "./print-labels";
import { makeCode } from "./registration-codes";

test.use({ javaScriptEnabled: false });

/** Fails unless `page` has the button `name`, hidden by its attribute. */
async function expectHiddenButton(page: Page, name: string): Promise<void> {
  const button = page.getByRole("button", {
    name,
    exact: true,
    includeHidden: true,
  });
  await expect(button).toHaveAttribute("hidden");
  await expect(button).toBeHidden();
}

test("a code's page offers no Print, and shows the code", async ({ page }) => {
  // Made without scripts too: a code is shown only once.
  await makeCode(page);
  await expectHiddenButton(page, "Print");
  // The first of each is the screen's; the print sheet has its own.
  await expect(page.locator(".qr svg").first()).toBeVisible();
  const phrase = page.locator(".key").first();
  await expect(phrase).toBeVisible();
  await expect(phrase).not.toBeEmpty();
  await expect(page.getByLabel("US Letter")).toBeVisible();
});

test("a label page offers no Print, and shows the labels", async ({ page }) => {
  await printLabels(page, 1);
  await expectHiddenButton(page, "Print");
  // On screen, the labels are a table of codes and names.
  const label = page.getByRole("row").filter({ hasText: prepared().labelled });
  await expect(label).toBeVisible();
  const code = label.locator(".key");
  await expect(code).not.toBeEmpty();
  // The print sheet, hidden on screen, carries the same code and its QR.
  const sheet = page.locator(".print-label");
  await expect(sheet.locator(".qr svg")).toHaveCount(1);
  await expect(sheet.locator(".key")).toHaveText(
    (await code.textContent()) ?? "",
  );
  await expect(page.getByLabel("US Letter")).toBeVisible();
});

test("a made link's page offers no Copy the link, and shows the link", async ({
  page,
}) => {
  const { link } = await invite(page);
  await expectHiddenButton(page, "Copy the link");
  const shown = page.locator("#link");
  await expect(shown).toBeVisible();
  await expect(shown).toHaveText(link);
});

test("a link's pages say their deadlines in the site's zone, and its form offers no Show passwords", async ({
  page,
  browser,
}) => {
  const { link } = await invite(page);
  const context = await browser.newContext({
    javaScriptEnabled: false,
    storageState: { cookies: [], origins: [] },
  });
  const violations = await watch(context, false);
  try {
    const theirs = await context.newPage();
    await theirs.goto(link);
    // The site's zone, named, as no script says it in the browser's.
    const zoned = /^\d\d:\d\d [A-Z]{3,4}( |$)/;
    await expect(theirs.locator("time")).toHaveText(zoned);
    await theirs.getByRole("button", { name: "Continue" }).tap();
    await expect(theirs).toHaveURL(/\/admin\/password$/);
    await expect(theirs.locator("time")).toHaveText(zoned);
    await expectHiddenButton(theirs, "Show passwords");
    for (const box of await theirs
      .locator('input[autocomplete="new-password"]')
      .all()) {
      await expect(box).toHaveAttribute("type", "password");
    }
    await assertNone(context, violations);
  } finally {
    await context.close();
  }
});

test("a name too long is sent, refused by the server and marked", async ({
  page,
}) => {
  await page.goto("/admin/volunteers");
  const box = page.getByLabel(/^Name/);
  const most = await mostOf(box);
  // An emoji is one character, as the server counts.
  await box.fill("\u{1F600}".repeat(most + 1));
  await page.getByRole("button", { name: "Add", exact: true }).tap();
  await expect(
    page.getByText(`Give it a name of up to ${most} characters.`),
  ).toBeVisible();
  await expect(page.getByLabel(/^Name/)).toHaveAttribute(
    "aria-invalid",
    "true",
  );
  await expect(page.getByText(/^Too long:/)).toHaveCount(0);
});

test("an accented email address is sent, refused by the server and marked", async ({
  page,
}) => {
  await named(page, "/admin/volunteers", "Volunteer");
  await page.getByLabel(/^Email/).fill("jürgen@example.com");
  await page.getByRole("button", { name: "Add", exact: true }).tap();
  await expect(page.getByText(shared.words.plain)).toBeVisible();
  await expect(page.getByLabel(/^Email/)).toHaveAttribute(
    "aria-invalid",
    "true",
  );
  await expect(page.getByLabel(/^Email/)).toHaveValue("jürgen@example.com");
});
