/**
 * The Content-Security-Policy (backend web/security_headers.py,
 * inventory-tng-e0y): what it refuses fails a test, and what the pages
 * need, it allows.
 */

import { expect, type Page } from "@playwright/test";
import { HTTP_STATUS } from "../src/shared/http-status";
import { POLICY_NAMED, settled, test } from "./csp-violations";

/** Adds an inline script to `page`, which the policy refuses. */
async function injectInlineScript(page: Page): Promise<void> {
  await page.evaluate(() => {
    const inline = document.createElement("script");
    inline.textContent = "document.title = 'injected';";
    document.body.append(inline);
  });
}

test("a violation is caught, so it would fail the test", async ({
  page,
  violations,
}) => {
  await page.goto("/scan");
  await injectInlineScript(page);
  await expect.poll(() => violations.join("\n")).toContain("script-src");
  await expect(page).not.toHaveTitle("injected");
  // Caught: this test's own, made on purpose.
  violations.length = 0;
});

test("a violation made by a test's last action is caught too", async ({
  context,
  page,
  violations,
}) => {
  await page.goto("/scan");
  await injectInlineScript(page);
  // What the fixture waits for before it checks: no poll, no other action.
  await settled(context);
  expect(violations.join("\n")).toContain("script-src");
  violations.length = 0;
});

test.describe("without scripts", () => {
  test.use({ javaScriptEnabled: false });

  test("a violation is caught, so it would fail the test", async ({
    context,
    page,
    violations,
  }) => {
    // A page given an inline style, which the policy refuses.
    await page.route("**/admin/items", async (route) => {
      const response = await route.fetch();
      const body = (await response.text()).replace(
        "</body>",
        '<p style="color: red">Injected</p></body>',
      );
      await route.fulfill({ response, body });
    });
    await page.goto("/admin/items");
    // What the fixture waits for before it checks.
    await settled(context);
    // Firefox's message runs over lines.
    expect(violations).toEqual([
      expect.stringMatching(
        new RegExp(`${POLICY_NAMED.source}.* on .*/admin/items$`, "s"),
      ),
    ]);
    violations.length = 0;
  });
});

test("a test whose last action starts a navigation is checked too", async ({
  page,
}) => {
  await page.goto("/scan");
  // The document is replaced while the fixture asks it for its refusals.
  await page.evaluate(() => {
    location.href = "/admin";
  });
});

test("the scan page may compile the decoder's WebAssembly", async ({
  page,
}) => {
  await page.goto("/scan");
  // The smallest module there is: its header alone.
  const compiled = await page.evaluate(async () => {
    const module = await WebAssembly.compile(
      new Uint8Array([0, 0x61, 0x73, 0x6d, 1, 0, 0, 0]),
    );
    return module instanceof WebAssembly.Module;
  });
  expect(compiled).toBe(true);
});

test("a <select> is refused nothing, and keeps its ellipsis", async ({
  context,
  page,
  browserName,
  violations,
}) => {
  // What the backend answers each report: 204, counted.
  const answers: number[] = [];
  await page.route("**/api/csp-reports", async (route) => {
    const response = await route.fetch();
    answers.push(response.status());
    await route.fulfill({ response });
  });
  // The scan page has selects of its own too.
  await page.goto("/scan");
  // Safari 27.2 refuses its own style for a <select> as each is made
  // (WebKit bug 327212, fixed in Playwright 1.65's WebKit), unless the
  // policy allows it by its hash (web/security_headers.py). A page's own
  // attribute of the same text is allowed with it.
  await page.evaluate(() => {
    // Two selects, cut short by an ellipsis or not, set by script, which
    // the policy allows.
    for (const textOverflow of ["ellipsis", "clip"]) {
      const select = document.createElement("select");
      select.id = textOverflow;
      select.style.width = "6em";
      select.style.textOverflow = textOverflow;
      select.append(new Option("An option too long for its select"));
      document.body.prepend(select);
    }
    const same = document.createElement("span");
    same.setAttribute("style", "text-overflow:inherit");
    const ours = document.createElement("p");
    ours.setAttribute("style", "color: red");
    document.body.append(same, ours);
  });
  // Caught: this test's own <p>, made on purpose, and nothing else, as
  // the browser says each in the order the elements were made.
  await expect
    .poll(() => violations)
    .toEqual([expect.stringMatching(/^style-src-attr refused inline \(P\) /)]);
  violations.length = 0;
  // WebKit and Firefox report ours alone, and the backend counts it;
  // Chromium sends its reports by the Reporting API, over HTTPS only.
  await expect
    .poll(() => answers)
    .toEqual(browserName === "chromium" ? [] : [HTTP_STATUS.noContent]);
  // The reports after ours, the screenshots' below, go to the backend
  // unwatched: WebKit sends them late, and a handler still fetching one
  // when the test ends fails it.
  await page.unrouteAll({ behavior: "wait" });
  // Refused, WebKit's style takes the select's text-overflow with it.
  // Not hiding the caret, which Playwright does by a <style> of its own.
  const drawn = (id: string) =>
    page.locator(`#${id}`).screenshot({ caret: "initial" });
  expect((await drawn("ellipsis")).equals(await drawn("clip"))).toBe(false);
  // WebKit refuses a <style> Playwright adds to take a screenshot: that
  // alone is let pass, once the last screenshot's has reached the test.
  await settled(context);
  const screenshots = /^style-src-elem refused inline \(#document\) /;
  expect(violations.filter((found) => !screenshots.test(found))).toEqual([]);
  violations.length = 0;
});
