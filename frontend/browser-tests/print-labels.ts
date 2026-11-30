/** Label pages, made from an item's page as an administrator, and the QR
 * code a printed label shows. */
import { expect, type Page } from "@playwright/test";
import { prepared } from "./prepared";
import { settled } from "./taps";

/** A label's QR code, as its print page draws it: the path of its dark
 * modules, and how many modules across, its border with them. */
export type Label = { d: string; modules: number };

/** Prints `copies` labels of the item named `name` (the seed's labelled
 * item unless given), from its page. */
export async function printLabels(
  page: Page,
  copies: number,
  name = prepared().labelled,
): Promise<void> {
  // Found by name: other tests add items, which may push it off a page.
  await page.goto(`/admin/items?q=${encodeURIComponent(name)}`);
  await page.getByRole("link", { name, exact: true }).click();
  await printFromHere(page, copies);
}

/** Prints `copies` labels from the item's or place's page that is open. */
export async function printFromHere(page: Page, copies: number): Promise<void> {
  await page.getByLabel("Copies").fill(String(copies));
  await page.getByRole("button", { name: "Print labels" }).click();
  await expect(
    page.getByRole("heading", { name: "Print labels" }),
  ).toBeVisible();
  // A form's answer: its taps wait a moment.
  await settled(page);
}

/** The label of the item named `name`, printed once from its page. */
export async function labelOf(page: Page, name: string): Promise<Label> {
  await printLabels(page, 1, name);
  return page
    .locator(".print-label .qr svg")
    .first()
    .evaluate((svg) => {
      const path = svg.querySelector("path") as SVGPathElement;
      const scale = Number(
        /scale\(([\d.]+)\)/.exec(path.getAttribute("transform") ?? "")?.[1] ??
          1,
      );
      return {
        d: path.getAttribute("d") ?? "",
        modules: (svg as SVGSVGElement).viewBox.baseVal.width / scale,
      };
    });
}
