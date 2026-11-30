/**
 * The server's limits on what a box takes, read from the page: a box
 * carries its limit as data-most-characters (web/text_limits.py
 * most_characters), so a test never writes one again
 * (backend/tests/codebase/test_limits_not_copied.py).
 */
import { expect, type Locator } from "@playwright/test";

/** The longest text `box` takes, in characters, as the page says it. */
export async function mostOf(box: Locator): Promise<number> {
  const most = Number(await box.getAttribute("data-most-characters"));
  expect(most).toBeGreaterThan(1);
  return most;
}
