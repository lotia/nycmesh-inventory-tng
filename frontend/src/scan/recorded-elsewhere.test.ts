import { describe, expect, test } from "vitest";
import type { Body, Recorded } from "../shared/outbox";
import { wordsOf } from "../shared/outbox-notes";
import { testCatalogue } from "../testing/catalogue";
import { KEY, moveBody } from "../testing/saves";
import { freshCart } from "./cart";
import { asSave } from "./older-builds";
import { toCart } from "./older-to-cart";
import {
  changesShown,
  differenceOf,
  differences,
  recordedLines,
  reportsAdded,
} from "./recorded-elsewhere";

const OPEN = "5d0c2f1e-7a7b-4f43-9c1a-2b3c4d5e6f70";

/** A move from the hub to the van holding `lines`. */
function move(lines: Body["lines"], fields: Partial<Body> = {}): Body {
  return moveBody({ installNumber: null, lines, ...fields });
}

const boxes = (n: number) => ({
  itemId: 100,
  quantity: `${4 * n}.000`,
  unit: "each",
  packageId: 1000,
  packageSize: "4",
});
const metres = (n: number) => ({
  itemId: 101,
  quantity: String(n),
  unit: "m",
});
const cut = (n: number) => ({ ...metres(n), openPackageKey: OPEN });

const recorded = (batch: Body): Recorded => ({
  by: "elsewhere",
  transactionId: 7,
  batch,
});

/** `mine`, as a cart put back with what `was` holds, then changed, sends
 * it, unless it says what it was changed from. */
const putBack = (was: Body, mine: Body): Body => ({
  changedFrom: was.lines,
  ...mine,
});

/** What changesShown says, as plain text, each note after its line. */
function shown(was: Body, mine: Body): string[] {
  return changesShown(recorded(was), putBack(was, mine), testCatalogue).map(
    ({ words, note }) =>
      wordsOf(words) + (note === null ? "" : ` / ${wordsOf(note.bold)}`),
  );
}

describe("what differs", () => {
  test("each line by item and form: more, new, fewer, and gone", () => {
    expect(
      shown(move([boxes(2), metres(5)]), move([boxes(1), metres(25), cut(3)])),
    ).toEqual([
      "LiteBeam 5AC: 1 × Box fewer / Recorded 2 × Box, you changed it to 1. An administrator will correct it.",
      "Cat6 cable: 20 m more",
      "Cat6 cable: 3 m from an open package, new / Can't add these items. Please rescan.",
    ]);
    expect(shown(move([metres(5)]), move([]))).toEqual([
      // Removed, in Ali's words (inventory-tng-0gg, 2026-11-15, 7).
      "Cat6 cable: removed / Recorded 5 m, you removed it. An administrator will correct it.",
    ]);
    expect(shown(move([boxes(2)]), move([]))).toEqual([
      "LiteBeam 5AC: removed / Recorded 2 × Box, you removed it. An administrator will correct it.",
    ]);
    expect(
      shown(move([]), move([{ itemId: 100, quantity: "1", unit: "each" }])),
    ).toEqual(["LiteBeam 5AC: 1, new"]);
  });

  test("the same lines, in any order or way of writing them, differ in nothing", () => {
    const was = move([boxes(1), metres(5)]);
    expect(
      differences(
        was,
        putBack(
          was,
          move([
            { ...metres(5), quantity: 5 },
            { ...boxes(1), quantity: "4" },
          ]),
        ),
      ),
    ).toEqual([]);
  });

  test("moved between other places, every line differs", () => {
    const was = move([metres(5)]);
    const changed = differences(
      was,
      putBack(was, move([metres(5)], { toLocationId: 11 })),
    );
    expect(changed.map(({ recorded, mine }) => [recorded, mine])).toEqual([
      [0, 5000],
      [5000, 0],
    ]);
  });

  test("another volunteer alone moves nothing otherwise", () => {
    const was = move([metres(5)]);
    expect(
      differences(was, putBack(was, move([metres(5)], { volunteerId: 2 }))),
    ).toEqual([]);
  });

  test("a report it makes anew is said, and never goes back", () => {
    const said = move([], { kind: "report", toLocationId: null });
    expect(
      reportsAdded(said, { ...said, usedUp: [OPEN], lengths: null }),
    ).toEqual(["usedUp"]);
    expect(
      shown(said, {
        ...said,
        lengths: [{ openPackageKey: OPEN, left: "12", unit: "m" }],
      }),
    ).toEqual([
      "What is on an open package, new / Can't add these items. Please rescan.",
    ]);
  });

  test("a length said again as it was is no change; a quantity it cannot read counts as none", () => {
    const length = { openPackageKey: OPEN, left: "12", unit: "m" };
    const said = move([], { kind: "report", lengths: [length] });
    expect(reportsAdded(said, { ...said, lengths: [length] })).toEqual([]);
    expect(recordedLines(recorded(said), testCatalogue).map(wordsOf)).toEqual([
      "What is on an open package",
    ]);
    const was = move([metres(5)]);
    expect(
      differences(
        was,
        putBack(was, move([{ ...metres(5), quantity: "5.5555" }])),
      ),
    ).toEqual([
      {
        line: { ...metres(5), quantity: "5.5555" },
        kind: "move",
        recorded: 5000,
        mine: 0,
        changed: -5000,
      },
    ]);
  });

  test("a batch from before another tab's change, which says nothing it was changed from, changed nothing: that tab did", () => {
    const newer = move([boxes(2), metres(9)]);
    const older = move([boxes(1), metres(5)]);
    expect(differences(newer, older)).toEqual([]);
    expect(changesShown(recorded(newer), older, testCatalogue)).toEqual([]);
    expect(differenceOf(older, newer)).toBeNull();
  });

  test("only what the volunteer changed since it went back: not what the other tab changed", () => {
    const back = move([boxes(1), metres(5)]);
    // The other tab added a box and took off 3 m, then recorded first.
    const other = move([boxes(2), metres(2)]);
    // This one took off 4 m, and kept the box as it went back.
    const mine = putBack(back, move([boxes(1), metres(1)]));
    expect(shown(other, mine)).toEqual([
      "Cat6 cable: 1 m fewer / Recorded 2 m, you changed it to 1 m. An administrator will correct it.",
    ]);
    // Kept as it went back while the other tab took off: nothing to add.
    const kept = putBack(back, move([boxes(1), metres(5)]));
    expect(shown(other, kept)).toEqual([]);
    expect(differenceOf(other, kept)).toBeNull();
  });

  test("an opening recorded, and a move sent, each line said of its own batch", () => {
    const opened = {
      ...boxes(1),
      openPackageKey: OPEN,
    };
    const opening = move([opened], { kind: "open", toLocationId: 10 });
    expect(
      shown(opening, move([metres(1)])).map((said) => said.split(" / ")[0]),
    ).toEqual(["Cat6 cable: 1 m, new", "LiteBeam 5AC: removed"]);
  });

  test("what was recorded, line by line, then its reports", () => {
    const was = recorded(move([boxes(2), cut(3)], { usedUp: [OPEN] }));
    expect(recordedLines(was, testCatalogue).map(wordsOf)).toEqual([
      "LiteBeam 5AC: 2 × Box",
      "Cat6 cable: 3 m from an open package",
      "Open package said used up",
    ]);
  });

  test("names and package names are never the page's counts", () => {
    const [line] = recordedLines(recorded(move([boxes(2)])), testCatalogue);
    expect(line).toEqual([
      { quoted: "LiteBeam 5AC" },
      ": ",
      "2",
      " × ",
      { quoted: "Box" },
    ]);
  });
});

describe("the difference", () => {
  test("only what it adds, not from an open package, under a new key, as the save was", () => {
    const mine = move([boxes(3), metres(10), cut(3)], {
      usedUp: [OPEN],
      volunteerId: 2,
    });
    const was = move([boxes(1), metres(12)]);
    const difference = differenceOf(was, putBack(was, mine));
    expect(difference).toMatchObject({
      kind: "move",
      volunteerId: 2,
      fromLocationId: 10,
      toLocationId: 12,
      lines: [
        {
          itemId: 100,
          quantity: "8",
          unit: "each",
          packageId: 1000,
          packageSize: "4",
        },
      ],
    });
    expect(difference).not.toHaveProperty("usedUp");
    expect(difference?.key).not.toBe(KEY);
    // Made from the save's key: added again, it is the same batch.
    expect(differenceOf(was, putBack(was, mine))?.key).toBe(difference?.key);
  });

  test("each of two batches under one key has a key of its own (inventory-tng-3iy)", () => {
    const was = move([boxes(1)]);
    const first = differenceOf(was, putBack(was, move([boxes(2)])));
    const second = differenceOf(was, putBack(was, move([boxes(3)])));
    expect(first?.key).not.toBe(second?.key);
    expect(second?.key).not.toBe(KEY);
  });

  test("none when it adds nothing that can go back", () => {
    const was = move([metres(5)]);
    expect(
      differenceOf(was, putBack(was, move([metres(5), cut(1)]))),
    ).toBeNull();
    expect(differenceOf(was, putBack(was, move([metres(2)])))).toBeNull();
  });

  test("goes in a cart as a save put back does, under its key", () => {
    const was = move([boxes(1)]);
    const difference = differenceOf(was, putBack(was, move([boxes(3)])));
    expect(difference).not.toBeNull();
    const { cart, gaps } = toCart(
      asSave(difference),
      testCatalogue,
      freshCart(),
    );
    expect(cart).toMatchObject({
      kind: "move",
      fromId: 10,
      toId: 12,
      batchKey: difference?.key,
      lines: [{ itemId: 100, packages: { 1000: "2" } }],
    });
    expect(gaps).toEqual([]);
  });
});
