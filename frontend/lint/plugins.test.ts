/**
 * Each GritQL plugin here, <name>.grit, flags each line of its file of
 * cases, <name>.cases.ts (or .tsx, for one about JSX), marked "flagged"
 * and no other. Biome's GritQL grammar can change between
 * versions, so this fails when an upgrade stops a plugin catching names.
 * Run by npm run lint-plugins, with Node's own test runner.
 */

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import {
  cpSync,
  mkdirSync,
  mkdtempSync,
  readdirSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";

const here = import.meta.dirname;
const biome = join(here, "..", "node_modules", ".bin", "biome");
const files = readdirSync(here);
const plugins = files
  .filter((file) => file.endsWith(".grit"))
  .map((file) => file.slice(0, -".grit".length));
// A folder of its own for each plugin, so only it and its cases are linted.
const scratch = mkdtempSync(join(tmpdir(), "lint-plugins-"));
after(() => rmSync(scratch, { recursive: true, force: true }));

type Report = {
  diagnostics: { category: string; location: { start: { line: number } } }[];
};

/** Biome's report on a plugin's cases, linted with that plugin alone. */
function linted(plugin: string, cases: string): Report {
  const folder = join(scratch, plugin);
  mkdirSync(folder);
  cpSync(join(here, `${plugin}.grit`), join(folder, `${plugin}.grit`));
  cpSync(join(here, cases), join(folder, cases));
  writeFileSync(
    join(folder, "biome.json"),
    JSON.stringify({
      vcs: { enabled: false },
      linter: { rules: { preset: "none" } },
      plugins: [`./${plugin}.grit`],
    }),
  );
  let output = "";
  let said = "";
  try {
    output = execFileSync(biome, ["lint", "--reporter=json", cases], {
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

test("each plugin biome.json applies is tested, and no other", () => {
  const config = JSON.parse(
    readFileSync(join(here, "..", "biome.json"), "utf8"),
  ) as { overrides: { plugins?: string[] }[] };
  const applied = config.overrides.flatMap((each) => each.plugins ?? []);
  assert.deepEqual(
    applied.map((path) => path.slice("./lint/".length, -".grit".length)).sort(),
    [...plugins].sort(),
  );
});

for (const plugin of plugins) {
  test(`${plugin} flags each marked case and nothing else`, () => {
    const cases = files.find((file) => file.startsWith(`${plugin}.cases.`));
    assert.ok(cases, `${plugin}.grit has no file of cases`);
    const flagged = linted(plugin, cases)
      .diagnostics.filter((each) => each.category === "plugin")
      .map((each) => each.location.start.line);
    const marked = readFileSync(join(here, cases), "utf8")
      .split("\n")
      .flatMap((line, at) => (line.endsWith("// flagged") ? [at + 1] : []));
    assert.ok(marked.length > 0);
    assert.deepEqual(
      flagged.sort((a, b) => a - b),
      marked,
    );
  });
}
