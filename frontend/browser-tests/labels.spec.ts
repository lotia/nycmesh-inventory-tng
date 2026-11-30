/**
 * Labels print twelve to a page, cut apart or on sticker paper
 * (inventory-tng-8i4.16), on US Letter or A4.
 */
import { expect, type Locator } from "@playwright/test";
import { test } from "./csp-violations";
import { ownPlace } from "./own-rows";
import { choose, expectFitsEachPaper, papersOf, printOn } from "./paper";
import { prepared } from "./prepared";
import { printFromHere, printLabels } from "./print-labels";
import { samePlace } from "./same-place";

type Box = NonNullable<Awaited<ReturnType<Locator["boundingBox"]>>>;

/** Where it is laid out. */
async function boxOf(shown: Locator): Promise<Box> {
  const box = await shown.boundingBox();
  if (box === null) throw new Error("not laid out");
  return box;
}

/** How many pages a PDF has. */
function pageCount(pdf: Buffer): number {
  return [...pdf.toString("latin1").matchAll(/\/Type\s*\/Page\b/g)].length;
}

test("printing shows only the labels, with their codes", async ({ page }) => {
  await printLabels(page, 3);
  await page.emulateMedia({ media: "print" });
  await expect(page.getByRole("banner")).toBeHidden();
  const labels = page.locator(".print-label").filter({ visible: true });
  await expect(labels).toHaveCount(3);
  await expect(labels.first()).toContainText(prepared().labelled);
  // An inch and a half across: 96 pixels to the inch.
  expect((await labels.first().locator("svg").boundingBox())?.width).toBe(
    1.5 * 96,
  );
});

test("twelve fit a page of each paper", async ({ page, browserName }) => {
  test.skip(browserName !== "chromium", "needs PDF printing");
  await printLabels(page, 13);
  for (const paper of await papersOf(page)) {
    await choose(page, paper);
    // biome-ignore lint/style/useNamingConvention: Playwright's option, named by Playwright
    const pdf = await page.pdf({ preferCSSPageSize: true });
    expect(pageCount(pdf), paper.name).toBe(2);
  }
});

// The question above, in every engine, measured: not where pages break,
// nor whether @page's paper and margins are used (the manual print test).
test("a sheet of twelve fits inside each paper's margins", async ({ page }) => {
  await printLabels(page, 13);
  const sheets = page.locator(".label-sheet");
  await expect(sheets.first().locator(".print-label")).toHaveCount(12);
  await expectFitsEachPaper(page, sheets);
});

test("a long name of the place it is part of never hides a place's own", async ({
  page,
}) => {
  const store = await ownPlace(
    page,
    "Store with a name long enough to fill a label ".repeat(3),
    "Store",
  );
  const area = await ownPlace(page, "Shelf", "Area", store);
  await printFromHere(page, 1);
  const label = page.locator(".print-label");
  const within = label.locator(".print-within");
  const own = label.locator(".print-words > :last-child");
  // As wide as each paper prints, less its margins: at a phone's width a
  // label is a third as wide as on paper, too narrow for some unique names
  // of the place in one line, and then the other rightly has no line.
  for (const paper of await papersOf(page)) {
    await printOn(page, paper);
    await expect(own).toHaveText(area);
    const [card, parent, name] = await Promise.all([
      boxOf(label),
      boxOf(within),
      boxOf(own),
    ]);
    // The place's own name whole, on the label; the other in one line.
    expect(name.y, paper.name).toBeGreaterThanOrEqual(card.y);
    expect(name.y + name.height, paper.name).toBeLessThanOrEqual(
      card.y + card.height,
    );
    expect(parent.height, paper.name).toEqual(samePlace(name.height));
    expect(
      await own.evaluate((p) => p.scrollHeight <= p.clientHeight),
      paper.name,
    ).toBe(true);
  }
});
