/**
 * No page scrolls sideways on a phone (inventory-tng-8i4.60.5): every page
 * an administrator can reach by following links, and the volunteers' pages,
 * at 360 pixels wide, also with a long word in everything that shows text.
 *
 * The administrator's pages, found once for the run (crawl-pages.ts), are
 * shown in shares, a test each, so that each share fits in a test's time
 * on a busy machine (inventory-tng-x053).
 */
import { expect, type Page } from "@playwright/test";
import { crawlPages } from "./crawl-pages";
import { test } from "./csp-violations";
import { defineLeadsTo, type LeadsTo } from "./leads-to";

// The shares, and the other tests here, run at once.
test.describe.configure({ mode: "parallel" });

/** How many tests show the administrator's pages, each a share of them. */
const SHARES = 4;

test.beforeEach(async ({ context }) => {
  await context.addInitScript(defineLeadsTo);
});

/** What `look` finds on the page shown. */
type Look = {
  /** The site's pages it leads to, path and query. */
  leadsTo: string[];
  /** How far past the screen's edge it reaches, in pixels. */
  overflow: number;
};

/**
 * Where the page shown leads, then how far past the screen's edge it
 * reaches, with `longWords` a long word, such as a pasted link or a name
 * typed without spaces, in every element that shows text: whatever the
 * data. In one call into the page, as each costs a round trip to the
 * browser, which a busy machine slows.
 */
async function look(page: Page, longWords: boolean): Promise<Look> {
  return page.evaluate((longWords) => {
    const leadsTo = (window as unknown as LeadsTo).leadsTo(
      document,
      document.URL,
    );
    if (longWords) {
      const showing = new Set<Element>();
      const texts = document.createTreeWalker(
        document.body,
        NodeFilter.SHOW_TEXT,
      );
      for (let text = texts.nextNode(); text; text = texts.nextNode()) {
        const parent = text.parentElement;
        if (
          text.textContent?.trim() &&
          parent &&
          !parent.closest("script, style")
        ) {
          showing.add(parent);
        }
      }
      for (const element of showing) {
        element.append(` ${"x".repeat(80)}`);
      }
    }
    return {
      leadsTo,
      overflow:
        document.documentElement.scrollWidth -
        document.documentElement.clientWidth,
    };
  }, longWords);
}

/** Fails if a page is wider than the screen. */
function fits(widths: Map<string, number>): void {
  const wide = [...widths]
    .filter(([, width]) => width > 0)
    .map(([path, width]) => `${path}, by ${width} pixels`);
  expect(wide, "pages wider than the screen").toEqual([]);
}

for (let share = 1; share <= SHARES; share++) {
  test(`administrator pages fit a phone, share ${share} of ${SHARES}`, async ({
    page,
  }) => {
    const paths = crawlPages();
    const found = new Set(paths);
    const widths = new Map<string, number>();
    const unread = new Set<string>();
    for (const path of paths.filter((_, at) => at % SHARES === share - 1)) {
      const response = await page.goto(path);
      expect(response?.ok(), `${path} answers ${response?.status()}`).toBe(
        true,
      );
      const { leadsTo, overflow } = await look(page, true);
      widths.set(path, overflow);
      // A link the page's scripts made, which its HTML lacks, leads to a
      // page the crawl never shows.
      for (const led of leadsTo.filter((led) => !found.has(led))) {
        unread.add(`${led}, from ${path}`);
      }
    }
    expect([...unread], "pages shown, but not found by reading").toEqual([]);
    fits(widths);
  });
}

test.describe("signed out", () => {
  test.use({ storageState: { cookies: [], origins: [] } });

  test("signing in fits a phone", async ({ page }) => {
    await page.goto("/admin/sign-in");
    const { overflow } = await look(page, false);
    fits(new Map([["/admin/sign-in", overflow]]));
  });
});

test("registering and the scan page fit a phone", async ({ page }) => {
  const widths = new Map<string, number>();
  for (const path of ["/register", "/scan"]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    widths.set(path, (await look(page, true)).overflow);
  }
  fits(widths);
});
