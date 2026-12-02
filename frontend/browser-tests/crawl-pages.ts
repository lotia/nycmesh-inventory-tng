/**
 * The crawl's pages (phone-width.spec.ts): every page an administrator can
 * reach from /admin by following links (leads-to.ts), found once for the
 * run by fetching each page and reading its HTML, not showing it
 * (crawl-pages.setup.ts), and kept in the crawl server's folder for the
 * tests that show them.
 */
import { readFileSync, writeFileSync } from "node:fs";
import type { Page } from "@playwright/test";
import type { LeadsTo } from "./leads-to";
import { inRun } from "./prepared";

/**
 * Where the crawl's pages are kept, path and query, sorted: removed with
 * the run's other files when its server stops (browser_database.py,
 * RUN_FILES).
 */
function kept(): string {
  return inRun("crawl-pages.json", "crawl");
}

/**
 * Every page an administrator can reach from /admin by following links,
 * path and query, sorted: each fetched and its HTML read, a step's pages
 * at once. Fails on a page that does not answer. `page` is signed in, in
 * a context given `defineLeadsTo`.
 */
export async function readPages(page: Page): Promise<string[]> {
  // Fetches from the site, with the administrator's session.
  await page.goto("/admin");
  return page.evaluate(async () => {
    const { leadsTo } = window as unknown as LeadsTo;
    const found = new Set(["/admin"]);
    for (let next = ["/admin"]; next.length > 0; ) {
      const led = await Promise.all(
        next.map(async (path) => {
          const response = await fetch(path);
          if (!response.ok) {
            throw new Error(`${path} answers ${response.status}`);
          }
          const html = await response.text();
          const doc = new DOMParser().parseFromString(html, "text/html");
          return leadsTo(doc, response.url);
        }),
      );
      next = [...new Set(led.flat())].filter((path) => !found.has(path));
      for (const path of next) {
        found.add(path);
      }
    }
    return [...found].sort();
  });
}

/** Keeps the crawl's pages for the tests that show them. */
export function keepPages(paths: string[]): void {
  writeFileSync(kept(), JSON.stringify(paths));
}

/** The crawl's pages, as crawl-pages.setup.ts kept them. */
export function crawlPages(): string[] {
  return JSON.parse(readFileSync(kept(), "utf8")) as string[];
}
