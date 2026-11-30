/**
 * On a phone, the sections fold into a menu (inventory-tng-8i4.60.2). The
 * page holds each link twice, for the menu and for a wide screen's bar:
 * only one shows.
 */
import { expect, type Page } from "@playwright/test";
import { test } from "./csp-violations";
import { mostOf } from "./most-characters";

/** In the band at the top of the page, or the menu it opens, as shown now. */
function shown(page: Page, role: "link" | "button", name: string) {
  return page
    .getByRole("banner")
    .getByRole(role, { name, exact: true })
    .filter({ visible: true });
}

test("the menu opens on a phone and leads to each section", async ({
  page,
}) => {
  await page.goto("/admin");
  await expect(shown(page, "link", "Site settings")).toHaveCount(0);
  await shown(page, "button", "Menu").click();
  // One's own account comes after the sections, in an area of its own.
  const account = page
    .getByRole("navigation", { name: "Your account" })
    .filter({ visible: true });
  await expect(account.getByRole("button", { name: "Sign out" })).toHaveCount(
    1,
  );
  await expect(
    account.getByRole("link", { name: "dev, your account" }),
  ).toBeVisible();
  const areas = await page
    .locator("#menu nav")
    .evaluateAll((navs) => navs.map((nav) => nav.getAttribute("aria-label")));
  expect(areas).toEqual(["Sections", "Your account"]);
  await shown(page, "link", "Site settings").click();
  await expect(
    page.getByRole("heading", { name: "Site settings" }),
  ).toBeVisible();
  await expect(shown(page, "button", "Sign out")).toHaveCount(0);
});

test("the open menu fits a phone, however long a name", async ({ page }) => {
  // The admins page, where the Username box carries the longest.
  await page.goto("/admin/admins");
  const longest = await mostOf(page.getByLabel(/^Username/));
  // As long a username as the server takes, with nowhere to break.
  await page.locator("#menu strong").evaluate((name, length) => {
    name.textContent = "a".repeat(length);
  }, longest);
  await shown(page, "button", "Menu").click();
  // The menu floats above the page, so it is measured, not the page.
  const overflow = await page
    .locator("#menu")
    .evaluate((menu) => menu.scrollWidth - menu.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  await page.keyboard.press("Escape");
  await expect(shown(page, "button", "Sign out")).toHaveCount(0);
});

test.describe("on a wide screen", () => {
  test.use({ viewport: { width: 1024, height: 768 } });

  test("the sections show, with no menu", async ({ page }) => {
    await page.goto("/admin");
    await expect(shown(page, "button", "Menu")).toHaveCount(0);
    await expect(shown(page, "link", "Site settings")).toHaveCount(1);
    await expect(shown(page, "button", "Sign out")).toHaveCount(1);
    await page
      .getByRole("navigation", { name: "Your account" })
      .filter({ visible: true })
      .getByRole("link", { name: "dev, your account" })
      .click();
    await expect(
      page.getByRole("heading", { name: "Your account" }),
    ).toBeVisible();
  });
});
