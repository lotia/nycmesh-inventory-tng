/**
 * The scan page's status lines, under the camera and under the item
 * search, at a phone's width: each keeps room for two lines of words, so
 * a refusal appearing or clearing once its line is fixed moves nothing
 * below it, as do the words that reading waits while typing and those
 * saying to upgrade; empty, it shows no bar (Ali, 2026-11-24,
 * inventory-tng-2l6n, inventory-tng-0w3n, inventory-tng-j3wt).
 */

import { expect, type Locator, type Page } from "@playwright/test";
import { HTTP_STATUS } from "../src/shared/http-status";
import { test } from "./csp-violations";
import { prepared } from "./prepared";
import { samePlace } from "./same-place";
import { CAMERA_READ_MS, looseBox, pick, startMove } from "./scan-page";
import { labelledCamera } from "./stubbed-camera";
import { settled } from "./taps";

const NOT_ADDED = "Not added. Fix the incorrect amount below, then scan again.";
const TYPING = "Not reading while you type. Tap the picture to scan.";
const POINT = "Point the camera at a label.";

/** Each of `below`'s box, measured from the top of `line`, all in one
 * read in the page: opening the camera scrolls it smoothly to the top,
 * so boxes read one by one may each catch a different point of the
 * scroll. */
async function placed(line: Locator, below: Locator[]) {
  const others = await Promise.all(below.map((each) => each.elementHandle()));
  return line.evaluate((at, elements) => {
    const top = at.getBoundingClientRect().top;
    return elements.map((element) => {
      const { x, y, width, height } = element.getBoundingClientRect();
      return { x, y: y - top, width, height };
    });
  }, others);
}

test("too old, the camera's line says to upgrade in its room, and its link goes to Upgrade", async ({
  page,
  browserName,
}) => {
  await labelledCamera(page, browserName);
  // The server holds back the cart's save as from a build too old.
  await page.route("**/api/transactions", (route) =>
    route.fulfill({
      status: HTTP_STATUS.conflict,
      json: { reason: "build_too_old" },
    }),
  );
  await page.goto("/scan");
  await startMove(page);
  const camera = page.getByRole("region", { name: "Camera" });
  const line = camera.getByRole("status");
  // Not the cart, which Record empties.
  const below = [
    camera.getByRole("button", { name: "Done" }),
    page.getByLabel(/Find an item/),
  ];
  await page.getByRole("button", { name: "Scan with the camera" }).click();
  await expect(line).toHaveText(`Added one: ${prepared().labelled}.`, {
    timeout: CAMERA_READ_MS,
  });
  const added = await placed(line, below);
  await page.getByRole("button", { name: "Record" }).click();
  await expect(line).toHaveText("Scanner updated. Upgrade to keep saving.");
  expect(await placed(line, below)).toEqual(samePlace(added));
  // A moment later, as the page ignores taps once one moved what was
  // below (docs/decisions/0019, Double taps).
  await settled(page);
  await line.getByRole("link", { name: "Upgrade" }).click();
  const upgrade = page
    .getByRole("alert")
    .getByRole("button", { name: "Upgrade" });
  await expect(upgrade).toBeFocused();
  await expect(upgrade).toBeInViewport();
});

/** The item search's status line, just after its field. */
function searchLine(page: Page): Locator {
  return page
    .getByLabel(/Find an item/)
    .locator("xpath=../following-sibling::p[@role='status']");
}

test("the camera's status line keeps its room as a refusal appears and clears", async ({
  page,
  browserName,
}) => {
  await labelledCamera(page, browserName);
  await page.goto("/scan");
  const scan = page.getByRole("button", { name: "Scan with the camera" });
  const camera = page.getByRole("region", { name: "Camera" });
  const line = camera.getByRole("status");
  const below = [
    camera.getByRole("button", { name: "Done" }),
    page.getByLabel(/Find an item/),
    page.getByRole("heading", { name: "Cart" }),
  ];
  await scan.click();
  await expect(line).toHaveText(`Added one: ${prepared().labelled}.`, {
    timeout: CAMERA_READ_MS,
  });
  const added = await placed(line, below);
  // Read again by a camera opened again, it is refused.
  await camera.getByRole("button", { name: "Done" }).click();
  // A moment later, as the page ignores taps once one moved what was
  // below (docs/decisions/0019, Double taps).
  await settled(page);
  await looseBox(page, prepared().labelled).fill("abc");
  await scan.click();
  await expect(line).toHaveText(NOT_ADDED, { timeout: CAMERA_READ_MS });
  expect(await placed(line, below)).toEqual(samePlace(added));
  // Fixed while typing in its box, it clears, and once a tap on the
  // picture ends typing, the line says to point the camera
  // (inventory-tng-0w3n, inventory-tng-3pxj).
  await looseBox(page, prepared().labelled).fill("1");
  await expect(line).toHaveText(TYPING);
  expect(await placed(line, below)).toEqual(samePlace(added));
  await camera.locator("video").click();
  await expect(line).toHaveText(POINT);
  expect(await placed(line, below)).toEqual(samePlace(added));
});

test("the item search's status line keeps its room as a refusal appears and clears", async ({
  page,
}) => {
  await page.goto("/scan");
  const line = searchLine(page);
  const below = [page.getByRole("heading", { name: "Cart" })];
  await pick(page, prepared().labelled);
  await looseBox(page, prepared().labelled).fill("abc");
  await expect(line).toHaveText("");
  await expect(line).toHaveCSS("border-left-color", "rgba(0, 0, 0, 0)");
  const empty = await placed(line, below);
  await pick(page, prepared().labelled);
  await expect(line).toHaveText(NOT_ADDED);
  expect(await placed(line, below)).toEqual(samePlace(empty));
  await looseBox(page, prepared().labelled).fill("1");
  await expect(line).toHaveText("");
  expect(await placed(line, below)).toEqual(samePlace(empty));
});
