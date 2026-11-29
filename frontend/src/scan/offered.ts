/** Open packages offered to a cart, and what a cut leaves on one. */

import { isShortEnd } from "../amount-rules";
import { readBox, sent, thousandths } from "../shared/quantity";
import type { Catalogue, Line } from "./cart";
import { indexOf } from "./search";
import { type Pending, refusedAsCounted } from "./unseen-batches";

export type OpenPackage = Catalogue["openPackages"][number];
/** An open package a cart can take from, as it will be once the batches
 * waiting are saved: where it is, and what is left on it, in thousandths. */
export type Offered = Omit<OpenPackage, "left"> & { left: number };

/**
 * The open packages carts can take from: the catalogue's, and those opened
 * in `pending` (unseen), under the keys this page made, so they can be
 * taken from before the server has seen them; each as those batches leave
 * it, cut from or moved whole (docs/decisions/0020). Worked out once for
 * every line of a cart (offeredAt).
 */
export function offered(
  catalogue: Catalogue,
  pending: readonly Pending[],
): Offered[] {
  const byKey = new Map<string, Offered>(
    catalogue.openPackages.map((each) => [
      each.key,
      { ...each, left: sent(each.left) },
    ]),
  );
  const known = new Set(byKey.keys());
  const { items } = indexOf(catalogue);
  for (const { body: draft, queuedAt } of pending) {
    // Said to be used up: offered no more.
    for (const key of draft.usedUp ?? []) {
      byKey.delete(key);
    }
    for (const line of draft.lines) {
      const key = line.openPackageKey;
      // As stored, which another build may have written: one unreadable is
      // skipped, as sealedCounts does.
      const amount = thousandths(String(line.quantity));
      if (key == null || amount === null) {
        continue;
      }
      if (draft.kind === "open") {
        if (known.has(key)) {
          continue;
        }
        // A retired package is missing once the catalogue says none is
        // sealed: named once saved, from the catalogue's open package.
        const item = items.get(line.itemId);
        const pack = item?.packages.find((each) => each.id === line.packageId);
        // One the server refuses opens none, so is never offered: one in no
        // size whatever the catalogue holds.
        const refused =
          pack === undefined
            ? line.packageSize == null
            : refusedAsCounted(line, sent(pack.size), item?.unit ?? "");
        if (!refused) {
          byKey.set(key, {
            id: 0,
            key,
            itemId: line.itemId,
            packageId: line.packageId ?? 0,
            packageName: pack?.name ?? "package",
            locationId: draft.fromLocationId ?? 0,
            openedAt: new Date(queuedAt).toISOString(),
            left: amount,
            shortBelow: pack?.shortBelow ?? null,
          });
        }
        continue;
      }
      const open = byKey.get(key);
      const to = line.whole ? draft.toLocationId : undefined;
      if (open === undefined) {
        continue;
      }
      if (to == null) {
        open.left -= amount;
      } else {
        open.locationId = to;
      }
    }
  }
  return [...byKey.values()];
}

/** offered's open packages of an item at a place: usable ones fewest left
 * first, ties by id, as the stock page lists them
 * (open_packages/forms.fewest_left_first), then short ends (isShortEnd), which
 * the stock page shows on a line of their own, the same way, then those
 * showing nothing, or less (docs/decisions/0020). One opened on this
 * phone that the catalogue does not show yet has no id here (0), so it
 * follows those that have one, in the order it was opened. By what is on
 * each now, never after a cut being typed. */
export function offeredAt(
  all: readonly Offered[],
  itemId: number,
  placeId: number | null,
): Offered[] {
  const group = (each: Offered) =>
    each.left <= 0 ? 2 : Number(isShortEnd(each.left, each.shortBelow));
  const unsaved = (each: Offered) => Number(each.id === 0);
  return all
    .filter((each) => each.itemId === itemId && each.locationId === placeId)
    .sort(
      (a, b) =>
        group(a) - group(b) ||
        a.left - b.left ||
        unsaved(a) - unsaved(b) ||
        a.id - b.id,
    );
}

/** `line` taking only from the open packages offered, by key: what was
 * typed for one reported, closed or moved elsewhere since has no field on
 * the page, so is left out of what the line comes to and of what is saved
 * (toBatch); the cart keeps it, read again if that one is offered again. */
export function takingOffered(
  line: Line,
  offered: { has: (key: string) => boolean },
): Line {
  return {
    ...line,
    open: Object.fromEntries(
      Object.entries(line.open ?? {}).filter(([key]) => offered.has(key)),
    ),
  };
}

/** Why a cut leaves nothing usable on an open package. */
export type Ending = "short" | "used" | "over";

/** What a cut of `amount` (thousandths) leaves on an open package, and
 * why nothing usable would be left then, if so: less than nothing, none,
 * or less than its too-short-to-use length (amount-rules.ts, isShortEnd). */
export function afterCut(
  open: Pick<Offered, "left" | "shortBelow">,
  amount: number,
): { after: number; ending: Ending | null } {
  const after = open.left - amount;
  if (after < 0) {
    return { after, ending: "over" };
  }
  if (after === 0) {
    return { after, ending: "used" };
  }
  return {
    after,
    ending: isShortEnd(after, open.shortBelow) ? "short" : null,
  };
}

export type Taken = NonNullable<Line["open"]>[string];

/** The cut typed on an open package, as afterCut sees it; null for none:
 * blank, nothing, not yet a number, or all of it moved whole. */
export function cutOf(
  open: Pick<Offered, "left" | "shortBelow">,
  taken: Taken,
): ReturnType<typeof afterCut> | null {
  const typed = readBox(taken.amount);
  return taken.whole || typed === null || typed === 0
    ? null
    : afterCut(open, typed);
}

/** Whether an open package is said to be used up: as the volunteer said,
 * else when the cut leaves nothing usable on it (Ali, 2026-11-12). */
export function usedUpOf(
  open: Pick<Offered, "left" | "shortBelow">,
  taken: Taken,
): boolean {
  return taken.usedUp ?? cutOf(open, taken)?.ending != null;
}
