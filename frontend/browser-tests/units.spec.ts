/**
 * A number and unit nothing settles is asked about once, inline, on the
 * item form, and the answer sent from the browser saves the item, read as
 * answered (docs/decisions/0021, Ali, 2026-11-15, inventory-tng-c0c.3).
 * Here for the page that asks, which no link leads to, so the crawl never
 * checks it against the policy (csp-violations.ts). What is asked and offered,
 * "Not right?", the reading rules' list and the seeding page the backend
 * tests check (test_items_routes_units.py, units/test_reading_rules.py).
 *
 * Rules are kept by the unit as typed after a number, for every test at
 * once, so the test reads a unit (UNIT) no other test's name has, and
 * starts by deleting its rule, if a run before left one (forget). Every
 * browser's copy of the test reads that unit, so the steps from forgetting
 * the rule to reading by it run in turn (in-turn.ts), and the test may
 * wait out another browser's.
 */
import { expect, type Page } from "@playwright/test";
import { test } from "./csp-violations";
import { inTurn } from "./in-turn";
import { addItem, unique } from "./own-rows";
import { settled, tapToCheck } from "./taps";

/** A unit the form asks about with no word near it (a data rate, or
 * not), and the data rate it is read as. */
const [UNIT, RATE] = ["g", "Gbps"];

/** Its unit's reading rule deleted, if there is one. */
async function forget(page: Page, unit: string): Promise<void> {
  await page.goto("/admin/unit-readings");
  const rule = page.getByRole("link", { name: unit, exact: true });
  if ((await rule.count()) > 0) {
    await rule.tap();
    await page.getByRole("button", { name: "Delete", exact: true }).tap();
    await expect(page.getByRole("status")).toContainText("Deleted.");
  }
}

test("a unit nothing settles is asked once, and the answer saves the item, read so", async ({
  page,
}) => {
  // Its own steps, and any it waits out.
  test.slow();
  await inTurn(async () => {
    await forget(page, UNIT);
    const n = 100 + Math.floor(Math.random() * 900);
    const name = unique(`Box ${n}${UNIT}`);
    await page.goto("/admin/items");
    await page.getByLabel(/^Name/).fill(name);
    await page.getByLabel(/^Category/).selectOption({ label: "Cables" });
    await page.getByRole("button", { name: "Add", exact: true }).tap();
    const asked = page.getByRole("group", {
      name: `“${n}${UNIT}” is new. Is it a unit?`,
    });
    // A form's answer, whose taps wait a moment (docs/decisions/0019).
    await expect(asked).toBeVisible();
    await settled(page);
    await tapToCheck(asked.getByLabel(`${n}${RATE} · data rate`));
    // Shown with the unit spaced from its number (docs/decisions/0021).
    await addItem(page, name.replace(`${n}${UNIT}`, `${n} ${UNIT}`));
    await expect(
      page.getByText(`Read as ${n}${RATE} · data rate. Saved as typed.`),
    ).toBeVisible();
  });
});
