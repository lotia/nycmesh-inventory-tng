/**
 * A reporter that lists, after the run, every test that test.skip or
 * test.fixme skipped and why; a skip given no reason fails a run that
 * passed (CONTRIBUTING.md, browser tests).
 */
import type {
  FullResult,
  Reporter,
  TestCase,
  TestResult,
} from "@playwright/test/reporter";

export default class SkipReasons implements Reporter {
  private readonly lines: string[] = [];
  private unexplained = 0;

  onTestEnd(test: TestCase, result: TestResult): void {
    if (result.status !== "skipped") {
      return;
    }
    const skip = test.annotations.find(
      ({ type }) => type === "skip" || type === "fixme",
    );
    // Skipped with no skip of its own (after a serial group's failure, or
    // its setup project's): nothing to explain.
    if (!skip) {
      return;
    }
    let why = `why: ${skip.description}`;
    if (!skip.description) {
      why = "no reason given";
      this.unexplained += 1;
    }
    const [, project, file, ...titles] = test.titlePath();
    this.lines.push(
      `  [${project}] ${file}:${test.location.line} ${titles.join(" › ")} — ${why}`,
    );
  }

  // Async only because Playwright takes a changed status from a promise.
  async onEnd(
    result: FullResult,
  ): Promise<{ status: FullResult["status"] } | undefined> {
    if (this.lines.length > 0) {
      process.stdout.write(
        `\n${this.lines.length} skipped by test.skip or test.fixme:\n${this.lines.join("\n")}\n`,
      );
    }
    if (this.unexplained === 0) {
      return undefined;
    }
    process.stdout.write(
      `${this.unexplained} skipped with no reason: give each one, as test.skip(condition, reason) or an annotation's description.\n`,
    );
    // An interrupted or timed-out run keeps its own status and exit code.
    return result.status === "passed" ? { status: "failed" } : undefined;
  }
}
