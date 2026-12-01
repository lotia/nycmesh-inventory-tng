import type { TestCase } from "@playwright/test/reporter";

/** A reporter's line for `test` in the run's log: its project, file, line
 * and titles, then `why`. */
export function testLine(test: TestCase, why: string): string {
  const [, project, file, ...titles] = test.titlePath();
  return `  [${project}] ${file}:${test.location.line} ${titles.join(" › ")} — ${why}`;
}
