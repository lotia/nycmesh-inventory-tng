import type {
  FullResult,
  TestCase,
  TestResult,
} from "@playwright/test/reporter";
import { afterEach, describe, expect, it, vi } from "vitest";
import SkipReasons from "./skip-reasons";

/** A test as Playwright hands it to a reporter, with what the reporter reads. */
function testCase(
  title: string,
  annotations: TestCase["annotations"],
  line = 12,
): TestCase {
  return {
    annotations,
    location: { line },
    titlePath: () => ["", "webkit crawl", "print.spec.ts", "a label", title],
  } as unknown as TestCase;
}

/** What the reporter writes, and the status it gives the run. */
async function run(
  tests: [TestCase, TestResult["status"]][],
  ended: FullResult["status"] = "passed",
) {
  const write = vi
    .spyOn(process.stdout, "write")
    .mockImplementation(() => true);
  const reporter = new SkipReasons();
  for (const [test, status] of tests) {
    reporter.onTestEnd(test, { status } as TestResult);
  }
  const status = (await reporter.onEnd({ status: ended } as FullResult))
    ?.status;
  const output = write.mock.calls.map(([text]) => String(text)).join("");
  return { output, status };
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("the skip reasons reporter", () => {
  it("lists each skip with its engine, place, title and reason", async () => {
    const { output, status } = await run([
      [
        testCase("prints", [
          { type: "skip", description: "only Chromium prints to PDF" },
        ]),
        "skipped",
      ],
    ]);

    expect(output).toBe(
      "\n1 skipped by test.skip or test.fixme:\n  [webkit crawl] print.spec.ts:12 a label › prints — why: only Chromium prints to PDF\n",
    );
    expect(status).toBeUndefined();
  });

  it("fails the run on a skip with no reason", async () => {
    const { output, status } = await run([
      [testCase("prints", [{ type: "skip" }], 30), "skipped"],
    ]);

    expect(output).toContain(
      "  [webkit crawl] print.spec.ts:30 a label › prints — no reason given\n",
    );
    expect(output).toContain("1 skipped with no reason");
    expect(status).toBe("failed");
  });

  it.each(["interrupted", "timedout", "failed"] as const)(
    "leaves a run that ended %s as it was",
    async (ended) => {
      const { output, status } = await run(
        [[testCase("prints", [{ type: "fixme" }]), "skipped"]],
        ended,
      );

      expect(output).toContain("1 skipped with no reason");
      expect(status).toBeUndefined();
    },
  );

  it("says nothing of tests that ran, or were skipped with no skip of their own", async () => {
    const { output, status } = await run([
      [testCase("prints", []), "passed"],
      [testCase("after a failure", []), "skipped"],
    ]);

    expect(output).toBe("");
    expect(status).toBeUndefined();
  });
});
