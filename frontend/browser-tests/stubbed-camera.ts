/**
 * A camera that shows a label, for the browser tests: a canvas the test
 * draws the label on, streamed to the page as its camera. Chromium's own
 * fake camera shows the seed's labelled item (playwright.config.ts);
 * WebKit has no fake camera, and Firefox's shows a test pattern. The
 * page plays the stream and its decoder reads the video, as with a real
 * camera. A real iPhone's camera stays a manual test
 * (inventory-tng-8i4.60.10).
 */
import { errors, expect, type Page } from "@playwright/test";
import { test } from "./csp-violations";
import { FROZEN_PICTURE } from "./frozen-pictures";
import { prepared } from "./prepared";
import { type Label, labelOf } from "./print-labels";
import { CAMERA_READ_MS } from "./scan-page";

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
    // Whether the page's picture shows what the canvas does, each made
    // small: all but a few of their pixels near alike in brightness, read
    // from the red channel, as the label is black on white.
    const small = 48;
    const channels = 4;
    const unlikeBy = 96;
    const fewUnlike = 0.02;
    // Each copied at the canvas's size first, so both are made small
    // alike: Chromium shrinks a video otherwise than a canvas, and so made
    // a picture showing the label differ from it in more pixels than
    // fewUnlike allows. Both canvases are made once, as this runs on
    // every poll.
    const copy = document.createElement("canvas");
    copy.width = side;
    copy.height = side;
    const copyContext = copy.getContext("2d") as CanvasRenderingContext2D;
    const smaller = document.createElement("canvas");
    smaller.width = small;
    smaller.height = small;
    const smallerContext = smaller.getContext("2d", {
      willReadFrequently: true,
    }) as CanvasRenderingContext2D;
    const shrunk = (source: CanvasImageSource) => {
      copyContext.drawImage(source, 0, 0, side, side);
      smallerContext.drawImage(copy, 0, 0, small, small);
      return smallerContext.getImageData(0, 0, small, small).data;
    };
    const pictureShowsCanvas = () => {
      const picture = document.querySelector("video");
      if (
        picture === null ||
        picture.readyState < HTMLMediaElement.HAVE_CURRENT_DATA
      ) {
        return false;
      }
      const seen = shrunk(picture);
      const meant = shrunk(canvas);
      let unlike = 0;
      for (let at = 0; at < seen.length; at += channels) {
        if (Math.abs((seen[at] as number) - (meant[at] as number)) > unlikeBy) {
          unlike++;
        }
      }
      return unlike <= small * small * fewUnlike;
    };
    Object.assign(window, {
      showLabel: (label: Label) => {
        shown = label;
        draw();
      },
      pictureShowsCanvas,
      // Gives the picture its stream again, as a frozen one starts again.
      attachAgain: async () => {
        const picture = document.querySelector("video");
        const stream = picture?.srcObject;
        if (!picture || !stream) {
          throw new Error("the page shows no camera picture to start again");
        }
        picture.srcObject = null;
        picture.srcObject = stream;
        await picture.play();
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

/** How long WebKit's picture may take to show a label before it counts
 * as frozen. */
const FROZEN_MS = 3_000;

type Drawn = {
  showLabel: (each: Label) => void;
  pictureShowsCanvas: () => boolean;
  attachAgain: () => Promise<void>;
};

/** Whether the page's picture shows the canvas within `timeout`. Only a
 * wait that runs out is a no; any other error is thrown. */
async function pictureShows(page: Page, timeout: number): Promise<boolean> {
  try {
    await page.waitForFunction(
      () => (window as unknown as Drawn).pictureShowsCanvas(),
      undefined,
      // As often as the canvas is drawn, not each animation frame.
      { timeout, polling: 100 },
    );
    return true;
  } catch (error) {
    if (error instanceof errors.TimeoutError) {
      return false;
    }
    throw error;
  }
}

/**
 * Shows `label` to the camera `drawnCamera` made, and waits till the page's
 * picture shows it, so a test's read waits on the page alone and a label
 * not read was in the picture. WebKit's picture may freeze on its first
 * frame (CONTRIBUTING.md, browser tests): there it is given its stream
 * again, once per label. The app's read is never tried again.
 */
export async function show(page: Page, label: Label): Promise<void> {
  await page.evaluate((each) => {
    (window as unknown as Drawn).showLabel(each);
  }, label);
  let message = "the camera's picture shows the label drawn";
  if (
    test.info().project.use.browserName === "webkit" &&
    !(await pictureShows(page, FROZEN_MS))
  ) {
    test.info().annotations.push({
      type: FROZEN_PICTURE,
      description: `the label drawn wasn't in WebKit's picture within ${FROZEN_MS} ms`,
    });
    await page.evaluate(() => (window as unknown as Drawn).attachAgain());
    message += ", after WebKit's frozen picture was given its stream again";
  }
  expect(await pictureShows(page, CAMERA_READ_MS), message).toBe(true);
}
