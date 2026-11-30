/**
 * The scan page's camera stays where it is as labels are scanned, at a
 * phone's width, as each new line goes below it, and Back to camera brings
 * it back once the volunteer has scrolled away (Ali, 2026-11-24,
 * inventory-tng-fdnt). Opening the camera brings its picture wholly on the
 * screen, and off the screen it reads no labels (Ali, 2026-11-24,
 * inventory-tng-rj2g). The alert that a newer build is out, which the
 * first scan takes away, sits below it (Ali, 2026-11-24,
 * inventory-tng-oaao). The camera here is a canvas this test draws each
 * label on (stubbed-camera.ts), in place of a fake camera's one label.
 */
import { expect, type Page } from "@playwright/test";
import { test } from "./csp-violations";
import { prepared } from "./prepared";
import { type Label, labelOf } from "./print-labels";
import { samePlace } from "./same-place";
import { CAMERA_READ_MS, looseBox, startMove } from "./scan-page";
import { drawnCamera, show } from "./stubbed-camera";

/** Where the camera's picture's top is on the screen, and how far the page
 * is scrolled. */
async function cameraPlace(page: Page) {
  return page.locator("video").evaluate((video) => ({
    top: video.getBoundingClientRect().top,
    scrolled: window.scrollY,
  }));
}

/** How long the page keeps its place before it counts as still: Firefox's
 * smooth scroll may keep one place for a few frames before it ends. */
const STILL_MS = 300;
/** How long the page may take to come to rest, its scrolling and STILL_MS. */
const SCROLL_LIMIT_MS = 5000;

/** Waits for the page to stop scrolling: the same place for STILL_MS. */
async function settled(page: Page) {
  await page.evaluate(
    ({ stillMs, limitMs }) =>
      new Promise<void>((done, fail) => {
        const start = performance.now();
        let last = window.scrollY;
        let since = start;
        const check = (now: number) => {
          if (window.scrollY !== last) {
            last = window.scrollY;
            since = now;
          } else if (now - since >= stillMs) {
            done();
            return;
          }
          if (now - start >= limitMs) {
            fail(new Error(`still scrolling after ${limitMs} ms`));
            return;
          }
          requestAnimationFrame(check);
        };
        requestAnimationFrame(check);
      }),
    { stillMs: STILL_MS, limitMs: SCROLL_LIMIT_MS },
  );
}

test("the camera stays put as labels are scanned, reads none off the screen, and Back to camera brings it back", async ({
  page,
}) => {
  const radio = prepared().labelled;
  const other = "NanoStation 5AC Loco";
  const cable = "Outdoor Cat6 cable";
  const labels = [
    await labelOf(page, radio),
    await labelOf(page, other),
    await labelOf(page, cable),
  ];
  await drawnCamera(page);
  await page.goto("/scan");
  // A move from the shelf, where the cable's box is open.
  await startMove(page);
  await page.getByRole("button", { name: "Scan with the camera" }).click();
  const camera = page.getByRole("region", { name: "Camera" });
  const picture = page.locator("video");
  const back = page.getByRole("button", { name: "Back to camera" });
  await expect(camera.getByRole("status")).toHaveText(
    "Point the camera at a label.",
    { timeout: CAMERA_READ_MS },
  );
  // Opened from the page's top, where the picture would run off the
  // screen's bottom: the page brings it wholly on, with no Back to camera.
  await expect(picture).toBeInViewport({ ratio: 1 });
  await expect(back).toBeHidden();
  // Another tab of a newer build: with the cart empty, the alert shows;
  // the first scan takes it away.
  const newer = await page.context().newPage();
  await newer.goto("/scan");
  await newer.evaluate(() =>
    localStorage.setItem(
      "inventory.build",
      JSON.stringify({ build: "2999-01-01T00:00:00.000Z" }),
    ),
  );
  // Its storage event is sent; closed, it can't hide this page.
  await newer.close();
  const alert = page.getByRole("alert").filter({ hasText: "updated" });
  await expect(alert).toBeVisible();
  await settled(page);
  const before = await cameraPlace(page);

  for (const [at, name] of [radio, other, cable].entries()) {
    await show(page, labels[at] as Label);
    await expect(camera.getByRole("status")).toHaveText(`Added one: ${name}.`, {
      timeout: CAMERA_READ_MS,
    });
    const now = await cameraPlace(page);
    expect(now.scrolled).toEqual(samePlace(before.scrolled));
    expect(Math.abs(now.top - before.top)).toBeLessThanOrEqual(2);
    await expect(alert).toBeHidden();
  }
  // Newest first: each line's item, named first in it.
  const lines = page
    .getByRole("heading", { name: "Cart" })
    .locator("xpath=following-sibling::ul[1]/li/div[1]/strong");
  await expect(lines).toHaveText([cable, other, radio]);
  // Out of view longer than a repeat's quiet time before the picture
  // leaves the screen, the first label is a scan of its own when shown
  // again: one in view just before would count as held there throughout.
  await page.waitForTimeout(2_500);

  // Down to the first scan's line, to type: no Back to camera meanwhile.
  // Scrolled to first, as a volunteer does to tap it: filling scrolls
  // nowhere in WebKit.
  const loose = looseBox(page, radio);
  await loose.scrollIntoViewIfNeeded();
  await loose.fill("3");
  await expect(picture).not.toBeInViewport({ ratio: 1 });
  await expect(back).toBeHidden();
  await loose.blur();
  await expect(back).toBeVisible();

  // Off the screen, a label shown is not read: its line is as it was
  // after longer than a repeat's quiet time (repeated-reads.ts), so it is
  // taken once read. The camera's line says to point the camera, as
  // typing put that over what the last label did (inventory-tng-0w3n).
  const status = camera.getByRole("status");
  await show(page, labels[0] as Label);
  await page.waitForTimeout(2_500);
  await expect(loose).toHaveValue("3");
  await expect(status).toHaveText("Point the camera at a label.");

  // At the page's bottom, nothing is left under it.
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  const button = await back.boundingBox();
  const discard = await page
    .getByRole("button", { name: "Discard cart" })
    .boundingBox();
  expect((discard?.y ?? 0) + (discard?.height ?? 0)).toBeLessThanOrEqual(
    button?.y ?? 0,
  );

  // By keyboard: focus goes to the camera, not lost as the button goes.
  await back.focus();
  await page.keyboard.press("Enter");
  await expect(picture).toBeInViewport({ ratio: 1 });
  await expect(back).toBeHidden();
  await expect(camera).toBeFocused();
  // Wholly on the screen again, the label is read.
  await expect(status).toHaveText(`Added one: ${radio}.`, {
    timeout: CAMERA_READ_MS,
  });
  await expect(loose).toHaveValue("4");
});
