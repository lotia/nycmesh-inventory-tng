import { describe, expect, it } from "vitest";
import { composing } from "./composing";

describe("composing", () => {
  it.each<[string, KeyboardEventInit]>([
    [
      "Chrome's or Firefox's key during composition",
      { key: "ArrowDown", keyCode: 229, isComposing: true },
    ],
    [
      "Safari's Enter that commits, after compositionend",
      { key: "Enter", keyCode: 229 },
    ],
  ])("is true for %s", (_, init) => {
    expect(composing(new KeyboardEvent("keydown", init))).toBe(true);
  });

  it.each(["Enter", "ArrowDown", "ArrowUp", "Escape", "a"])(
    "is false for %s typed without an input method",
    (key) => {
      expect(composing(new KeyboardEvent("keydown", { key }))).toBe(false);
    },
  );

  it("is false for an Android keyboard's Enter after a word", () => {
    const enter = { key: "Enter", keyCode: 13, isComposing: true };
    expect(composing(new KeyboardEvent("keydown", enter))).toBe(false);
  });
});
