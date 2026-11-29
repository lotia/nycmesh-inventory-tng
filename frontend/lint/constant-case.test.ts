/**
 * constant-case.grit flags each line of constant-case.cases.ts marked
 * "flagged" and no other. Biome's GritQL grammar can change between
 * versions, so this fails when an upgrade stops the plugin catching names.
 * Run by npm run lint-plugins, with Node's own test runner.
 */

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import {
  cpSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";

const here = import.meta.dirname;
const biome = join(here, "..", "node_modules", ".bin", "biome");
// Its own folder and config, so only the plugin and the cases are linted.
const folder = mkdtempSync(join(tmpdir(), "constant-case-"));
after(() => rmSync(folder, { recursive: true, force: true }));

type Report = {
  diagnostics: { category: string; location: { start: { line: number } } }[];
};

/** Biome's report on the cases, linted with the plugin alone. */
function linted(): Report {
  cpSync(join(here, "constant-case.grit"), join(folder, "constant-case.grit"));
  cpSync(join(here, "constant-case.cases.ts"), join(folder, "cases.ts"));
  writeFileSync(
    join(folder, "biome.json"),
    JSON.stringify({
      vcs: { enabled: false },
      linter: { rules: { preset: "none" } },
      plugins: ["./constant-case.grit"],
    }),
  );
  let output = "";
  let said = "";
  try {
    output = execFileSync(biome, ["lint", "--reporter=json", "cases.ts"], {
      cwd: folder,
      encoding: "utf8",
      stdio: ["ignore", "pipe", "pipe"],
    });
  } catch (error) {
    // Biome exits non-zero when it reports something: the report is kept.
    ({ stdout: output, stderr: said } = error as {
      stdout: string;
      stderr: string;
    });
  }
  const start = output.indexOf("{");
  // No report at all: the plugin did not load, say for a grammar change.
  assert.ok(start >= 0, `Biome gave no report:\n${output}${said}`);
  return JSON.parse(output.slice(start));
}

test("the plugin flags each marked case and nothing else", () => {
  const report = linted();
  const flagged = report.diagnostics
    .filter((each) => each.category === "plugin")
    .map((each) => each.location.start.line);
  const marked = readFileSync(join(here, "constant-case.cases.ts"), "utf8")
    .split("\n")
    .flatMap((line, at) => (line.endsWith("// flagged") ? [at + 1] : []));
  assert.ok(marked.length > 0);
  assert.deepEqual(
    flagged.sort((a, b) => a - b),
    marked,
  );
});
