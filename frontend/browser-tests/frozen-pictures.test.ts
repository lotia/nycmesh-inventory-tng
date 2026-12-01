import type { TestCase, TestResult } from "@playwright/test/reporter";
import { afterEach, describe, expect, it, vi } from "vitest";
import FrozenPictures, { FROZEN_PICTURE } from "./frozen-pictures";

/** A test as Playwright hands it to a reporter, with what the reporter reads. */
const testCase = {
  location: { line: 63 },
  titlePath: () => ["", "webkit", "camera-in-view.spec.ts", "the camera"],
} as unknown as TestCase;

/** What the reporter writes after a test with these annotations. */
function run(annotations: TestResult["annotations"]): string {
  const write = vi
    .spyOn(process.stdout, "write")
    .mockImplementation(() => true);
  const reporter = new FrozenPictures();
  reporter.onTestEnd(testCase, { annotations } as TestResult);
  reporter.onEnd();
  return write.mock.calls.map(([text]) => String(text)).join("");
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("FrozenPictures", () => {
  it("lists a test whose picture was started again, and why", () => {
    const output = run([{ type: FROZEN_PICTURE, description: "froze" }]);
    expect(output).toContain(
      "Camera pictures that froze and were started again: 1",
    );
    expect(output).toContain(
      "[webkit] camera-in-view.spec.ts:63 the camera — froze",
    );
  });

  it("says nothing when no picture froze", () => {
    expect(run([{ type: "skip", description: "why" }])).toBe("");
  });
});
