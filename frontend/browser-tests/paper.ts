/**
 * The papers a print page offers, sized as styles.css's @page rules size
 * them, read from the page's stylesheets, and laying a page out as a
 * sheet of that paper prints: in every engine, where only Chromium prints
 * to PDF.
 */
import { expect, type Locator, type Page } from "@playwright/test";
import { tapToCheck } from "./taps";

/** A paper, by its radio button's value, which names its @page rule, and
 * the room inside its margins, in CSS pixels. */
export type Paper = {
  name: string;
  room: { width: number; height: number };
};

/** Each paper the open page's radio buttons offer, as its @page rule
 * sizes it. */
export async function papersOf(page: Page): Promise<Paper[]> {
  return page.evaluate(() => {
    const rules = [...document.styleSheets].flatMap((sheet) =>
      [...sheet.cssRules].filter((rule) => rule instanceof CSSPageRule),
    );
    /** A length, as the page lays it out. */
    const pixels = (length: string): number => {
      const ruler = document.createElement("div");
      ruler.style.width = length;
      // A keyword (letter, A4) or nothing would measure the page instead.
      if (ruler.style.width === "") throw new Error(`not a length: ${length}`);
      document.body.append(ruler);
      const { width } = ruler.getBoundingClientRect();
      ruler.remove();
      return width;
    };
    const radios = document.querySelectorAll<HTMLInputElement>(
      'input[name="paper"]',
    );
    // None would pass each test that checks every paper, having checked none.
    if (radios.length === 0) throw new Error("no paper offered");
    return [...radios].map(({ value: name }) => {
      const rule = rules.find((each) => each.selectorText === name);
      if (rule === undefined) throw new Error(`no @page ${name}`);
      const side = (property: string) =>
        pixels(rule.style.getPropertyValue(property) || "0");
      // Width and height, as lengths, as a sheet's own size is given.
      const [width = "", height = width] = rule.style
        .getPropertyValue("size")
        .split(" ");
      return {
        name,
        room: {
          width: pixels(width) - side("margin-left") - side("margin-right"),
          height: pixels(height) - side("margin-top") - side("margin-bottom"),
        },
      };
    });
  });
}

/** Chooses `paper` with its radio button. */
export async function choose(page: Page, paper: Paper): Promise<void> {
  await tapToCheck(page.locator(`input[name="paper"][value="${paper.name}"]`));
}

/** Chooses `paper` and lays the page out as it prints on it: print styles,
 * as wide as the room inside its margins. Emulating print sets only the
 * media, not the page's size. The radio buttons show only on screen. */
export async function printOn(page: Page, paper: Paper): Promise<void> {
  await page.emulateMedia({ media: null });
  await choose(page, paper);
  await page.setViewportSize({
    width: Math.round(paper.room.width),
    height: Math.round(paper.room.height),
  });
  await page.emulateMedia({ media: "print" });
}

/** Each of `sheets` fits inside a page of each paper's margins, laid out
 * as it prints on that paper. */
export async function expectFitsEachPaper(
  page: Page,
  sheets: Locator,
): Promise<void> {
  for (const paper of await papersOf(page)) {
    await printOn(page, paper);
    const heights = await sheets.evaluateAll((all) =>
      all.map((sheet) => sheet.getBoundingClientRect().height),
    );
    expect(heights.length, paper.name).toBeGreaterThan(0);
    for (const height of heights) {
      expect(height, paper.name).toBeLessThanOrEqual(paper.room.height);
    }
  }
}
