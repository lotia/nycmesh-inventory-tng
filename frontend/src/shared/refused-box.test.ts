import { expect, test } from "vitest";
import { refusedBox } from "./refused-box";

test.each([
  {
    box: "not refused, described by its own ids only",
    problem: undefined,
    described: ["now", "after"],
    invalid: undefined,
    describedBy: "now after",
  },
  {
    box: "neither refused nor described, with neither attribute",
    problem: undefined,
    described: [],
    invalid: undefined,
    describedBy: undefined,
  },
  {
    box: "refused, invalid and hearing its problem first",
    problem: "problem",
    described: ["now", "after"],
    invalid: true,
    describedBy: "problem now after",
  },
  {
    box: "refused and otherwise undescribed, described by its problem",
    problem: "problem",
    described: [],
    invalid: true,
    describedBy: "problem",
  },
])("a box $box", ({ problem, described, invalid, describedBy }) => {
  expect(refusedBox(problem, described)).toEqual({
    // biome-ignore lint/plugin: what refusedBox writes, checked
    "aria-invalid": invalid,
    "aria-describedby": describedBy,
  });
});

test("a box refused by a problem inside its label is only marked invalid", () => {
  expect(refusedBox("problem", ["hint"], true)).toEqual({
    // biome-ignore lint/plugin: what refusedBox writes, checked
    "aria-invalid": true,
    "aria-describedby": "hint",
  });
});
