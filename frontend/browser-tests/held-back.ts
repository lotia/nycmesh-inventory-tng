import { expect, type Locator } from "@playwright/test";

/**
 * Fills `box` with `refused`, which the server would not take, and checks
 * the page shows `said`, marks the box and holds `save` back; then with
 * `right`, and checks all that is gone (frontend/src/admin/hold-refused.ts).
 */
export async function heldBackUntilPutRight(
  box: Locator,
  save: Locator,
  said: Locator,
  { refused, right }: { refused: string; right: string },
): Promise<void> {
  await box.fill(refused);
  await expect(said).toBeVisible();
  await expect(box).toHaveAttribute("aria-invalid", "true");
  const sent = box.page().url();
  // Marked as the browser refuses it, so a tap that never came fails; a
  // mark from an earlier call on the same box is cleared first.
  await box.evaluate((input) => {
    delete input.dataset.refused;
    input.addEventListener(
      "invalid",
      () => {
        input.dataset.refused = "yes";
      },
      { once: true },
    );
  });
  await save.tap();
  // The browser refuses to send the form, and takes one to the box.
  await expect(box).toHaveAttribute("data-refused", "yes");
  await expect(box).toBeFocused();
  expect(box.page().url()).toBe(sent);
  await expect(said).toBeVisible();

  await box.fill(right);
  await expect(said).toBeHidden();
  await expect(box).not.toHaveAttribute("aria-invalid");
  expect(
    await box.evaluate((input: HTMLInputElement) => input.validity.valid),
  ).toBe(true);
}
