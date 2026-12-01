/**
 * A form that makes something shown once is sent once, however often its
 * button is tapped (inventory-tng-8i4.83): a second sending would answer
 * "Already sent", and the code the first made would never be seen.
 */
import { expect, type Locator } from "@playwright/test";
import { test } from "./csp-violations";
import { makeCode } from "./registration-codes";
import { doubleTap, middleOf } from "./taps";

/**
 * Double tapped, its answer held back till both taps are made, so the
 * second lands on the form already sent, never on the page that answers.
 */
async function doubleTapBeforeTheAnswer(button: Locator): Promise<void> {
  const page = button.page();
  const at = await middleOf(button);
  let answer = () => {};
  const tapped = new Promise<void>((resolve) => {
    answer = resolve;
  });
  const sent = (url: URL) => url.pathname.startsWith("/admin/");
  await page.route(sent, async (route) => {
    if (route.request().method() === "POST") {
      await tapped;
    }
    await route.fallback();
  });
  await doubleTap(page, at);
  answer();
  await page.unroute(sent);
}

test("a double tap sends the form once, and shows the code", async ({
  page,
}) => {
  let posts = 0;
  page.on("request", (request) => {
    if (request.method() === "POST") posts += 1;
  });
  // Asked to confirm, the confirm form is sent next: once too.
  const asked = await makeCode(page, "Double tap", doubleTapBeforeTheAnswer);
  expect(posts).toBe(asked ? 2 : 1);
});
