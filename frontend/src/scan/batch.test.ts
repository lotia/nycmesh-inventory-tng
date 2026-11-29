import { describe, expect, test } from "vitest";
import { messages as pseudo } from "../locales/pseudo.po";
import { say, speak } from "../shared/i18n";
import { cart } from "../testing/cart";
import { cable, openAt, radio, testCatalogue } from "../testing/catalogue";
import { saidAsText } from "../testing/said";
import {
  addSomethingMessage,
  batchWords,
  enterAgainInMessage,
  installDigitsMessage,
  installRangeMessage,
  itemGoneMessage,
  itemsMessage,
  moveMessage,
  pickFromMessage,
  pickToMessage,
  pickYourNameMessage,
  samePlaceMessage,
  toBatch,
  tooMuchForOneMessage,
} from "./batch";

/** A batch with its summary in words, as the outbox says it now. */
function worded(batch: ReturnType<typeof toBatch>) {
  return "summary" in batch
    ? { draft: batch.draft, what: batchWords(batch.draft, batch.summary) }
    : batch;
}

describe("turning a cart into a batch", () => {
  test("a move sends both places, decimal quantities, and packages sealed", () => {
    const full = {
      ...cart(),
      lines: [
        { itemId: 100, packages: { 1000: "1" }, loose: "2" },
        { itemId: 101, packages: {}, loose: "0.25" },
      ],
    };
    expect(worded(toBatch(full, testCatalogue))).toEqual({
      draft: {
        kind: "move",
        volunteerId: 1,
        fromLocationId: 10,
        toLocationId: 12,
        lines: [
          {
            itemId: 100,
            quantity: "4",
            packageId: 1000,
            packageSize: "4",
            unit: "each",
          },
          { itemId: 100, quantity: "2", unit: "each" },
          { itemId: 101, quantity: "0.25", unit: "m" },
        ],
      },
      what: "Move: 2 items from Hub to Van",
    });
  });

  test("a batch keeps what its words are made from, its places named as they are now, and is worded as it is shown (inventory-tng-ar8)", () => {
    const lines = [{ itemId: 100, packages: {}, loose: "1" }];
    const batch = toBatch(cart({ lines }), testCatalogue);
    if (!("summary" in batch)) throw new Error("the cart is recordable");
    expect(batch.summary).toEqual({ from: "Hub", to: "Van" });
    expect(batchWords(batch.draft, batch.summary)).toBe(
      "Move: 1 item from Hub to Van",
    );
    // The places as named when queued, whatever the catalogue says now.
    const renamed = { ...batch.summary, from: "Old hub" };
    expect(batchWords(batch.draft, renamed)).toBe(
      "Move: 1 item from Old hub to Van",
    );
    speak("pseudo", pseudo);
    const words = batchWords(batch.draft, batch.summary);
    expect(words).toBe(
      say(moveMessage, {
        items: say(itemsMessage, { count: 1 }),
        from: "Hub",
        to: "Van",
      }),
    );
    expect(words).not.toContain("Move");
  });

  test("a batch of more lines than the server takes is held back", () => {
    const lines = Array.from({ length: 251 }, () => ({
      itemId: 101,
      packages: { 1001: "1" },
      loose: "1",
    }));
    // Each item twice: once a spool, once loose.
    const many = cart({
      lines: lines.map((line, number) => ({ ...line, itemId: 101 + number })),
    });
    const items = Array.from({ length: 251 }, (_, number) => ({
      ...cable,
      id: 101 + number,
      name: `Cable ${number}`,
    }));
    expect(saidAsText(toBatch(many, { ...testCatalogue, items }))).toEqual({
      problems: [say(tooMuchForOneMessage)],
    });
  });

  test("a line that can't be counted is named", () => {
    const lines = [{ itemId: 100, packages: {}, loose: "1.5" }];
    expect(saidAsText(toBatch(cart({ lines }), testCatalogue))).toEqual({
      problems: ["[LiteBeam 5AC]: Counted in whole units."],
    });
  });

  test("an opening names its place on both sides; a followed package opens one a line", () => {
    const lines = [
      { itemId: 101, packages: { 1001: "2" }, loose: "" },
      { itemId: 100, packages: { 1000: "3" }, loose: "" },
    ];
    const opened = toBatch(
      cart({ kind: "open", lines, fromId: 10 }),
      testCatalogue,
    );
    expect(worded(opened)).toMatchObject({
      draft: { kind: "open", fromLocationId: 10, toLocationId: 10 },
      what: "Opening: 2 items at Hub",
    });
    const sent = "draft" in opened ? opened.draft.lines : [];
    // The spool is followed: one a line, each with a key of its own.
    expect(sent).toEqual([
      {
        itemId: 101,
        packageId: 1001,
        packageSize: "305",
        quantity: "305",
        openPackageKey: expect.any(String),
        unit: "m",
      },
      {
        itemId: 101,
        packageId: 1001,
        packageSize: "305",
        quantity: "305",
        openPackageKey: expect.any(String),
        unit: "m",
      },
      // The box is not: its radios become loose units.
      {
        itemId: 100,
        packageId: 1000,
        packageSize: "4",
        quantity: "12",
        unit: "each",
      },
    ]);
    expect(sent[0]?.openPackageKey).not.toBe(sent[1]?.openPackageKey);
  });

  test("an opening's keys are made from its cart's, so the same cart is the same batch (inventory-tng-e2d)", () => {
    const lines = [{ itemId: 101, packages: { 1001: "2" }, loose: "" }];
    const keysOf = (batchKey: string) => {
      const opened = toBatch(
        cart({ kind: "open", lines, fromId: 10, batchKey }),
        testCatalogue,
      );
      return "draft" in opened
        ? opened.draft.lines.map((line) => line.openPackageKey)
        : [];
    };
    const key = "0b7c6a51-9a3d-4d39-8f3e-1d1f2c4b5a61";
    const keys = keysOf(key);
    expect(keys).toHaveLength(2);
    expect(keys[0]).toMatch(/^[0-9a-f-]{36}$/);
    expect(keys[0]).not.toBe(keys[1]);
    expect(keysOf(key)).toEqual(keys);
    expect(keysOf("5d2e8f10-3c4b-4a5d-9e6f-7a8b9c0d1e2f")).not.toContain(
      keys[0],
    );
  });

  test("an opening counts only the items it opens", () => {
    const lines = [
      { itemId: 101, packages: { 1001: "1" }, loose: "" },
      { itemId: 100, packages: {}, loose: "" },
    ];
    expect(
      worded(toBatch(cart({ kind: "open", lines, fromId: 10 }), testCatalogue)),
    ).toMatchObject({ what: "Opening: 1 item at Hub" });
  });

  test("taken from an open package: cut loose, or moved whole", () => {
    const key = "11111111-1111-4111-8111-111111111111";
    const other = "22222222-2222-4222-8222-222222222222";
    const lines = [
      {
        itemId: 101,
        packages: {},
        loose: "",
        open: {
          [key]: { amount: "20", whole: false },
          [other]: { amount: "120", whole: true },
        },
      },
    ];
    expect(toBatch(cart({ lines }), testCatalogue)).toMatchObject({
      draft: {
        lines: [
          { itemId: 101, quantity: "20", openPackageKey: key },
          {
            itemId: 101,
            quantity: "120",
            openPackageKey: other,
            whole: true,
          },
        ],
      },
    });
    // At an install nothing moves whole: it is cut.
    const install = toBatch(
      cart({ kind: "install", lines, fromId: 10 }),
      testCatalogue,
    );
    expect("draft" in install && install.draft.lines[1]).toEqual({
      itemId: 101,
      quantity: "120",
      openPackageKey: other,
      unit: "m",
    });
    const receipt = toBatch(cart({ kind: "receipt", lines }), testCatalogue);
    expect(saidAsText(receipt)).toEqual({
      problems: ["[Cat6 cable]: Nothing is taken from an open package here."],
    });
    const bad = [
      {
        itemId: 101,
        packages: {},
        loose: "",
        open: { [key]: { amount: "x", whole: false } },
      },
    ];
    expect(saidAsText(toBatch(cart({ lines: bad }), testCatalogue))).toEqual({
      problems: [
        "[Cat6 cable]: Enter how much from the open package, up to 3 decimals.",
      ],
    });
  });

  test("open packages said used up go with a cut, or alone as a report", () => {
    const key = "11111111-1111-4111-8111-111111111111";
    const line = (amount: string, extra = {}) => [
      {
        itemId: 101,
        packages: {},
        loose: "",
        open: { [key]: { amount, whole: false, usedUp: true, ...extra } },
      },
    ];
    expect(toBatch(cart({ lines: line("120") }), testCatalogue)).toMatchObject({
      draft: {
        kind: "move",
        lines: [{ itemId: 101, quantity: "120", openPackageKey: key }],
        usedUp: [key],
      },
    });
    const alone = toBatch(cart({ lines: line("") }), testCatalogue);
    expect(worded(alone)).toEqual({
      draft: {
        kind: "report",
        volunteerId: 1,
        fromLocationId: 10,
        lines: [],
        usedUp: [key],
      },
      what: "Used up: 1 open package at Hub",
    });
    // A cart of nothing else, on an install with its number: a report
    // still, where it is, asking nothing of the install.
    const install = toBatch(
      cart({
        kind: "install",
        installNumber: "1234",
        toId: null,
        lines: line(""),
      }),
      testCatalogue,
    );
    expect(install).toMatchObject({
      draft: { kind: "report", fromLocationId: 10, usedUp: [key] },
    });
    expect("draft" in install && install.draft.installNumber).toBe(undefined);
    // A move with no To yet: a report needs none.
    const noTo = toBatch(cart({ toId: null, lines: line("") }), testCatalogue);
    expect(noTo).toMatchObject({ draft: { kind: "report" } });
    // With a cut, the words say so.
    expect(
      worded(toBatch(cart({ lines: line("120") }), testCatalogue)),
    ).toMatchObject({
      what: "Move: 1 item from Hub to Van (1 open package said used up)",
    });
  });

  test("what is on an open package now goes with a cut, or alone", () => {
    const key = "11111111-1111-4111-8111-111111111111";
    const line = (taken: Record<string, unknown>) => [
      {
        itemId: 101,
        packages: {},
        loose: "",
        open: { [key]: { amount: "", whole: false, ...taken } },
      },
    ];
    expect(
      worded(
        toBatch(
          cart({ lines: line({ amount: "20", now: "250" }) }),
          testCatalogue,
        ),
      ),
    ).toMatchObject({
      draft: {
        kind: "move",
        lengths: [{ openPackageKey: key, left: "250", unit: "m" }],
      },
      what: "Move: 1 item from Hub to Van (what is on 1 open package said)",
    });
    expect(
      worded(toBatch(cart({ lines: line({ now: "12.5" }) }), testCatalogue)),
    ).toEqual({
      draft: {
        kind: "report",
        volunteerId: 1,
        fromLocationId: 10,
        lines: [],
        lengths: [{ openPackageKey: key, left: "12.5", unit: "m" }],
      },
      what: "What's on it: 1 open package at Hub",
    });
    // With used up too, and the words say both.
    expect(
      worded(
        toBatch(
          cart({ lines: line({ now: "0", usedUp: true }) }),
          testCatalogue,
        ),
      ),
    ).toMatchObject({
      what: "Used up: 1 open package at Hub (what is on 1 open package said)",
    });
    // Its package named as its card shows it, for a refusal to say.
    const offered = [openAt(1, 300_000, { key, packageName: "Spool 305 m" })];
    expect(
      toBatch(cart({ lines: line({ now: "12" }) }), testCatalogue, offered),
    ).toMatchObject({ summary: { boxes: ["Spool 305 m"] } });
    // Blank is no report; not a number is a problem.
    expect(
      saidAsText(toBatch(cart({ lines: line({ now: " " }) }), testCatalogue)),
    ).toEqual({
      problems: [say(addSomethingMessage)],
    });
    // Counted each: whole units only.
    const radioLine = [
      {
        itemId: 100,
        packages: {},
        loose: "",
        open: { [key]: { amount: "", whole: false, now: "2.5" } },
      },
    ];
    expect(
      saidAsText(toBatch(cart({ lines: radioLine }), testCatalogue)),
    ).toEqual({
      problems: [
        "[LiteBeam 5AC]: enter what is on the open package, in whole units, or leave it blank.",
      ],
    });
    expect(
      saidAsText(
        toBatch(cart({ lines: line({ now: "lots" }) }), testCatalogue),
      ),
    ).toEqual({
      problems: [
        "[Cat6 cable]: enter what is on the open package, up to 3 decimals, or leave it blank.",
      ],
    });
    // More than the server takes: said here, not refused with the cut.
    expect(
      saidAsText(
        toBatch(cart({ lines: line({ now: "1000000000" }) }), testCatalogue),
      ),
    ).toEqual({
      problems: ["[Cat6 cable]: That is more than the inventory can count."],
    });
  });

  test("a box with the other decimal separator says the page's, and which", () => {
    // In a page whose boxes take a point (inventory-tng-qnwz).
    const key = "11111111-1111-4111-8111-111111111111";
    const lines = [
      {
        itemId: 101,
        packages: {},
        loose: "1,5",
        open: { [key]: { amount: "", whole: false, now: "1,000" } },
      },
    ];
    const refused = toBatch(cart({ lines }), testCatalogue);
    expect(saidAsText(refused)).toEqual({
      problems: [
        "[Cat6 cable]: Type thousands without a separator: 1000.",
        "[Cat6 cable]: Use “.” for decimals, such as 0.5.",
      ],
    });
    expect(refused).toMatchObject({ refused: ["thousands", "comma"] });
    // Another refusal is not one of these.
    const other = toBatch(
      cart({ lines: [{ itemId: 101, packages: {}, loose: "x" }] }),
      testCatalogue,
    );
    expect(other).toHaveProperty("problems");
    expect(other).not.toHaveProperty("refused");
  });

  test("what is taken from an open package no longer offered is not sent", () => {
    const offeredKey = "11111111-1111-4111-8111-111111111111";
    const gone = "22222222-2222-4222-8222-222222222222";
    const lines = [
      {
        itemId: 101,
        packages: {},
        loose: "",
        open: {
          [offeredKey]: { amount: "5", whole: false },
          [gone]: { amount: "20", whole: false },
        },
      },
    ];
    const here = openAt(5, 120_000, { key: offeredKey });
    // Offered elsewhere is not offered here.
    const elsewhere = { ...here, key: gone, locationId: 12 };
    const batch = toBatch(cart({ lines }), testCatalogue, [here, elsewhere]);
    expect("draft" in batch && batch.draft.lines).toEqual([
      { itemId: 101, quantity: "5", openPackageKey: offeredKey, unit: "m" },
    ]);
    // A receipt shows no open package, so takes from none typed before.
    const receipt = toBatch(
      cart({
        kind: "receipt",
        lines: lines.map((line) => ({ ...line, loose: "2" })),
      }),
      testCatalogue,
      [here],
    );
    expect("draft" in receipt && receipt.draft.lines).toEqual([
      { itemId: 101, quantity: "2", unit: "m" },
    ]);
    // A cut of all it shows says it is used up, unless the volunteer
    // said not.
    const line = { itemId: 101, packages: {}, loose: "" };
    const all = [
      { ...line, open: { [offeredKey]: { amount: "120", whole: false } } },
    ];
    expect(toBatch(cart({ lines: all }), testCatalogue, [here])).toMatchObject({
      draft: { usedUp: [offeredKey] },
    });
    const kept = [
      {
        ...line,
        open: { [offeredKey]: { amount: "120", whole: false, usedUp: false } },
      },
    ];
    const notSaid = toBatch(cart({ lines: kept }), testCatalogue, [here]);
    expect("draft" in notSaid && notSaid.draft.usedUp).toBe(undefined);
  });

  test("an opening opens whole packages only", () => {
    const lines = [{ itemId: 101, packages: { 1001: "1" }, loose: "3" }];
    expect(
      saidAsText(
        toBatch(cart({ kind: "open", lines, fromId: 10 }), testCatalogue),
      ),
    ).toEqual({
      problems: ["[Cat6 cable]: Open whole packages: leave loose empty."],
    });
  });

  test("packages alone send no loose line", () => {
    const lines = [{ itemId: 101, packages: { 1001: "2" }, loose: "" }];
    expect(toBatch(cart({ lines }), testCatalogue)).toMatchObject({
      draft: {
        lines: [
          {
            itemId: 101,
            quantity: "610",
            packageId: 1001,
            packageSize: "305",
          },
        ],
      },
    });
  });

  test("a receipt has only a to; an install only a from, and its number", () => {
    const lines = [{ itemId: 100, packages: {}, loose: "1" }];
    const receipt = toBatch(cart({ kind: "receipt", lines }), testCatalogue);
    expect(worded(receipt)).toMatchObject({ what: "Receipt: 1 item to Van" });
    expect("draft" in receipt && receipt.draft.fromLocationId).toBe(undefined);
    const install = toBatch(
      cart({ kind: "install", installNumber: " 4242 ", lines, fromId: 11 }),
      testCatalogue,
    );
    expect(worded(install)).toMatchObject({
      draft: { fromLocationId: 11, installNumber: 4242 },
      what: "Install: 1 item from Hub › Shelf A for install 4242",
    });
    expect("draft" in install && install.draft.toLocationId).toBe(undefined);
  });

  test("an install number in another script's digits is sent as 0-9", () => {
    const lines = [{ itemId: 100, packages: {}, loose: "1" }];
    const install = toBatch(
      cart({ kind: "install", installNumber: "٤٢٤٢", lines, fromId: 11 }),
      testCatalogue,
    );
    expect(worded(install)).toMatchObject({
      draft: { installNumber: 4242 },
    });
  });

  test("a retired item can be taken but not received", () => {
    const retired = {
      ...testCatalogue,
      items: testCatalogue.items.map((item) =>
        item.id === 100 ? { ...item, retired: true } : item,
      ),
    };
    const lines = [{ itemId: 100, packages: {}, loose: "1" }];
    expect(
      saidAsText(toBatch(cart({ kind: "receipt", lines }), retired)),
    ).toEqual({
      problems: [
        "[LiteBeam 5AC]: retired: taking only, so it can't be received.",
      ],
    });
    expect(worded(toBatch(cart({ lines }), retired))).toMatchObject({
      what: "Move: 1 item from Hub to Van",
    });
  });

  test("a retired package's sealed stock can be taken but not received", () => {
    const retired = {
      ...testCatalogue,
      items: testCatalogue.items.map((item) =>
        item.id === 100
          ? {
              ...item,
              packages: item.packages.map((pack) => ({
                ...pack,
                retired: true,
              })),
            }
          : item,
      ),
    };
    const boxed = [{ itemId: 100, packages: { 1000: "1" }, loose: "" }];
    expect(
      saidAsText(toBatch(cart({ kind: "receipt", lines: boxed }), retired)),
    ).toEqual({
      problems: [
        "[LiteBeam 5AC], [Box]: retired: taking only, so it can't be received.",
      ],
    });
    // A count that isn't one is said as such, not as retired.
    const unreadable = [{ itemId: 100, packages: { 1000: "x" }, loose: "" }];
    expect(
      saidAsText(
        toBatch(cart({ kind: "receipt", lines: unreadable }), retired),
      ),
    ).toEqual({ problems: ["[LiteBeam 5AC]: Count whole packages: [Box]."] });
    // And what else is wrong with the line, at once.
    const typo = [{ itemId: 100, packages: { 1000: "1" }, loose: "x" }];
    expect(
      saidAsText(toBatch(cart({ kind: "receipt", lines: typo }), retired)),
    ).toEqual({
      problems: [
        "[LiteBeam 5AC], [Box]: retired: taking only, so it can't be received.",
        "[LiteBeam 5AC]: Enter the loose amount in each, up to 3 decimals.",
      ],
    });
    expect(toBatch(cart({ lines: boxed }), retired)).toMatchObject({
      draft: {
        lines: [
          { itemId: 100, quantity: "4", packageId: 1000, packageSize: "4" },
        ],
      },
    });
    // Loose units of its item are received as ever.
    const loose = [{ itemId: 100, packages: {}, loose: "2" }];
    expect(
      worded(toBatch(cart({ kind: "receipt", lines: loose }), retired)),
    ).toMatchObject({ what: "Receipt: 1 item to Van" });
  });

  test("lines with nothing in them are left out", () => {
    const lines = [
      { itemId: 100, packages: {}, loose: "1" },
      { itemId: 101, packages: { 1001: "" }, loose: "" },
    ];
    const batch = toBatch(cart({ lines }), testCatalogue);
    expect("draft" in batch && batch.draft.lines).toEqual([
      { itemId: 100, quantity: "1", unit: "each" },
    ]);
  });

  test("each line says the unit its amounts were typed in, else the one shown now (inventory-tng-57u8)", () => {
    const lines = [
      { itemId: 101, packages: { 1001: "1" }, loose: "50", unit: "m" },
      { itemId: 100, packages: {}, loose: "2" },
    ];
    const batch = toBatch(cart({ lines }), testCatalogue);
    expect(
      "draft" in batch && batch.draft.lines.map(({ unit }) => unit),
    ).toEqual(["m", "m", "each"]);
  });

  test("a line typed in a unit the item is no longer counted in is not saved until typed again (inventory-tng-h7ua)", () => {
    const inFeet = {
      ...testCatalogue,
      items: [radio, { ...cable, unit: "ft" }],
    };
    const typed = cart({
      lines: [
        { itemId: 101, packages: { 1001: "1" }, loose: "50", unit: "m" },
        { itemId: 100, packages: {}, loose: "2", unit: "each" },
      ],
    });
    // Not the rest without it: that would record less than was moved.
    expect(saidAsText(toBatch(typed, inFeet))).toEqual({
      problems: [
        say(enterAgainInMessage, { name: `[${cable.name}]`, unit: "ft" }),
      ],
    });
    const inMetres = {
      ...testCatalogue,
      items: [{ ...radio, unit: "m" }, cable],
    };
    expect(saidAsText(toBatch(typed, inMetres))).toEqual({
      problems: [
        say(enterAgainInMessage, { name: `[${radio.name}]`, unit: "m" }),
      ],
    });
    // Typed again, in the new unit, it is saved in it.
    const again = cart({
      lines: [{ itemId: 101, packages: {}, loose: "40", unit: "ft" }],
    });
    expect(toBatch(again, inFeet)).toMatchObject({
      draft: { lines: [{ itemId: 101, quantity: "40", unit: "ft" }] },
    });
  });

  test("what is said on an open package says the unit it was typed in, else the one shown now (inventory-tng-fs50)", () => {
    const key = "11111111-1111-4111-8111-111111111111";
    const said = (unit?: string) =>
      cart({
        lines: [
          {
            itemId: 101,
            packages: {},
            loose: "",
            open: { [key]: { amount: "", whole: false, now: "50" } },
            ...(unit === undefined ? {} : { unit }),
          },
        ],
      });
    const lengths = (batch: ReturnType<typeof toBatch>) =>
      "draft" in batch ? batch.draft.lengths : undefined;
    expect(lengths(toBatch(said("m"), testCatalogue))).toEqual([
      { openPackageKey: key, left: "50", unit: "m" },
    ]);
    const inFeet = {
      ...testCatalogue,
      items: [radio, { ...cable, unit: "ft" }],
    };
    expect(lengths(toBatch(said(), inFeet))).toEqual([
      { openPackageKey: key, left: "50", unit: "ft" },
    ]);
    // Of an item the catalogue no longer has, there is no unit to say:
    // only that it is gone.
    const gone = { ...testCatalogue, items: [radio] };
    expect(saidAsText(toBatch(said("m"), gone))).toEqual({
      problems: [say(itemGoneMessage)],
    });
  });

  test("says everything still to do", () => {
    const empty = cart({ volunteerId: null, fromId: null, toId: null });
    expect(saidAsText(toBatch(empty, testCatalogue))).toEqual({
      problems: [
        say(pickYourNameMessage),
        say(pickFromMessage),
        say(pickToMessage),
      ],
    });
    expect(saidAsText(toBatch(cart(), testCatalogue))).toEqual({
      problems: [say(addSomethingMessage)],
    });
    const same = cart({
      toId: 10,
      lines: [{ itemId: 100, packages: {}, loose: "1" }],
    });
    expect(saidAsText(toBatch(same, testCatalogue))).toEqual({
      problems: [say(samePlaceMessage)],
    });
    const bad = cart({
      kind: "install",
      installNumber: "12a",
      lines: [{ itemId: 999, packages: {}, loose: "1" }],
    });
    expect(saidAsText(toBatch(bad, testCatalogue))).toEqual({
      problems: [say(installDigitsMessage), say(itemGoneMessage)],
    });
  });
});

describe("what has changed since the cart was filled", () => {
  test("a retired name or place counts as none picked", () => {
    const lines = [{ itemId: 100, packages: {}, loose: "1" }];
    expect(
      saidAsText(
        toBatch(cart({ volunteerId: 99, toId: 98, lines }), testCatalogue),
      ),
    ).toEqual({
      problems: [say(pickYourNameMessage), say(pickToMessage)],
    });
  });
});

describe("the server's limits", () => {
  const lines = [{ itemId: 100, packages: {}, loose: "1" }];
  test.each(["0", "2147483648"])(
    "install number %s is out of range",
    (number) => {
      const install = cart({ kind: "install", installNumber: number, lines });
      expect(saidAsText(toBatch(install, testCatalogue))).toEqual({
        problems: [say(installRangeMessage)],
      });
    },
  );

  test("a quantity too big to count is caught before saving", () => {
    const huge = cart({
      lines: [{ itemId: 101, packages: {}, loose: "1000000000" }],
    });
    expect(saidAsText(toBatch(huge, testCatalogue))).toEqual({
      problems: ["[Cat6 cable]: That is more than the inventory can count."],
    });
  });
});
