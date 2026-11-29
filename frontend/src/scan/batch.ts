/** The cart as a batch to record, or what is still to do, and a batch in words. */
import { msg } from "@lingui/core/macro";
import { v4 as uuid, v5 as uuidFrom } from "uuid";
import { countedWhole, wholeEnough } from "../amount-rules";
import { INSTALL_NUMBER_MAX, LINES_MAX } from "../api/limits";
import { say, sayParts } from "../shared/i18n";
import type { Draft, Summary } from "../shared/outbox";
import type { Said } from "../shared/outbox-notes";
import {
  AMOUNT_DIGITS,
  AMOUNT_PLACES,
  count,
  decimal,
  type OtherSeparator,
  otherSeparator,
  readBox,
} from "../shared/quantity";
import {
  type Cart,
  type Catalogue,
  type Item,
  itemSaysMessage,
  type Packs,
  quantityOf,
  reconcile,
  resized,
  separatorWords,
  sidesByKind,
  takesFromOpen,
  unitChanged,
} from "./cart";
import { type Offered, takingOffered, usedUpOf } from "./offered";
import { indexOf } from "./search";

/** The server's limits are checked here too (api/limits.ts), so a batch
 * it would refuse is never queued and the cart is kept to fix it. This one
 * is not in its schema, so it is written again: in thousandths, one more
 * than numeric(12,3) holds (backend core/db/quantities.py QUANTITY_MAX). */
const AMOUNT_MAX = 10 ** AMOUNT_DIGITS;

/** Why a cart cannot be recorded yet (toBatch). Those of a line start
 * with its item's name. */
export const anItemMessage = msg`An item`;
export const openNowWholeMessage = msg`{name}: enter what is on the open package, in whole units, or leave it blank.`;
export const openNowDecimalsMessage = msg`{name}: enter what is on the open package, up to {places} decimals, or leave it blank.`;
export const tooMuchMessage = msg`{name}: That is more than the inventory can count.`;
export const pickYourNameMessage = msg`Pick your name.`;
export const pickFromMessage = msg`Pick where it comes from.`;
export const pickToMessage = msg`Pick where it goes.`;
export const samePlaceMessage = msg`From and to must be different places.`;
export const installDigitsMessage = msg`An install number is digits only.`;
export const installRangeMessage = msg`That install number is out of range.`;
export const itemGoneMessage = msg`An item in the cart is no longer in the catalogue. Remove it.`;
export const retiredNotReceivedMessage = msg`{name}: retired: taking only, so it can't be received.`;
export const packageRetiredNotReceivedMessage = msg`{name}, {package}: retired: taking only, so it can't be received.`;
export const enterTheCountMessage = msg`{name}: enter the count`;
export const enterAgainInMessage = msg`{name}: enter the amount again in {unit}`;
export const nothingFromOpenMessage = msg`{name}: Nothing is taken from an open package here.`;
export const openWholeMessage = msg`{name}: Open whole packages: leave loose empty.`;
export const addSomethingMessage = msg`Add something to the cart.`;
export const tooMuchForOneMessage = msg`That is too much for one batch: record some, then the rest.`;

/** A batch in words, for the outbox, by what it is (batchWords). */
export const itemsMessage = msg({
  message: "{count, plural, one {# item} other {# items}}",
});
export const openPackagesMessage = msg({
  message: "{count, plural, one {# open package} other {# open packages}}",
});
export const moveMessage = msg({
  comment:
    "{from} and {to} are places of any kind, such as a store, a shelf, a bin or a volunteer's home.",
  message: "Move: {items} from {from} to {to}",
});
export const receiptMessage = msg({
  comment:
    "{to} is a place of any kind, such as a store, a shelf, a bin or a volunteer's home.",
  message: "Receipt: {items} to {to}",
});
export const installMessage = msg({
  comment:
    "{from} is a place of any kind, such as a store, a shelf, a bin or a volunteer's home.",
  message: "Install: {items} from {from}",
});
export const installNumberedMessage = msg({
  comment:
    "{from} is a place of any kind, such as a store, a shelf, a bin or a volunteer's home.",
  message: "Install: {items} from {from} for install {number}",
});
export const openingMessage = msg({
  comment:
    "{from} is a place of any kind, such as a store, a shelf, a bin or a volunteer's home.",
  message: "Opening: {items} at {from}",
});
export const reportMessage = msg({
  comment:
    "{from} is a place of any kind, such as a store, a shelf, a bin or a volunteer's home.",
  message: "Used up: {packages} at {from}",
});
export const lengthsMessage = msg({
  comment:
    "{from} is a place of any kind, such as a store, a shelf, a bin or a volunteer's home.",
  message: "What's on it: {packages} at {from}",
});
/** After a batch that takes from open packages, and says of some. */
export const saidUsedUpMessage = msg`({packages} said used up)`;
export const saidLengthsMessage = msg`(what is on {packages} said)`;

/** The cart as the batch endpoint takes it, less the key the outbox adds,
 * and its places' names for its summary (outbox.Summary). */
export type Batch = { draft: Draft; summary: Summary };

/**
 * The cart as a batch (Batch), or what still needs doing before it can be
 * saved.
 */
export function toBatch(
  filled: Cart,
  catalogue: Catalogue,
  all?: readonly Offered[],
): Batch | { problems: Said[]; refused?: OtherSeparator[] } {
  const reconciled = reconcile(filled, catalogue);
  // Only what the page offers to take from, where it comes from, and
  // nothing where its kind shows no open package (CartForm).
  const here = new Map(
    (takesFromOpen(reconciled.kind) ? (all ?? []) : [])
      .filter((each) => each.locationId === reconciled.fromId)
      .map((each) => [each.key, each]),
  );
  // What is typed for an open package no longer offered is left out.
  const cart =
    all === undefined
      ? reconciled
      : {
          ...reconciled,
          lines: reconciled.lines.map((line) => takingOffered(line, here)),
        };
  const index = indexOf(catalogue);
  // Open packages said to be used up: with what is taken, or alone, when
  // nothing else is in the cart: a report, at the From place.
  const usedUp = cart.lines.flatMap((line) =>
    Object.entries(line.open ?? {}).flatMap(([key, taken]) => {
      const open = here.get(key);
      const said = open === undefined ? taken.usedUp : usedUpOf(open, taken);
      return said ? [key] : [];
    }),
  );
  // What is really on open packages, said: with what is taken, or alone.
  const lengths: NonNullable<Draft["lengths"]> = [];
  // Their packages' names, as the cards show them (outbox.Summary.boxes).
  const boxes: (string | null)[] = [];
  // Each problem with the names in it quoted, as no number of a name is a
  // count the page wrote (outbox-notes.Said).
  const problems: Said[] = [];
  // Boxes refused for the other decimal separator than the page's, for
  // the page to count (CartForm).
  const refused: OtherSeparator[] = [];
  for (const line of cart.lines) {
    const item = index.items.get(line.itemId);
    const named =
      item === undefined ? say(anItemMessage) : { quoted: item.name };
    const each = item !== undefined && countedWhole(item.unit);
    for (const [key, { now }] of Object.entries(line.open ?? {})) {
      if (now === undefined || now.trim() === "") {
        continue;
      }
      const left = readBox(now);
      const other = left === null ? otherSeparator(now) : null;
      if (other !== null) {
        refused.push(other);
        problems.push(
          sayParts(itemSaysMessage, {
            name: named,
            what: separatorWords(other),
          }),
        );
      } else if (
        left === null ||
        (item !== undefined && !wholeEnough(item.unit, left))
      ) {
        problems.push(
          sayParts(each ? openNowWholeMessage : openNowDecimalsMessage, {
            name: named,
            places: AMOUNT_PLACES,
          }),
        );
      } else if (left >= AMOUNT_MAX) {
        problems.push(sayParts(tooMuchMessage, { name: named }));
      } else if (item !== undefined) {
        // In the unit it was typed in, as its line's amounts are: one
        // counted in another since is refused (inventory-tng-fs50).
        lengths.push({
          openPackageKey: key,
          left: decimal(left),
          unit: line.unit ?? item.unit,
        });
        boxes.push(here.get(key)?.packageName ?? null);
      }
    }
  }
  const reporting =
    (usedUp.length > 0 || lengths.length > 0) &&
    cart.lines.every((line) => {
      const item = index.items.get(line.itemId);
      const quantity = item && quantityOf(line, item);
      return (
        quantity !== undefined && "amount" in quantity && quantity.amount === 0
      );
    });
  const kind: Draft["kind"] = reporting ? "report" : cart.kind;
  const sides = reporting ? { from: true, to: false } : sidesByKind[cart.kind];
  const fromId = sides.from ? cart.fromId : null;
  const toId = sides.to ? cart.toId : null;
  if (cart.volunteerId === null) {
    problems.push([say(pickYourNameMessage)]);
  }
  if (sides.from && fromId === null) {
    problems.push([say(pickFromMessage)]);
  }
  if (sides.to && toId === null) {
    problems.push([say(pickToMessage)]);
  }
  if (fromId !== null && fromId === toId) {
    problems.push([say(samePlaceMessage)]);
  }
  const installNumber = kind === "install" ? cart.installNumber.trim() : "";
  const install = count(installNumber);
  if (install === null) {
    problems.push([say(installDigitsMessage)]);
  } else if (
    installNumber !== "" &&
    (install < 1 || install > INSTALL_NUMBER_MAX)
  ) {
    problems.push([say(installRangeMessage)]);
  }
  const lines: Draft["lines"] = [];
  for (const line of cart.lines) {
    const item = index.items.get(line.itemId);
    if (item === undefined) {
      problems.push([say(itemGoneMessage)]);
      continue;
    }
    const name = { quoted: item.name };
    if (item.retired && cart.kind === "receipt") {
      problems.push(sayParts(retiredNotReceivedMessage, { name }));
      continue;
    }
    if (cart.kind === "receipt") {
      for (const pack of item.packages) {
        if (pack.retired && (count(line.packages[pack.id] ?? "") ?? 0) > 0) {
          problems.push(
            sayParts(packageRetiredNotReceivedMessage, {
              name,
              package: { quoted: pack.name },
            }),
          );
        }
      }
    }
    // Cleared as resized (reconcile), it is to be counted again, not
    // left out: saving the rest would record less than was moved.
    if (item.packages.some((pack) => resized(line, pack))) {
      problems.push(sayParts(enterTheCountMessage, { name }));
      continue;
    }
    // Cleared as typed in another unit (reconcile): typed again in this
    // one, never saved in the old (Ali, 2026-11-23, inventory-tng-h7ua).
    if (unitChanged(line, item)) {
      problems.push(sayParts(enterAgainInMessage, { name, unit: item.unit }));
      continue;
    }
    const quantity = quantityOf(line, item);
    // Each of its lines says the unit it was typed in (cart.sized): one
    // counted in another since is refused, for the volunteer to count again
    // (Ali, 2026-11-23, inventory-tng-57u8).
    const unit = line.unit ?? item.unit;
    if ("problem" in quantity) {
      problems.push(
        sayParts(itemSaysMessage, { name, what: quantity.problem }),
      );
      if (quantity.refused !== undefined) {
        refused.push(quantity.refused);
      }
    } else if (quantity.amount >= AMOUNT_MAX) {
      problems.push(sayParts(tooMuchMessage, { name }));
    } else if (
      (cart.kind === "open" || cart.kind === "receipt") &&
      quantity.taken.size > 0
    ) {
      problems.push(sayParts(nothingFromOpenMessage, { name }));
    } else if (cart.kind === "open" && quantity.loose > 0) {
      problems.push(sayParts(openWholeMessage, { name }));
    } else if (cart.kind === "open" && quantity.amount > 0) {
      lines.push(...openings(item, unit, quantity.sealed, cart.batchKey));
    } else if (quantity.amount > 0) {
      // Each package counted on a line of its own, sealed, so stock keeps
      // them sealed where they arrive (docs/decisions/0020); then loose.
      for (const [packageId, { count, size }] of quantity.sealed) {
        lines.push(packageLine(item.id, unit, packageId, size, count * size));
      }
      if (quantity.loose > 0) {
        lines.push({
          itemId: item.id,
          quantity: decimal(quantity.loose),
          unit,
        });
      }
      // From an open package: cut loose, or, moving it, all of it whole.
      for (const [key, { amount, whole }] of quantity.taken) {
        lines.push({
          itemId: item.id,
          quantity: decimal(amount),
          openPackageKey: key,
          ...(whole && cart.kind === "move" ? { whole: true } : {}),
          unit,
        });
      }
    }
  }
  if (
    lines.length + usedUp.length + lengths.length === 0 &&
    problems.length === 0
  ) {
    problems.push([say(addSomethingMessage)]);
  }
  if (lines.length > LINES_MAX) {
    problems.push([say(tooMuchForOneMessage)]);
  }
  // The volunteer check again only narrows the type; it was reported above.
  if (problems.length > 0 || cart.volunteerId === null) {
    return refused.length > 0 ? { problems, refused } : { problems };
  }
  const draft: Draft = { kind, volunteerId: cart.volunteerId, lines };
  if (cart.changedFrom !== undefined) {
    draft.changedFrom = cart.changedFrom;
  }
  if (usedUp.length > 0) {
    draft.usedUp = usedUp;
  }
  if (lengths.length > 0) {
    draft.lengths = lengths;
  }
  if (fromId !== null) {
    draft.fromLocationId = fromId;
    if (kind === "open") {
      draft.toLocationId = fromId;
    }
  }
  if (toId !== null) {
    draft.toLocationId = toId;
  }
  // null was refused above; a blank install number reads as 0, so none.
  if (install !== null && install > 0) {
    draft.installNumber = install;
  }
  // Each kind names the places its batch must have (problems above).
  const place = (placeId: number | null) =>
    placeId === null ? null : String(index.places.get(placeId));
  const summary: Summary = { from: place(fromId), to: place(toId) };
  if (boxes.length > 0) {
    summary.boxes = boxes;
  }
  return { draft, summary };
}

/**
 * A batch's summary in words, in the language spoken now: its kind,
 * counts and install number from `body`, its items counted by its lines'
 * (one cart line each), its places as `summary` kept them (outbox.Summary).
 */
export function batchWords(
  body: Pick<Draft, "kind" | "installNumber" | "lines" | "usedUp" | "lengths">,
  summary: Summary,
): string {
  const usedUp = body.usedUp?.length ?? 0;
  const lengths = body.lengths?.length ?? 0;
  const packages = say(openPackagesMessage, { count: usedUp });
  const measured = say(openPackagesMessage, { count: lengths });
  const reporting = body.kind === "report";
  // A report of lengths alone says so; one of used up, as ever.
  const lengthsOnly = reporting && usedUp === 0;
  const number = body.installNumber ?? null;
  const named = {
    items: say(itemsMessage, {
      count: new Set(body.lines.map((line) => line.itemId)).size,
    }),
    packages: lengthsOnly ? measured : packages,
    from: summary.from ?? "",
    to: summary.to ?? "",
    number: number === null ? "" : String(number),
  };
  const head = lengthsOnly
    ? lengthsMessage
    : body.kind === "install" && number !== null
      ? installNumberedMessage
      : {
          move: moveMessage,
          receipt: receiptMessage,
          install: installMessage,
          open: openingMessage,
          report: reportMessage,
        }[body.kind];
  const words = [say(head, named)];
  if (usedUp > 0 && !reporting) {
    words.push(say(saidUsedUpMessage, { packages }));
  }
  if (lengths > 0 && !lengthsOnly) {
    words.push(say(saidLengthsMessage, { packages: measured }));
  }
  return words.join(" ");
}

/**
 * An opening's lines (docs/decisions/0020): a package its item follows
 * once opened becomes an open package, one a line, under a key made here,
 * so a later batch in the outbox can name it before the server has seen
 * it; others become loose units, one line of all of them. Each key is made
 * from the cart's (`batchKey`), as the server makes those of a line sent
 * without one (scan/batch.py, _opening_keys), so the same cart recorded
 * again, by any tab, is the same batch, which the server takes once.
 */
function openings(
  item: Item,
  unit: string,
  sealed: Map<number, Packs>,
  batchKey: string | undefined,
): Draft["lines"] {
  const followed = new Set(
    item.packages.filter((pack) => pack.trackOpened).map((pack) => pack.id),
  );
  return [...sealed].flatMap(([packageId, { count, size }]) =>
    followed.has(packageId)
      ? Array.from({ length: count }, (_, each) => ({
          ...packageLine(item.id, unit, packageId, size, size),
          openPackageKey:
            batchKey === undefined
              ? uuid()
              : uuidFrom(`open ${item.id} ${packageId} ${each}`, batchKey),
        }))
      : [packageLine(item.id, unit, packageId, size, count * size)],
  );
}

/** A batch's line of sealed packages. The generated types leave its size
 * optional, as OpenAPI cannot say it is required with packageId, which the
 * server's Line does: this type says so, for each line packageLine builds,
 * as every package line here is. */
type PackageLine = Draft["lines"][number] & {
  packageId: number;
  packageSize: string;
};

/** `amount` of the package `packageId`, in thousandths of `unit`, the
 * item's as typed, with the size it was counted in: one resized since is refused, not
 * recounted. */
function packageLine(
  itemId: number,
  unit: string,
  packageId: number,
  size: number,
  amount: number,
): PackageLine {
  return {
    itemId: itemId,
    quantity: decimal(amount),
    packageId: packageId,
    packageSize: decimal(size),
    unit,
  };
}
