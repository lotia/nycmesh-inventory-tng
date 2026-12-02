/**
 * Once for the run, before the crawl (phone-width.spec.ts): finds every
 * page an administrator can reach at the crawl's server, by reading each
 * page's HTML, and keeps them for the tests that show them
 * (crawl-pages.ts).
 */
import { expect } from "@playwright/test";
import { keepPages, readPages } from "./crawl-pages";
import { test } from "./csp-violations";
import { defineLeadsTo } from "./leads-to";

test("find the administrator's pages", async ({ context, page }) => {
  await context.addInitScript(defineLeadsTo);
  const paths = await readPages(page);
  // The pages behind the lists, not only the lists.
  expect(paths.filter((path) => /\/\d+$/.test(path))).not.toEqual([]);
  // And the pages asking to confirm what can't be undone.
  for (const asks of ["/revoke", "/reset", "/merge?"]) {
    expect(
      paths.some((path) => path.includes(asks)),
      asks,
    ).toBe(true);
  }
  // And an item's open packages, each closed from its page
  // (browser_database.py opens a box of cable).
  expect(
    paths.some((path) => /\/items\/\d+\/open-packages\//.test(path)),
    "an item's open packages",
  ).toBe(true);
  keepPages(paths);
});
