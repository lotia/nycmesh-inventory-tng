/**
 * A registration code prints cleanly (inventory-tng-8i4.61, 8i4.60.9): only
 * the code, one to a page, on US Letter or A4; up to four made together
 * share one page, two by two (8i4.73).
 */
import { expect, type Page } from "@playwright/test";
import { test } from "./csp-violations";
import { mostOf } from "./most-characters";
import { choose, expectFitsEachPaper, papersOf } from "./paper";
import { makeCode } from "./registration-codes";
import { samePlace } from "./same-place";

/** Each paper a code prints on, by its radio button's value, and its
 * page's size in points: written here, not read from styles.css, so a
 * wrong size there fails. */
const points = new Map([
  ["letter", "612x792"],
  ["a4", "595x842"],
]);

const sheet = (page: Page) =>
  page.locator(".print-sheet").filter({ visible: true });

/** The most characters a code's label takes, as the devices page says. */
async function labelMost(page: Page): Promise<number> {
  await page.goto("/admin/devices");
  return mostOf(page.getByLabel("What it's for"));
}

/** As long a label as the server takes, in words: it ends in a letter, as
 * the server strips a space. */
async function longLabel(page: Page): Promise<string> {
  const most = await labelMost(page);
  return `${"A label ".repeat(most).slice(0, most - 1)}s`;
}

async function qrWidth(page: Page): Promise<number | undefined> {
  return (await sheet(page).locator("svg").boundingBox())?.width;
}

test("printing shows only the sheet: the code, large", async ({ page }) => {
  await makeCode(page);
  await expect(sheet(page)).toHaveCount(0);
  await page.emulateMedia({ media: "print" });
  await expect(page.getByRole("banner")).toBeHidden();
  await expect(page.getByRole("button", { name: "Print" })).toBeHidden();
  await expect(sheet(page)).toHaveCount(1);
  await expect(sheet(page)).toContainText("Hub open day");
  // Five inches across: 96 pixels to the inch.
  expect(await qrWidth(page)).toBe(5 * 96);
});

/** The size of each page of a PDF, in points: one entry for each page. */
function pages(pdf: Buffer): string[] {
  return [...pdf.toString("latin1").matchAll(/\/MediaBox\s*\[([^\]]+)\]/g)].map(
    ([, box]) =>
      (box ?? "")
        .trim()
        .split(/\s+/)
        .slice(2)
        .map((n) => Math.round(Number(n)))
        .join("x"),
  );
}

// A code alone, and four made together, each fit one page of each paper:
// printed to PDF where the engine can, and measured in every engine (not
// where pages break, nor whether @page's paper and margins are used: the
// manual print test).
for (const [copies, codes, fit] of [
  [1, "the code", "fits"],
  [4, "four codes", "fit"],
] as const) {
  test(`${codes} ${fit} one page of each paper`, async ({
    page,
    browserName,
  }) => {
    test.skip(browserName !== "chromium", "needs PDF printing");
    await makeCode(page, await longLabel(page), undefined, copies);
    const papers = await papersOf(page);
    expect(papers.map(({ name }) => name)).toEqual([...points.keys()]);
    for (const paper of papers) {
      await choose(page, paper);
      // biome-ignore lint/style/useNamingConvention: Playwright's option, named by Playwright
      const pdf = await page.pdf({ preferCSSPageSize: true });
      expect(pages(pdf), paper.name).toEqual([points.get(paper.name)]);
    }
  });

  test(`${codes} ${fit} inside each paper's margins`, async ({ page }) => {
    await makeCode(page, await longLabel(page), undefined, copies);
    await expectFitsEachPaper(page, sheet(page));
  });
}

test("four codes made together share a page, two by two", async ({ page }) => {
  await makeCode(page, await longLabel(page), undefined, 4);
  await page.emulateMedia({ media: "print" });
  const cards = sheet(page).locator(".print-card");
  await expect(cards).toHaveCount(4);
  const lefts = await Promise.all(
    (await cards.all()).map(async (card) => (await card.boundingBox())?.x),
  );
  // Two columns: the first and third cards in one, the second and fourth
  // in the other.
  expect(lefts[0]).toEqual(samePlace(lefts[2]));
  expect(lefts[1]).toEqual(samePlace(lefts[3]));
  expect(lefts[0]).not.toEqual(samePlace(lefts[1]));
});

test("a long label with no spaces wraps on the page", async ({ page }) => {
  const longest = "x".repeat(await labelMost(page));
  await makeCode(page, longest);
  await page.emulateMedia({ media: "print" });
  const label = sheet(page).getByText(longest);
  const wide = await label.evaluate(
    (element) => element.scrollWidth > element.clientWidth,
  );
  expect(wide).toBe(false);
});

test("a page with nothing to print prints as it is", async ({ page }) => {
  await page.goto("/admin/items");
  await page.emulateMedia({ media: "print" });
  await expect(page.getByRole("banner")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Items" })).toBeVisible();
});
