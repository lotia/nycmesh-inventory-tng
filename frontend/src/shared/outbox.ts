/**
 * Batches saved on this browser, kept until the server has answered about
 * them (docs/decisions/0002, 0009).
 *
 * Exactly once rests on the server, not here: each batch is given its
 * idempotency key when it is queued, every attempt sends the same body with
 * it, and the ledger answers a repeat with the first transaction. So the outbox
 * promises at least once: a batch settles only when the server has answered
 * about it, and nothing here ever gives a batch a new key.
 *
 * Kept in localStorage, which outlives the tab and does not depend on the
 * device cookie, so registering loses no work. Each change rereads storage
 * first, so two tabs do not drop each other's batches. Each build reads and
 * writes its own key only: a tab of an older build sends its own batches
 * before it asks for a reload (build.ts), and what an older build left
 * under an older key is listed for the volunteer to put back in the cart or
 * discard (scan/older-builds.ts). Builds that keep the same shape share a
 * key, so each batch names the build that queued it, and is sent as that
 * build's: one the server holds back as from a build too old (409
 * build_too_old) is listed with what older builds left, unless it is this
 * tab's own, or a newer build's, when the tab is too old. A cart is sent
 * under its own key (scan/cart.ts, batchKey), made with its first line, or
 * that of a save an older build left that filled it: if another tab
 * recorded it first, a tab that took it over or one that had not heard, the
 * server takes it once. What the page says of each batch is in
 * outbox-notes.ts.
 */

import { msg } from "@lingui/core/macro";
import { signal } from "@preact/signals";
import { v4 as uuid } from "uuid";
import * as v from "valibot";
import { type Api, check, makeApi, type Schemas } from "../api/client";
import { KEYS_ASKED_MAX } from "../api/limits";
import {
  BuildTooOldReply,
  DeviceRefusedReply,
  id,
  KeyReusedReply,
  type RecordedBatch,
  Saved,
  ValidationFailed,
} from "../api/replies";
import { Builds, HEADER } from "./build";
import { HTTP_STATUS } from "./http-status";
import {
  onStoredChange,
  parseStored,
  readStored,
  writeStored,
} from "./local-storage";
import { telemetry } from "./telemetry";

/** Versioned: a build that changes what is kept takes a new key, as a tab
 * of an older build, open during a deploy, would drop what it cannot read
 * from what it writes back. v4's is stamped with the build that wrote it,
 * its entries each with the build that queued them, says which were
 * sent under a cart's key (putBack), and keeps why each was
 * refused or waits as a code (reason), not in words. v5 keeps what each
 * batch's summary is made from (summary), not its words. v6 keeps each
 * batch as the API now takes it, its fields in camelCase (Ali, 2026-11-28,
 * inventory-tng-qsp5). */
export const STORAGE_KEY = "inventory.outbox.v6";
/** How long to wait before trying again after no answer. */
export const RETRY_MS = 30_000;
/** Unexpected answers to one batch before its note asks for a report. */
export const REPORT_AFTER = 5;
/** Saved batches kept on show, newest first, so a volunteer can check.
 * An older one, or one dismissed, is forgotten only once a catalogue shows
 * it (forgetShown), as the scan page counts it until then
 * (scan/unseen-batches.ts, unseen). */
export const SAVED_KEPT = 10;
/** Saved batches kept at most, shown by a catalogue or not, so storage
 * never fills when no catalogue is read: half the keys a catalogue is
 * asked about (KEYS_ASKED_MAX), leaving room for those waiting. */
export const SAVED_MAX = Math.floor(KEYS_ASKED_MAX / 2);

/** On the list: all but the saved batches dismissed, and those too old,
 * which scan/older-builds.ts lists. */
const onList = (entry: Entry) =>
  entry.dismissed !== true && entry.state !== "too_old";

const nullableId = v.exactOptional(v.nullable(id));

/** A batch's idempotency key. */
export const BatchKey = v.pipe(v.string(), v.uuid());

/** An amount in an item's unit: a decimal, as sent, or an older page's
 * number. */
const amount = v.union([v.number(), v.string()]);

/** A line of a batch as POST /api/transactions takes it. */
export const BatchLine = v.object({
  itemId: id,
  quantity: amount,
  /** Sealed packages of it, kept sealed; absent (an older page's): loose. */
  packageId: nullableId,
  /** The size the page took that package to be: refused if resized
   * since. The server requires it with packageId, but a build from
   * before it was sent kept lines without: read, so the server's
   * refusal names the line, never dropped unseen (inventory-tng-1p8). */
  packageSize: v.exactOptional(v.nullable(amount)),
  /** A move's taken from an open package: all of it, moved whole. */
  whole: v.exactOptional(v.nullable(v.boolean())),
  /** The item's unit the quantity was typed in: refused if its item is
   * counted in another since (unit_changed). */
  unit: v.string(),
  /** An opening's: the key of the open package it makes, followed;
   * another's, the open package it is taken from. */
  openPackageKey: v.exactOptional(v.nullable(v.pipe(v.string(), v.uuid()))),
});

/** A batch as POST /api/transactions takes it. */
export const BatchBody = v.object({
  key: BatchKey,
  kind: v.picklist(["move", "receipt", "install", "open", "report"]),
  volunteerId: id,
  fromLocationId: nullableId,
  toLocationId: nullableId,
  installNumber: nullableId,
  lines: v.array(BatchLine),
  /** Open packages said to be used up, by key (docs/decisions/0020). */
  usedUp: v.exactOptional(v.nullable(v.array(v.pipe(v.string(), v.uuid())))),
  /** What is really on open packages, said, by key. */
  lengths: v.exactOptional(
    v.nullable(
      v.array(
        v.object({
          openPackageKey: v.pipe(v.string(), v.uuid()),
          left: amount,
          /** The item's unit `left` was typed in, as a line's. */
          unit: v.string(),
        }),
      ),
    ),
  ),
  /** The lines its cart held when put back under its key, before the
   * volunteer changed it (scan/cart.ts, changedFrom), or those of the batch
   * queued here first under it (Outbox.queue): what it holds less of than
   * these, and than was recorded under the key, the volunteer took off,
   * which the server keeps for an administrator as it refuses it
   * (inventory-tng-0gg). Never part of what the batch is (sameBatch). A
   * build before keeps none: the server then keeps nothing. */
  changedFrom: v.exactOptional(v.nullable(v.array(BatchLine))),
});

export type Body = Schemas["Batch"];
/** A batch before the outbox gives it its key. */
export type Draft = Omit<Body, "key">;

/** A batch's reports, as a 422 names them. */
export const REPORTS = {
  usedUp: msg`Open package said used up`,
  lengths: msg`What is on an open package`,
} as const;

/** A kind of report a batch holds (REPORTS). */
export type ReportKind = keyof typeof REPORTS;

const isReport = (kind: unknown): kind is ReportKind =>
  typeof kind === "string" && Object.hasOwn(REPORTS, kind);

/** A whole number, as kept. */
const whole = v.pipe(v.number(), v.integer());

/** One of a 422's problems, as kept. */
const Problem = v.object({
  /** What it names: a line, numbered as the cart's (lineNumbers), or a
   * report (REPORTS), numbered among those of its kind from 1; or neither. */
  names: v.nullable(
    v.object({
      of: v.picklist(["line", ...(Object.keys(REPORTS) as ReportKind[])]),
      n: whole,
    }),
  ),
  /** Its kind, as the server named it: worded as it is shown (problemWords),
   * so in the language then; one this build has no words for is "Not
   * accepted". */
  kind: v.string(),
});

export type Problem = v.InferOutput<typeof Problem>;

/** What another tab recorded under a batch's key, as the server said
 * (409 key_reused): the transaction, as a batch sends one, under that key;
 * and who recorded it, as far as this browser knows: one of its tabs of
 * this build, whose outbox held a batch under the key (here), or another
 * (elsewhere). */
export const Recorded = v.object({
  by: v.picklist(["here", "elsewhere"]),
  transactionId: id,
  batch: BatchBody,
});

export type Recorded = v.InferOutput<typeof Recorded>;

/** Why a batch was refused, or why it waits, as kept: a code, and what
 * the page's words for it are made from (noteOf). */
export const Reason = v.union([
  v.object({
    code: v.picklist([
      // No answer: tried again.
      "no_answer",
      // The inventory cannot record just now (503): tried again.
      "unavailable",
      // This tab's own, or a newer build's, held back as too old: the
      // build's other tabs learn from it that they are too old (listen).
      "must_upgrade",
      // 409 key_reused: the inventory holds its key for another batch.
      "key_reused",
    ]),
  }),
  /** 409 key_reused of a batch sent under its cart's key, which another
   * tab recorded first, as it was then: what it recorded, once the server
   * has said; or, listed so without being sent, as a batch under that key
   * was queued here first, the key to ask the server under (heldKey). A
   * build before inventory-tng-0gg keeps the code alone. */
  v.object({
    code: v.literal("recorded_elsewhere"),
    recorded: v.exactOptional(Recorded),
    heldKey: v.exactOptional(BatchKey),
    /** Its difference put in the cart (Add the difference to cart). */
    added: v.exactOptional(v.literal(true)),
  }),
  /** An answer this build does not understand: its HTTP status, and how
   * many in a row. */
  v.object({ code: v.literal("unexpected"), status: whole, tries: whole }),
  /** 403: the device is not registered, and why. */
  v.object({
    code: v.literal("not_registered"),
    why: DeviceRefusedReply.entries.reason,
  }),
  /** 422, and its problems. */
  v.object({
    code: v.literal("refused"),
    problems: v.array(Problem),
    /** Its lines its problems do not name put in the cart (Add the
     * rest to cart, scan/add-the-rest.ts). */
    added: v.exactOptional(v.literal(true)),
  }),
]);

export type Reason = v.InferOutput<typeof Reason>;

/** What a batch's summary is made from besides its body, so two batches
 * can be told apart: its places' names as the catalogue gave them when it
 * was queued, as a place may leave the catalogue. Worded as it is shown
 * (scan/batch.ts, batchWords), in the language spoken when it is shown
 * (inventory-tng-ar8). */
export const Summary = v.object({
  from: v.nullable(v.string()),
  to: v.nullable(v.string()),
  /** The names of the open packages its `lengths` report on, in their
   * order, as their cards showed them, for a refusal to name (outbox-notes,
   * noteOf); null where the page had none. Absent, a refusal names the
   * report by its number. */
  boxes: v.exactOptional(v.array(v.nullable(v.string()))),
});

export type Summary = v.InferOutput<typeof Summary>;

/** A batch as kept: once a build keeping it under STORAGE_KEY is deployed,
 * a field added here takes a new key. */
export const Entry = v.object({
  body: BatchBody,
  summary: Summary,
  queuedAt: v.number(),
  /** The build that queued it, named when it is sent (build.HEADER). */
  build: v.string(),
  /** too_old: held back by the server as from a build too old, and listed
   * with what older builds left (scan/older-builds.ts), to put back in the
   * cart. */
  state: v.picklist(["waiting", "saved", "refused", "too_old"]),
  /** While waiting: what it waits for. */
  waitingFor: v.nullable(v.picklist(["network", "registration"])),
  /** Why it was refused, or why it waits: a code, with what the page's
   * words for it are made from (outbox-notes.ts, noteOf), never the
   * words. */
  reason: v.nullable(Reason),
  transactionId: v.nullable(id),
  /** Unexpected answers to this batch in a row. */
  failures: whole,
  /** Saved, and dismissed: off the list, kept until a catalogue shows it. */
  dismissed: v.exactOptional(v.literal(true)),
  /** Sent under its cart's key (scan/cart.ts, batchKey), which another tab may
   * have recorded first: a tab of an older build, whose save or cart this
   * took over (scan/older-builds.ts), or one that had not heard it was
   * recorded. Named for the save put back, which first had one, as kept
   * since v4. */
  putBack: v.exactOptional(v.literal(true)),
});

export type Entry = v.InferOutput<typeof Entry>;

/** What became of a batch queued (Outbox.queue): kept and sent; the same
 * batch already queued, so nothing added; listed refused as recorded
 * elsewhere, never sent; or not kept, as the browser would not store it. */
export type Queued = "queued" | "already" | "refused" | "not_kept";

/** Whether the server may hold this batch's key: it may be sent, it was
 * saved, or it was refused for its key. Refused for what it held (422), or
 * held back as from a build too old, it holds none. */
function holdsKey(entry: Entry): boolean {
  return (
    entry.state === "waiting" ||
    entry.state === "saved" ||
    entry.reason?.code === "key_reused" ||
    entry.reason?.code === "recorded_elsewhere"
  );
}

/** `entries`, each refused for what it held (422) under `key` given a
 * key of its own, as the server now holds or asks about `key`: so one key
 * names one batch. */
function rekeyRefused(entries: Entry[], key: string | undefined): Entry[] {
  return entries.map((each) =>
    each.body.key === key && each.reason?.code === "refused"
      ? { ...each, body: { ...each.body, key: uuid() } }
      : each,
  );
}

/** Each body's batchId, worked out once: bodies are never changed in
 * place, and each render and update names every batch listed. */
const batchIds = new WeakMap<Entry["body"], string>();

/** What names a batch, as storage reads it (parsed, so its fields in one
 * order): its key and what it holds, as one key may name two
 * (Outbox.queue). What it was changed from is not what it is, as the
 * server compares. */
export function batchId(body: Entry["body"]): string {
  let id = batchIds.get(body);
  if (id === undefined) {
    id = JSON.stringify({ ...body, changedFrom: undefined });
    batchIds.set(body, id);
  }
  return id;
}

/** Whether two batches, each as storage reads it, are the same. */
function sameBatch(a: Entry["body"], b: Entry["body"]): boolean {
  return batchId(a) === batchId(b);
}

/** What STORAGE_KEY holds: the batches, and the build that last wrote them.
 * Each entry is read on its own (parsed). */
export const Kept = v.object({
  build: v.string(),
  entries: v.array(v.unknown()),
});

/** The number of a batch's line naming an item, by the item's first place
 * among `itemIds`, its lines' (problems' "Line n";
 * older-builds.linesSaid). */
export function lineNumbers(
  itemIds: readonly number[],
): (itemId: number) => number {
  const items = [...new Set(itemIds)];
  return (itemId) => items.indexOf(itemId) + 1;
}

/** A 422, as kept: refused, with its problems. A line of the cart may be
 * sent as several, one for each package and one loose (scan/batch.ts,
 * toBatch), so a line is named as the cart's: by its item's place in it. */
function refused(
  detail: v.InferOutput<typeof ValidationFailed>["detail"],
  body: Body,
): Reason {
  const lineOf = lineNumbers(body.lines.map((line) => line.itemId));
  const problems = detail.map(({ loc, type: kind }): Problem => {
    const line = loc[0] === "body" && loc[1] === "lines" ? loc[2] : undefined;
    // A report's, by its place in the batch's list of them.
    if (
      loc[0] === "body" &&
      isReport(loc[1]) &&
      // Whole, as kept: one that is not would drop the entry.
      typeof loc[2] === "number" &&
      Number.isInteger(loc[2])
    ) {
      return { names: { of: loc[1], n: loc[2] + 1 }, kind };
    }
    const sent = typeof line === "number" ? body.lines[line] : undefined;
    return {
      names: sent === undefined ? null : { of: "line", n: lineOf(sent.itemId) },
      kind,
    };
  });
  return { code: "refused", problems };
}

export class Outbox {
  /** Everything kept, oldest first, settled batches included. */
  readonly entries = signal<Entry[]>([]);
  private sending = false;
  private retry: ReturnType<typeof setTimeout> | undefined;
  /** Saved batches another tab let storage forget, as its catalogue showed
   * them: kept in `entries` until this tab's shows them too (forgetShown),
   * as its page counts them until then, or storage holds them again
   * (show). Off the list. By batchId, as one key may name two (queue). */
  private readonly forgottenElsewhere = new Map<string, Entry>();

  constructor(
    private readonly api: Api,
    private readonly storage: Storage = localStorage,
    /** This build, and whether a newer one is out. */
    readonly builds = new Builds(undefined, storage),
  ) {
    this.show(this.read());
  }

  /** `stored`, and the batches forgotten elsewhere, oldest first. One
   * storage holds again (queued again, here or in another tab) is no
   * longer forgotten, so it is listed. */
  private show(stored: Entry[]): void {
    for (const entry of stored) {
      this.forgottenElsewhere.delete(batchId(entry.body));
    }
    this.entries.value = oldestFirst(
      [...this.forgottenElsewhere.values()],
      stored,
    );
  }

  /** What storage holds, oldest first. */
  private read(): Entry[] {
    return keptEntries(readStored(this.storage, STORAGE_KEY));
  }

  /** Change what is kept, from what storage holds now. False if the browser
   * would not store it (full, or storage forbidden). */
  private update(change: (entries: Entry[]) => Entry[]): boolean {
    const next = change(this.read());
    const kept = writeStored(this.storage, STORAGE_KEY, {
      build: this.builds.build,
      entries: next,
    } satisfies v.InferOutput<typeof Kept>);
    // Shown as stored, and as storage reads it back (parsed, batchId), so
    // the page never shows what was not kept.
    this.show(kept ? parsed(next) : this.read());
    return kept;
  }

  /** An answer to the batch `body`, applied to it while it still waits, or
   * a save whatever became of it: another tab may have sent it meanwhile,
   * and one saved is never refused or listed to save again. Not to another
   * batch under its key, as a tab of a build before inventory-tng-e2d may
   * queue for a cart it had not heard was recorded: that one is sent, and
   * answered, itself. */
  private settle(body: Entry["body"], changes: Partial<Entry>): void {
    this.update((entries) => {
      const next = entries.map((entry) =>
        sameBatch(entry.body, body) &&
        (entry.state === "waiting" ||
          heldKeyOf(entry) !== undefined ||
          changes.state === "saved")
          ? { ...entry, ...changes }
          : entry,
      );
      const saved = next.filter((entry) => entry.state === "saved");
      const dropped = new Set(saved.slice(0, -SAVED_MAX));
      return next.filter((entry) => !dropped.has(entry));
    });
  }

  /** What the list shows: all but the saved batches dismissed. */
  shown(): Entry[] {
    return this.entries.value.filter(
      (entry) =>
        onList(entry) && !this.forgottenElsewhere.has(batchId(entry.body)),
    );
  }

  /**
   * Forget the saved batches a catalogue shows (`saved`, its keys) that are
   * dismissed or older than the newest SAVED_KEPT on show. Until then the
   * scan page still counts them (scan/unseen-batches.ts, unseen), so an
   * opening or a cut saved while the catalogue could not be read again is
   * never lost.
   */
  forgetShown(saved: readonly string[]): void {
    const inCatalogue = new Set(saved);
    const before = this.forgottenElsewhere.size;
    for (const [id, entry] of this.forgottenElsewhere) {
      if (inCatalogue.has(entry.body.key)) {
        this.forgottenElsewhere.delete(id);
      }
    }
    if (this.forgottenElsewhere.size !== before) {
      this.show(this.read());
    }
    const forgotten = (entries: Entry[]) => {
      const onShow = entries.filter(
        (entry) => entry.state === "saved" && onList(entry),
      );
      const kept = new Set(onShow.slice(-SAVED_KEPT));
      return entries.filter(
        (entry) =>
          entry.state === "saved" &&
          inCatalogue.has(entry.body.key) &&
          !kept.has(entry),
      );
    };
    // Checked on what is shown, so a load that forgets nothing writes
    // nothing.
    if (forgotten(this.entries.value).length > 0) {
      this.update((entries) => {
        const gone = new Set(forgotten(entries));
        return entries.filter((entry) => !gone.has(entry));
      });
    }
  }

  /**
   * Give this batch its key, keep it, and start sending it. The key is
   * `key`, its cart's (scan/cart.ts, batchKey), so the server takes the cart
   * once, whichever tab sends it first; or, for a cart an earlier build
   * kept without one, made here. Either way it is kept with the batch for
   * every attempt. Says what became of it (Queued); not_kept means the
   * browser would not store it: nothing was sent, and the caller still
   * holds the batch.
   *
   * A key already queued here is that cart again, emptied by Record but
   * not kept so, or filled again by a tab that had not heard. The same
   * again, waiting or saved, or listed recorded elsewhere under that key,
   * is not queued twice: listed twice, its difference would go in the
   * cart twice, under two keys (scan/recorded-elsewhere.ts). Another
   * batch, while the server may hold that key (one under it waits, was
   * saved, or was refused for it), is not recorded, as the server would
   * refuse it (409 key_reused): it is listed so, under a key of its own,
   * never sent, so one key names one batch and no answer to the first
   * settles it. One refused for what it held (422) holds no key: it
   * takes a key of its own, and this batch goes under the cart's.
   */
  queue(draft: Draft, summary: Summary, key?: string): Queued {
    const entry = newEntry(
      { ...draft, key: key ?? uuid() },
      summary,
      this.builds.build,
    );
    if (key !== undefined) {
      entry.putBack = true;
    }
    const body = v.parse(BatchBody, entry.body);
    let queued = "already" as Queued;
    const kept = this.update((entries) => {
      const before = entries.filter((each) => each.body.key === key);
      if (
        entries.some(
          (each) =>
            ((each.state === "waiting" || each.state === "saved") &&
              sameBatch(each.body, body)) ||
            listedElsewhereAs(each, body),
        )
      ) {
        return entries;
      }
      if (before.some(holdsKey)) {
        queued = "refused";
        // Changed from what was queued here first under the key, saved or
        // waiting: what it took off that is the volunteer's.
        const first =
          before.find((each) => each.state === "saved") ??
          before.find((each) => each.state === "waiting");
        return [
          ...entries,
          {
            ...entry,
            body: {
              ...entry.body,
              key: uuid(),
              ...(first === undefined ? {} : { changedFrom: first.body.lines }),
            },
            state: "refused",
            // Asked under the cart's key once nothing under it waits
            // (send): so the server says what it recorded, and keeps what
            // this took off a line it recorded, for an administrator.
            reason: {
              code: "recorded_elsewhere",
              ...(key === undefined ? {} : { heldKey: key }),
            },
          },
        ];
      }
      queued = "queued";
      return [...rekeyRefused(entries, key), entry];
    });
    if (!kept) {
      return "not_kept";
    }
    if (queued !== "already") {
      // A batch listed refused is asked about under the key held for it.
      void this.send();
    }
    return queued;
  }

  /** Mark one as having had what it offers put in the cart, so it is
   * offered no more: of one recorded elsewhere, its difference (Add these
   * to cart); of one refused (422), its other lines (Add to cart). That
   * batch alone, not another under its key. False if the browser would
   * not keep that. */
  addedToCart(listed: Entry): boolean {
    const body = v.parse(BatchBody, listed.body);
    return this.update((entries) =>
      entries.map((entry) =>
        sameBatch(entry.body, body) &&
        (entry.reason?.code === "recorded_elsewhere" ||
          entry.reason?.code === "refused")
          ? { ...entry, reason: { ...entry.reason, added: true as const } }
          : entry,
      ),
    );
  }

  /** Take a settled batch off the list: a refused one is forgotten, a
   * saved one once a catalogue shows it (forgetShown). That batch alone,
   * not another under its key. */
  dismiss(listed: Entry): void {
    const body = v.parse(BatchBody, listed.body);
    this.update((entries) =>
      entries.flatMap((entry) => {
        if (!sameBatch(entry.body, body) || entry.state === "waiting") {
          return [entry];
        }
        return entry.state === "saved"
          ? [{ ...entry, dismissed: true as const }]
          : [];
      }),
    );
  }

  /**
   * Send what is waiting, oldest first, one at a time. Order does not
   * matter to the ledger: each batch is its own transaction, and balances
   * may go below zero (docs/decisions/0003). So a batch the server keeps
   * failing on is passed over until the next round, and the rest still go.
   * What would fail for every batch (no answer, the database or a proxy
   * down, an unregistered device) stops the round.
   */
  async send(): Promise<void> {
    // Too old, nothing this tab sends is taken: kept until it reloads.
    if (this.sending || this.builds.newer.value === "too_old") {
      return;
    }
    this.sending = true;
    clearTimeout(this.retry);
    const tried: Entry["body"][] = [];
    try {
      for (;;) {
        const stored = this.read();
        const waiting = stored.filter((each) => each.state === "waiting");
        // An open package an earlier batch still waiting makes, takes from
        // or reports: a later one naming it waits too, in order, or the
        // server, which checks what is left on it and where, would refuse
        // it for good.
        const before = new Set<string>();
        const entry = waiting.find((each) => {
          const named = keysNamed(each.body);
          const ready =
            !tried.some((body) => sameBatch(body, each.body)) &&
            !named.some((key) => before.has(key));
          for (const key of [...keysMade(each.body), ...named]) {
            before.add(key);
          }
          return ready;
        });
        // Then one listed recorded elsewhere without being sent, asked
        // under the key held for it once nothing under that key waits.
        const asked =
          entry ??
          stored.find((each) => {
            const held = heldKeyOf(each);
            return (
              held !== undefined &&
              !tried.some((body) => sameBatch(body, each.body)) &&
              !waiting.some((other) => other.body.key === held)
            );
          });
        if (asked === undefined) {
          return;
        }
        tried.push(asked.body);
        if ((await this.sendOne(asked)) === "stop") {
          return;
        }
      }
    } finally {
      this.sending = false;
    }
  }

  private later(): void {
    clearTimeout(this.retry);
    this.retry = setTimeout(() => void this.send(), RETRY_MS);
  }

  /** POST `body` as `build`'s, hearing of a newer build from the reply. */
  private post(body: Body, build: string) {
    const call = this.api.POST("/api/transactions", {
      // As the build that queued it, which the server judges it by.
      params: { header: { [HEADER]: build } },
      body,
    });
    // A save, and a 409 build_too_old, name the server's build
    // (scan/page_builds.py), which may be newer; its other answers name none.
    call.then(
      ({ response }) =>
        this.builds.heard(response.headers.get(HEADER), "server"),
      () => {},
    );
    return check(call, {
      [HTTP_STATUS.ok]: Saved,
      [HTTP_STATUS.created]: Saved,
      [HTTP_STATUS.forbidden]: DeviceRefusedReply,
      [HTTP_STATUS.conflict]: v.variant("reason", [
        KeyReusedReply,
        BuildTooOldReply,
      ]),
      [HTTP_STATUS.unprocessableContent]: ValidationFailed,
    });
  }

  /**
   * Ask the server what it recorded under the key held for one listed
   * recorded elsewhere without being sent (heldKeyOf), by sending it under
   * that key: so the server, refusing it (409 key_reused), says what it
   * recorded and keeps what this took off a line it recorded, for an
   * administrator. Recorded instead, as nothing held the key after all
   * (the batch under it refused, 422), it is saved under it; the same as
   * recorded, it is dropped, as the batch under the key says it; refused
   * (422), it says why. Anything else leaves it as it is, asked again later,
   * but a build too old to be taken, which asks no more. Whether the round
   * goes on to the next batch.
   */
  private async askHeld(entry: Entry, held: string): Promise<"next" | "stop"> {
    const sent = { ...entry.body, key: held };
    const reply = await this.post(sent, entry.build);
    const listed = (changes: Partial<Entry>) =>
      this.settle(entry.body, changes);
    switch (reply.status) {
      case HTTP_STATUS.ok:
        this.update((entries) =>
          entries.filter((each) => !sameBatch(each.body, entry.body)),
        );
        return "next";
      case HTTP_STATUS.created:
        // What else is under the key was refused for what it held (422),
        // so the server held none: it takes a key of its own, as in
        // queue, so one key names one batch.
        this.update((entries) => rekeyRefused(entries, held));
        listed({
          state: "saved",
          reason: null,
          transactionId: reply.body.transactionId,
          body: sent,
        });
        return "next";
      case HTTP_STATUS.forbidden:
        return "stop";
      case HTTP_STATUS.conflict:
        if (reply.body.reason === "key_reused") {
          listed({
            reason: recordedElsewhere(
              held,
              reply.body.recorded ?? null,
              this.holdsSaved(held, entry.body),
            ),
          });
          return "next";
        }
        if (this.builds.isThisOrNewer(entry.build)) {
          this.builds.learn("too_old");
          return "stop";
        }
        listed({ reason: { code: "recorded_elsewhere" } });
        return "next";
      case HTTP_STATUS.unprocessableContent:
        listed({ reason: refused(reply.body.detail, entry.body) });
        return "next";
      case "unexpected":
        this.later();
        return "next";
      default:
        this.later();
        return "stop";
    }
  }

  /** Whether this outbox holds a batch saved under `key` other than
   * `body`: this browser recorded what is under it. */
  private holdsSaved(key: string, body: Body): boolean {
    return this.read().some(
      (each) =>
        each.state === "saved" &&
        each.body.key === key &&
        !sameBatch(each.body, body),
    );
  }

  /** Whether the round goes on to the next batch. */
  private async sendOne(entry: Entry): Promise<"next" | "stop"> {
    const held = heldKeyOf(entry);
    if (held !== undefined) {
      return this.askHeld(entry, held);
    }
    const reply = await this.post(entry.body, entry.build);
    switch (reply.status) {
      case HTTP_STATUS.ok:
      case HTTP_STATUS.created:
        this.settle(entry.body, {
          state: "saved",
          waitingFor: null,
          reason: null,
          transactionId: reply.body.transactionId,
          failures: 0,
        });
        return "next";
      case HTTP_STATUS.forbidden:
        // Sent again once the device registers (registration.ts), or when
        // the page next opens.
        // Every waiting batch waits for the same thing.
        this.update((entries) =>
          entries.map((each) =>
            each.state === "waiting"
              ? {
                  ...each,
                  waitingFor: "registration",
                  reason: { code: "not_registered", why: reply.body.reason },
                }
              : each,
          ),
        );
        return "stop";
      case HTTP_STATUS.conflict:
        if (reply.body.reason === "build_too_old") {
          if (!this.builds.isThisOrNewer(entry.build)) {
            // An older build's, kept under this key: too old itself, not
            // this tab. Listed with what older builds left
            // (scan/older-builds.ts).
            this.settle(entry.body, {
              state: "too_old",
              waitingFor: null,
              reason: null,
            });
            return "next";
          }
          // This tab's own, or a newer one's: this tab is too old. Kept,
          // waiting: a newer build of the page lists it
          // (scan/older-builds.ts).
          this.builds.learn("too_old");
          this.settle(entry.body, {
            waitingFor: null,
            reason: { code: "must_upgrade" },
          });
          return "stop";
        }
        // Sent under its cart's key, which another tab recorded first, as
        // it was then: this, changed since, is not recorded, and says so,
        // with what was recorded, if the server said.
        this.settle(entry.body, {
          state: "refused",
          waitingFor: null,
          reason: entry.putBack
            ? recordedElsewhere(
                entry.body.key,
                reply.body.recorded ?? null,
                this.holdsSaved(entry.body.key, entry.body),
              )
            : { code: "key_reused" },
        });
        return "next";
      case HTTP_STATUS.unprocessableContent:
        this.settle(entry.body, {
          state: "refused",
          waitingFor: null,
          reason: refused(reply.body.detail, entry.body),
        });
        return "next";
      case "unexpected": {
        // Something about this batch, perhaps: the others still go. Never
        // dropped; tried again each round.
        const failures = entry.failures + 1;
        telemetry.record({ kind: "outbox_retry", reason: "unexpected" });
        this.settle(entry.body, {
          waitingFor: "network",
          failures,
          reason: { code: "unexpected", status: reply.code, tries: failures },
        });
        this.later();
        return "next";
      }
      default:
        telemetry.record({
          kind: "outbox_retry",
          reason: reply.status === "unavailable" ? "unavailable" : "no_answer",
        });
        this.settle(entry.body, {
          waitingFor: "network",
          reason: {
            code: reply.status === "unavailable" ? "unavailable" : "no_answer",
          },
        });
        this.later();
        return "stop";
    }
  }

  /** The batches of this build `stored` holds back as too old, by batchId. */
  private heldIn(stored: string | null): string[] {
    return keptEntries(parseStored(stored))
      .filter(
        (each) =>
          each.build === this.builds.build &&
          each.reason?.code === "must_upgrade",
      )
      .map((each) => batchId(each.body));
  }

  /** Send when the browser comes back online or the page is shown again,
   * and follow other tabs' changes. Returns what stops listening. */
  listen(target: Window = window): () => void {
    const send = () => void this.send();
    const visible = () => {
      if (target.document.visibilityState === "visible") {
        send();
      }
    };
    const follow = (event: StorageEvent) => {
      // Each saved one, less those storage still holds (show).
      for (const entry of this.entries.value) {
        if (entry.state === "saved") {
          this.forgottenElsewhere.set(batchId(entry.body), entry);
        }
      }
      // Another tab of this build held one back: this tab is too old too.
      // Only one held back by this write, which the event names as it was
      // before and after: one held before this tab loaded, kept until
      // sent, may be from before a rollback, and a reload would never
      // clear it (as stale stamps, Builds.listen).
      const before = new Set(this.heldIn(event.oldValue));
      if (this.heldIn(event.newValue).some((id) => !before.has(id))) {
        this.builds.learn("too_old");
      }
      this.show(this.read());
    };
    const stopFollowing = onStoredChange([STORAGE_KEY], follow);
    target.addEventListener("online", send);
    target.document.addEventListener("visibilitychange", visible);
    return () => {
      target.removeEventListener("online", send);
      target.document.removeEventListener("visibilitychange", visible);
      stopFollowing();
      clearTimeout(this.retry);
    };
  }
}

/** The key held for an entry listed recorded elsewhere without being sent
 * (Outbox.queue), to ask the server under; undefined for any other. */
function heldKeyOf(entry: Entry): string | undefined {
  return entry.state === "refused" &&
    entry.reason?.code === "recorded_elsewhere"
    ? entry.reason.heldKey
    : undefined;
}

/** Whether `entry` is listed recorded elsewhere as `body`, under `body`'s
 * key, its cart's: sent under it, held for it, or, asked, recorded under
 * it. Under a key of its own (queue), its key is not compared. */
function listedElsewhereAs(entry: Entry, body: Body): boolean {
  if (
    entry.state !== "refused" ||
    entry.reason?.code !== "recorded_elsewhere"
  ) {
    return false;
  }
  const { heldKey, recorded } = entry.reason;
  const key = heldKey ?? recorded?.batch.key ?? entry.body.key;
  return key === body.key && sameBatch({ ...entry.body, key: body.key }, body);
}

/** A 409 key_reused of a batch sent under its cart's key `key`, as kept:
 * what the server said was recorded under it, if anything, and whether
 * this browser's outbox holds that, saved (`here`). */
function recordedElsewhere(
  key: string,
  recorded: v.InferOutput<typeof RecordedBatch> | null,
  here: boolean,
): Reason {
  if (recorded === null) {
    return { code: "recorded_elsewhere" };
  }
  const { transactionId, ...batch } = recorded;
  return {
    code: "recorded_elsewhere",
    recorded: {
      by: here ? "here" : "elsewhere",
      transactionId: transactionId,
      batch: { ...batch, key },
    },
  };
}

/** Both, oldest first; `rest` alone, as it is, if `extra` is empty. */
function oldestFirst(extra: Entry[], rest: Entry[]): Entry[] {
  return extra.length === 0
    ? rest
    : [...extra, ...rest].sort((a, b) => a.queuedAt - b.queuedAt);
}

/** The entries of what STORAGE_KEY holds, parsed (readStored), oldest
 * first; none if it is not Kept. */
function keptEntries(stored: unknown): Entry[] {
  const kept = v.safeParse(Kept, stored);
  return kept.success ? parsed(kept.output.entries) : [];
}

/** Stored entries, minus any that cannot be read: one bad entry loses one
 * batch, not every batch on the device. */
function parsed(stored: readonly unknown[]): Entry[] {
  return stored.flatMap((entry) => {
    const result = v.safeParse(Entry, entry);
    return result.success ? [result.output] : [];
  });
}

/** Whether a line of a batch of `kind` was taken from an open package,
 * cut or moved whole: it never goes back in a cart, nor moves a sealed
 * package. */
export function fromOpen(
  line: { openPackageKey?: string | null },
  kind: Body["kind"] | null,
): boolean {
  return kind !== "open" && (line.openPackageKey ?? null) !== null;
}

/** The open packages an opening makes, by the keys the page gave them. */
function keysMade(body: Body): string[] {
  return body.kind !== "open"
    ? []
    : body.lines.flatMap((line) => line.openPackageKey ?? []);
}

/** The open packages another batch takes from, or says are used up. */
function keysNamed(body: Body): string[] {
  return body.kind === "open"
    ? []
    : [
        ...body.lines.flatMap((line) => line.openPackageKey ?? []),
        ...(body.usedUp ?? []),
        ...(body.lengths ?? []).map((each) => each.openPackageKey),
      ];
}

/** A batch as first kept by `build`: waiting, and not yet tried. */
function newEntry(
  body: Body,
  summary: Summary,
  build: string,
  now = Date.now(),
): Entry {
  return {
    body,
    summary,
    queuedAt: now,
    build,
    state: "waiting",
    waitingFor: null,
    reason: null,
    transactionId: null,
    failures: 0,
  };
}

let shared: Outbox | undefined;

/** The outbox every page on this browser uses. */
export function sharedOutbox(): Outbox {
  shared ??= new Outbox(makeApi());
  return shared;
}
