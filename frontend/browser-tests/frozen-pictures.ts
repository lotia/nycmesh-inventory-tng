/**
 * A reporter that lists, after the run, every test whose camera picture
 * froze in WebKit and was given its stream again (stubbed-camera.ts,
 * show), so a run that passed says so in its log (inventory-tng-8gzj).
 */
import type { Reporter, TestCase, TestResult } from "@playwright/test/reporter";
import { testLine } from "./test-line";

/** The annotation show() gives a test whose picture it started again. */
export const FROZEN_PICTURE = "frozen picture";

export default class FrozenPictures implements Reporter {
  private readonly lines: string[] = [];

  onTestEnd(test: TestCase, result: TestResult): void {
    for (const { type, description } of result.annotations) {
      if (type === FROZEN_PICTURE) {
        this.lines.push(testLine(test, description ?? ""));
      }
    }
  }

  onEnd(): void {
    if (this.lines.length > 0) {
      process.stdout.write(
        `\nCamera pictures that froze and were started again: ${this.lines.length}\n${this.lines.join("\n")}\n`,
      );
    }
  }
}
