/**
 * A camera that shows a label, for the browser tests: a canvas the test
 * draws the label on, streamed to the page as its camera. Chromium's own
 * fake camera shows the seed's labelled item (playwright.config.ts);
 * WebKit has no fake camera, and Firefox's shows a test pattern. The
 * page plays the stream and its decoder reads the video, as with a real
 * camera. A real iPhone's camera stays a manual test
 * (inventory-tng-8i4.60.10).
 */
import type { Page } from "@playwright/test";
import { prepared } from "./prepared";
import { type Label, labelOf } from "./print-labels";

/**
 * Makes the camera of the pages `page` opens next show the seed's labelled
 * item: Chromium's own fake camera, else a canvas.
 */
export async function labelledCamera(
  page: Page,
  browserName: string,
): Promise<void> {
  if (browserName !== "chromium") {
    await drawnCamera(page, await labelOf(page, prepared().labelled));
  }
}

/**
 * Makes the camera of the pages `page` opens next a canvas showing `label`,
 * or nothing until `show` draws one, in any engine.
 */
export async function drawnCamera(
  page: Page,
  label: Label | null = null,
): Promise<void> {
  await page.addInitScript((first) => {
    const side = 480;
    const margin = 40;
    const redrawMs = 100;
    const framesPerSecond = 10;
    const canvas = document.createElement("canvas");
    canvas.width = side;
    canvas.height = side;
    const context = canvas.getContext("2d") as CanvasRenderingContext2D;
    let shown = first;
    const draw = () => {
      context.setTransform(1, 0, 0, 1, 0, 0);
      context.fillStyle = "#fff";
      context.fillRect(0, 0, side, side);
      if (shown !== null) {
        const scale = (side - 2 * margin) / shown.modules;
        context.setTransform(scale, 0, 0, scale, margin, margin);
        context.strokeStyle = "#000";
        context.lineWidth = 1;
        context.stroke(new Path2D(shown.d));
      }
    };
    // Drawn again and again, so the stream always has a frame.
    setInterval(draw, redrawMs);
    Object.assign(window, {
      showLabel: (label: Label) => {
        shown = label;
        draw();
      },
    });
    // On the prototype: WebKit keeps its own if navigator.mediaDevices
    // is given one.
    Object.defineProperty(MediaDevices.prototype, "getUserMedia", {
      configurable: true,
      value: async () => canvas.captureStream(framesPerSecond),
    });
  }, label);
}

/** Shows `label` to the camera `drawnCamera` made. */
export async function show(page: Page, label: Label): Promise<void> {
  await page.evaluate((drawn) => {
    (window as unknown as { showLabel: (each: Label) => void }).showLabel(
      drawn,
    );
  }, label);
}
