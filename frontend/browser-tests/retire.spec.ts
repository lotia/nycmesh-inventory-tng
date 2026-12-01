/**
 * Retiring is one tap, undone from its notice; with changes not yet saved,
 * the page asks first (docs/decisions/0019). Each test retires a volunteer
 * of its own (own-rows.ts), and brings them back.
 */
import { expect, type Page } from "@playwright/test";
import { HTTP_STATUS } from "../src/shared/http-status";
import { test } from "./csp-violations";
import { ownVolunteer } from "./own-rows";
import { doubleTap, middleOf, settled, tapAt } from "./taps";

/** Taps the notice's Bring them back, and waits till the volunteer named
 * `was` is back: the heading names them before the tap too. */
async function tapBringThemBack(page: Page, was: string): Promise<void> {
  await page.getByRole("button", { name: "Bring them back" }).tap();
  await expect(page.getByRole("status")).toContainText("Brought back.");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(was);
}

test("a page with unsaved changes asks before retiring", async ({ page }) => {
  const was = await ownVolunteer(page);
  const name = page.getByLabel(/^Name/);
  await name.fill(`${was} (typed)`);
  const retire = page.getByRole("button", { name: "Retire", exact: true });
  await retire.tap();
  const asked = page.getByRole("dialog");
  await expect(asked).toContainText("changes you haven't saved");
  // Taps wait a moment as the question comes, and as it goes
  // (docs/decisions/0019, Double taps).
  await settled(page);
  await asked.getByRole("button", { name: "Go back" }).tap();
  await expect(asked).toHaveCount(0);
  await expect(name).toHaveValue(`${was} (typed)`);

  await settled(page);
  await retire.tap();
  await settled(page);
  await page.getByRole("button", { name: "Retire anyway" }).tap();
  await expect(page.getByRole("status")).toContainText("Retired.");
  // The notice's taps wait a moment as it comes.
  await settled(page);
  await tapBringThemBack(page, was);
});

test("a double tap on Go back closes the question and does nothing more (inventory-tng-r3jx)", async ({
  page,
}) => {
  const was = await ownVolunteer(page);
  const name = page.getByLabel(/^Name/);
  await name.fill(`${was} (typed)`);
  const retire = page.getByRole("button", { name: "Retire", exact: true });
  await retire.tap();
  await settled(page);
  const back = page
    .getByRole("dialog")
    .getByRole("button", { name: "Go back" });
  const url = page.url();
  await doubleTap(page, await middleOf(back));
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(retire).toBeFocused();
  // Nothing under Go back was tapped: no form sent, the change still there.
  expect(page.url()).toBe(url);
  await expect(name).toHaveValue(`${was} (typed)`);
});

test("a double tap on Retire brings up the question, and its second tap, on Retire anyway, is ignored (inventory-tng-0c2z)", async ({
  page,
}) => {
  const was = await ownVolunteer(page);
  const name = page.getByLabel(/^Name/);
  await name.fill(`${was} (typed)`);
  const retire = page.getByRole("button", { name: "Retire", exact: true });
  // Where the question puts Retire anyway: Retire is moved there, as a
  // Retire near the middle of the screen would be.
  await retire.tap();
  const asked = page.getByRole("dialog");
  const anyway = await middleOf(
    asked.getByRole("button", { name: "Retire anyway" }),
  );
  await settled(page);
  await asked.getByRole("button", { name: "Go back" }).tap();
  await settled(page);
  await retire.evaluate((button, { x, y }) => {
    const { width, height } = button.getBoundingClientRect();
    Object.assign(button.style, {
      position: "fixed",
      left: `${x - width / 2}px`,
      top: `${y - height / 2}px`,
    });
  }, anyway);
  const url = page.url();
  await doubleTap(page, anyway);
  // Still asked, the safe choice focused, nothing sent.
  await expect(asked).toBeVisible();
  await expect(asked.getByRole("button", { name: "Go back" })).toBeFocused();
  expect(page.url()).toBe(url);
  await expect(name).toHaveValue(`${was} (typed)`);
});

test("a double tap on Retire anyway leaves the retire, its second tap on the notice's Bring them back ignored (inventory-tng-0c2z)", async ({
  page,
}) => {
  const was = await ownVolunteer(page);
  await page.getByLabel(/^Name/).fill(`${was} (typed)`);
  await page.getByRole("button", { name: "Retire", exact: true }).tap();
  await settled(page);
  await page.getByRole("button", { name: "Retire anyway" }).tap();
  const notice = page.getByRole("status");
  await expect(notice).toContainText("Retired.");
  // The second tap, landing as the next page comes, on Bring them back.
  const back = page.getByRole("button", { name: "Bring them back" });
  await tapAt(page, await middleOf(back));
  await expect(notice.getByText("Retired.")).toBeFocused();
  await expect(back).toBeVisible();
  await settled(page);
  await tapBringThemBack(page, was);
});

test("Retire anyway lets one send through, and Retire asks again after it (inventory-tng-ivr2)", async ({
  page,
}) => {
  const was = await ownVolunteer(page);
  await page.getByLabel(/^Name/).fill(`${was} (typed)`);
  // The send is answered with nothing, so the page stays, as Back would
  // bring it back, and the volunteer is never retired.
  let sends = 0;
  await page.route("**/retire", (route) => {
    sends += 1;
    return route.fulfill({ status: HTTP_STATUS.noContent });
  });
  const retire = page.getByRole("button", { name: "Retire", exact: true });
  await retire.tap();
  const asked = page.getByRole("dialog");
  await expect(asked).toContainText("changes you haven't saved");
  await settled(page);
  await asked.getByRole("button", { name: "Retire anyway" }).tap();
  // No page comes: the one send, and the question gone, show the tap landed.
  await expect.poll(() => sends).toBe(1);
  await expect(asked).toHaveCount(0);
  await settled(page);
  await retire.tap();
  await expect(asked).toContainText("changes you haven't saved");
  expect(sends).toBe(1);
});

test("with nothing unsaved, retiring asks nothing", async ({ page }) => {
  const name = await ownVolunteer(page);
  await page.getByRole("button", { name: "Retire", exact: true }).tap();
  await expect(page.getByRole("status")).toContainText("Retired.");
  // The notice's taps wait a moment as it comes.
  await settled(page);
  await tapBringThemBack(page, name);
});
