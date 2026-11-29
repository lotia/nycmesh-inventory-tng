import { expect, test } from "vitest";
import { asciiDigits } from "./typed-digits";

test("each script's digits read as 0-9", () => {
  expect(asciiDigits("٠١٢٣٤٥٦٧٨٩")).toBe("0123456789");
  expect(asciiDigits("०१२३४५६७८९")).toBe("0123456789");
  expect(asciiDigits("０１２３４５６７８９")).toBe("0123456789");
});

test("all but decimal digits is left as it was", () => {
  // "²" and "½" are numbers, but no decimal digit, so no 0-9.
  expect(asciiDigits("ab-12 ²½")).toBe("ab-12 ²½");
});
