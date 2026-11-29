/** What older builds left on this browser, listed to add to the cart or discard. */
import type { MessageDescriptor } from "@lingui/core";
import { msg } from "@lingui/core/macro";
import { useSignal } from "@preact/signals";
import type { RefObject } from "preact";
import { useMemo } from "preact/hooks";
import { say } from "../shared/i18n";
import { makeChangesMessage } from "../shared/outbox-notes";
import { type Event as Reported, telemetry } from "../shared/telemetry";
import { type Catalogue, type Kind, kindWords } from "./cart";
import {
  AlertWords,
  addToCartMessage,
  ConfirmDiscard,
  discardMessage,
  keyedByWords,
  NoteSaid,
  RULED_LIST,
} from "./Notes";
import {
  type Older,
  type OlderStore,
  type Outcome,
  olderId,
} from "./older-builds";
import { toCart, withRetired } from "./older-to-cart";
import { indexOf } from "./search";
import { useSettledList } from "./settling-hooks";

/** An older build's cart, filled for each kind (olderKind). */
const cartKindWords: Record<Kind, MessageDescriptor> = {
  move: msg`A cart: moving stock`,
  receipt: msg`A cart: receiving stock`,
  install: msg`A cart: taking it to an install`,
  open: msg`A cart: opening packages`,
};

export const checkedOutMessage = msg`Checked out items. Add to cart or discard before sending`;
export const retiredItemMessage = msg`Item retired`;
export const cannotAddMessage = msg`Cannot Add to Cart`;
export const sayingWhatIsOnMessage = msg`Saying what is on open packages`;
export const somethingMessage = msg`Something`;
export const aCartSomethingMessage = msg`A cart: something`;
/** Where an older build's save was for, clause by clause (olderWhere):
 * each clause is whole, so a translator words it alone, and they follow
 * in this order, joined by spaces, rather than as a message for each of
 * the 20 ways they combine. */
export const atPlaceMessage = msg({
  comment:
    "A clause of where a save was for; clauses that apply follow in this order, joined by spaces: at or from, to, for install. {place} is a place of any kind, such as a store, a shelf, a bin or a volunteer's home.",
  message: "at {place}",
});
export const fromPlaceMessage = msg({
  comment:
    "A clause of where a save was for; clauses that apply follow in this order, joined by spaces: at or from, to, for install. {place} is a place of any kind, such as a store, a shelf, a bin or a volunteer's home.",
  message: "from {place}",
});
export const toPlaceMessage = msg({
  comment:
    "A clause of where a save was for; clauses that apply follow in this order, joined by spaces: at or from, to, for install. {place} is a place of any kind, such as a store, a shelf, a bin or a volunteer's home.",
  message: "to {place}",
});
export const forInstallMessage = msg({
  comment:
    "A clause of where a save was for; clauses that apply follow in this order, joined by spaces: at or from, to, for install.",
  message: "for install {number}",
});
export const byMessage = msg({
  comment:
    "The clauses saying where an older build's save was for, then the volunteer's name.",
  message: "{where}, by {name}",
});
export const placeGoneMessage = msg`a place no longer in the catalogue`;
export const addedNotSentMessage = msg`Added but not sent`;
export const addedOnNotSentMessage = msg`Added on {when} but not sent`;
export const keptNotSentMessage = msg`Kept on this device, not sent.`;
export const keptOnNotSentMessage = msg`Kept on this device {when}, not sent.`;

/**
 * What older builds left and the page did not put back in the cart itself,
 * each in words, to add to the cart (older-to-cart.ts) or discard
 * (older-builds.ts). Discarding asks first, here on the page. A line that
 * cannot go back says why under it, and can be discarded on its own,
 * without asking: focus then goes to its entry's heading, and the page's
 * taps wait a moment, as what is below moved up. A tap that takes its
 * entry away makes them wait too, and focus goes to the heading of the
 * entry that moved up, or of the list; the last entry taken away,
 * the list's space stays blank a moment (useSettledList), and focus goes to
 * what follows (`after`). One holding an item retired since, and out of
 * the catalogue, names it from the catalogue's retired items, and goes in
 * the cart only once that line is discarded.
 */
export function OlderList({
  older,
  catalogue,
  onPutBack,
  after,
}: {
  older: OlderStore;
  catalogue: Catalogue;
  /** Put one back in the cart: why not, if it was not. */
  onPutBack: (each: Older) => NotPut | null;
  /** What focus goes to once nothing is listed. */
  after: RefObject<HTMLElement | null>;
}) {
  // The one whose discarding is being confirmed, and what one tap said.
  const discarding = useSignal<string | null>(null);
  const said = useSignal<{ on: string; why: OlderWhy } | null>(null);
  const listed = older.listed.value;
  // Each in words once, not on every change to the cart beside it.
  const shown = useMemo(() => {
    const offered = indexOf(catalogue).items;
    const named = withRetired(catalogue);
    return listed.map((each) => {
      const { cart, lost, parts } = toCart(each, named);
      // Keyed by what it says, not by its place, which passes to the next
      // line once it is discarded, and its Discard, focused, with it.
      const keys = keyedByWords(
        parts.map((part) => `${part.words} ${part.note ?? ""}`),
      );
      const lines = parts.map((part, at) => ({
        ...part,
        key: keys[at],
        // Goes back, but not as it is named (withRetired).
        retired:
          part.note === null &&
          part.itemId !== null &&
          !offered.has(part.itemId),
      }));
      return {
        each,
        lost,
        lines,
        // Recorded elsewhere, it never goes in a cart again.
        fills:
          cart.lines.length > 0 && each.refused?.code !== "recorded_elsewhere",
        retired: lines.some((line) => line.retired),
      };
    });
  }, [listed, catalogue]);
  // After a line's Discard, focus goes to its entry's heading, not to the
  // page; if a tap took the entry away, to the heading of the one that
  // moved up in its place (Ali, 2026-11-27, inventory-tng-ensw).
  const settled = useSettledList({
    listed: () => older.listed.value.map(olderId),
    headingIds: "older",
    after,
  });
  if (shown.length === 0) {
    return settled.space();
  }
  const { tapOn } = settled;
  /** What to tell the volunteer, under `on`, of its Discard, or a line's,
   * not done: the browser did not keep it, or it changed meanwhile, as
   * listing it again shows; of one gone, nothing. */
  const discardSaid = (on: string, done: Outcome) =>
    done === "gone" || done === "done"
      ? null
      : {
          on,
          why:
            done === "changed"
              ? ("discard_changed" as const)
              : ("discard_not_kept" as const),
        };
  return (
    <section ref={settled.list}>
      <h2 ref={settled.heading} tabIndex={-1}>
        {say(checkedOutMessage)}
      </h2>
      <ul class={RULED_LIST}>
        {shown.map(({ each, lost, lines, fills, retired }, n) => {
          const on = olderId(each);
          const title = `older-${n}`;
          return (
            <li key={on} class="flex flex-col gap-2">
              <div id={title} tabIndex={-1}>
                <strong>{olderKind(each)}</strong>
                {olderWhere(each, catalogue)}
              </div>
              {each.refused === null ? (
                <small>{olderWhen(each)}</small>
              ) : (
                <NoteSaid
                  note={each.refused.note}
                  then={
                    each.refused.code === "recorded_elsewhere"
                      ? undefined
                      : say(fixThenRecordMessage)
                  }
                />
              )}
              {each.refused?.code === "recorded_elsewhere" && (
                <h3>{say(makeChangesMessage)}</h3>
              )}
              {lost !== null && <NoteSaid note={lost} />}
              {lines.length > 0 && (
                <ul class="list-none p-0">
                  {lines.map((line, at) => {
                    const named = `${title}-${at}`;
                    return (
                      <li
                        key={line.key}
                        class="flex flex-col items-start gap-1"
                      >
                        <div id={named}>
                          {line.retired && (
                            <>
                              <strong>{say(retiredItemMessage)}</strong>
                              <br />
                            </>
                          )}
                          {line.words}
                        </div>
                        {line.note !== null && <NoteSaid note={line.note} />}
                        {(line.note !== null || line.retired) && (
                          <button
                            type="button"
                            aria-describedby={named}
                            onClick={tapOn(on, () => {
                              said.value = null;
                              const done = older.dropPart(
                                each,
                                line.drop,
                                catalogue,
                              );
                              if (done === "done") {
                                settled.stayed(on);
                                recordOlder(each, "line_discarded");
                              } else {
                                said.value = discardSaid(on, done);
                              }
                            })}
                          >
                            {say(discardMessage)}
                          </button>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
              {said.value?.on === on && (
                <p role="alert">
                  <AlertWords
                    note={{
                      bold: [olderSaid(said.value.why, fills && !retired)],
                    }}
                  />
                </p>
              )}
              {discarding.value === on ? (
                <ConfirmDiscard
                  describedBy={title}
                  onDiscard={tapOn(on, () => {
                    discarding.value = null;
                    const done = older.discard(each);
                    if (done === "done") {
                      recordOlder(each, "discarded");
                    } else {
                      said.value = discardSaid(on, done);
                    }
                  })}
                  onKeep={tapOn(on, () => {
                    // The question's alert goes, and the entries below
                    // move up (inventory-tng-r3jx).
                    discarding.value = null;
                    settled.stayed(on);
                  })}
                />
              ) : (
                <div class="actions">
                  {fills && (
                    <button
                      type="button"
                      aria-describedby={title}
                      disabled={retired}
                      onClick={tapOn(on, () => {
                        const why = onPutBack(each);
                        said.value = why === null ? null : { on, why };
                      })}
                    >
                      {say(retired ? cannotAddMessage : addToCartMessage)}
                    </button>
                  )}
                  <button
                    type="button"
                    aria-describedby={title}
                    onClick={tapOn(on, () => {
                      said.value = null;
                      discarding.value = on;
                    })}
                  >
                    {say(discardMessage)}
                  </button>
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** Why one cannot go in the cart: it is not empty (row 17). */
export const cartNotEmptyMessage = msg`Record or discard the current cart before adding more items`;
/** The cart one went in was not kept (row 21). */
export const notKeptMessage = msg`This browser can't keep the cart. Clear local data, reload the page and try again.`;
/** The browser would not keep a discard. */
export const notDiscardedMessage = msg`Unable to discard. Clear your site data to remove.`;

/** Add to cart, tapped on one changed in another tab since it was listed
 * (Ali, inventory-tng-8gj). */
export const changedElsewhereMessage = msg`That one was changed in another tab. Check it, then add it to the cart again.`;

/** changedElsewhereMessage's words once, as it is now, it offers no Add to cart
 * (Ali, inventory-tng-8gj). */
export const changedCheckAgainMessage = msg`That one was changed in another tab. Check it again.`;

/** An entry's Discard, or a line's, tapped on one changed in another tab
 * since it was listed: nothing is discarded (Ali, inventory-tng-8gj). */
export const changedNotDiscardedMessage = msg`This item was changed in another tab. Check it before discarding.`;

/** Why one was not put in the cart: the cart is not empty, it changed
 * meanwhile, or the browser would not keep the cart. */
export type NotPut = "cart_not_empty" | "changed" | "not_kept";

/** What the older list says under one: why it was not put in the cart, or
 * not discarded (changed meanwhile, or not kept). */
type OlderWhy = NotPut | "discard_changed" | "discard_not_kept";

/** `why` in words; one changed, as it is now, that `offersAdd` (Add to
 * cart, not Cannot Add to Cart) or, if not, only to check it (Ali,
 * inventory-tng-8gj). */
export function olderSaid(why: OlderWhy, offersAdd: boolean): string {
  switch (why) {
    case "cart_not_empty":
      return say(cartNotEmptyMessage);
    case "changed":
      return say(
        offersAdd ? changedElsewhereMessage : changedCheckAgainMessage,
      );
    case "not_kept":
      return say(notKeptMessage);
    case "discard_changed":
      return say(changedNotDiscardedMessage);
    case "discard_not_kept":
      return say(notDiscardedMessage);
  }
}

/** Whether it is saves or a cart, as telemetry tells them. */
export function heldIn(each: Older): "saves" | "cart" {
  return each.batch === null ? "cart" : "saves";
}

/** Tells telemetry what the volunteer did with `each`. */
export function recordOlder(
  each: Older,
  action: Extract<Reported, { kind: "older_storage" }>["action"],
) {
  telemetry.record({ kind: "older_storage", held: heldIn(each), action });
}

/** What it was for, in the words the page asks it in. */
function olderKind(each: Older): string {
  if (each.kind === "report") {
    return say(sayingWhatIsOnMessage);
  }
  const cart = each.batch === null;
  if (each.kind === null) {
    return say(cart ? aCartSomethingMessage : somethingMessage);
  }
  return say((cart ? cartKindWords : kindWords)[each.kind]);
}

/** Where, for which install, and by whom, as the catalogue names them. */
function olderWhere(each: Older, catalogue: Catalogue): string {
  const { places, volunteers } = indexOf(catalogue);
  const place = (placeId: number) =>
    places.get(placeId) ?? say(placeGoneMessage);
  const words: string[] = [];
  const at = each.kind === "open" || each.kind === "report";
  if (each.fromId !== null) {
    words.push(
      say(at ? atPlaceMessage : fromPlaceMessage, {
        place: place(each.fromId),
      }),
    );
  }
  if (each.toId !== null && !at) {
    words.push(say(toPlaceMessage, { place: place(each.toId) }));
  }
  if (each.installNumber !== "") {
    words.push(say(forInstallMessage, { number: each.installNumber }));
  }
  const who =
    each.volunteerId === null ? undefined : volunteers.get(each.volunteerId);
  const where = words.length > 0 ? ` ${words.join(" ")}` : "";
  return who === undefined ? where : say(byMessage, { where, name: who });
}

/** What to do with one the inventory refused, after why (row 11). */
export const fixThenRecordMessage = msg`Add it to the cart, fix that, then record it.`;

/** When it was kept, or the cart last changed. */
function olderWhen(each: Older): string {
  if (each.at === null) {
    return say(each.batch === null ? addedNotSentMessage : keptNotSentMessage);
  }
  const when = new Date(each.at).toLocaleString([], {
    dateStyle: "medium",
    timeStyle: "short",
  });
  return say(
    each.batch === null ? addedOnNotSentMessage : keptOnNotSentMessage,
    {
      when,
    },
  );
}
