/**
 * A box's aria-describedby and aria-invalid, to spread onto it
 * (`<input {...refusedBox(problemId, [hintId])} />`): the ids in
 * `described` and, refused, the id of what says why (`problem`) first, so
 * a screen reader hears why it was refused before anything else, and
 * aria-invalid. A box whose problem sits inside its `labelled` label hears
 * it in its name already, so is only marked invalid. The server pages'
 * described_by macro (_described_by.html) marks their boxes the same way.
 * Only this writes aria-invalid: lint/refused-box.grit refuses it
 * anywhere else.
 */
export function refusedBox(
  problem: string | undefined,
  described: readonly string[] = [],
  labelled = false,
): {
  "aria-invalid": true | undefined;
  "aria-describedby": string | undefined;
} {
  const ids =
    problem === undefined || labelled ? described : [problem, ...described];
  return {
    // biome-ignore lint/plugin: the one place a box is marked refused
    "aria-invalid": problem === undefined ? undefined : true,
    "aria-describedby": ids.length > 0 ? ids.join(" ") : undefined,
  };
}
