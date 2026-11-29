/**
 * What the page says of a batch in the outbox (outbox.ts): why it was
 * refused, or why it waits, in words made anew from the code kept
 * (noteOf), so in the language spoken when it is shown; each problem a 422
 * names (problemWords); and the heading over what another tab recorded
 * (recordedHeading).
 */
import type { MessageDescriptor } from "@lingui/core";
import { msg } from "@lingui/core/macro";
import type { Schemas } from "../api/client";
import { mustUpgradeMessage } from "./build";
import { say, sayParts } from "./i18n";
import {
  type Problem,
  REPORT_AFTER,
  type Reason,
  type Recorded,
  type ReportKind,
  type Summary,
} from "./outbox";
import { notRegistered } from "./registration";

/** A kind of problem a 422 names: the ledger's (backend
 * scan/batch_schemas.BatchProblem), or a line's package size in FastAPI's
 * own (scan/batch_schemas.SizeProblem). */
export type ProblemKind =
  | Schemas["BatchProblem"]["type"]
  | Schemas["SizeProblem"]["type"];

/** Each kind of problem in words: the server sends kinds, never words
 * (Ali, inventory-tng-oic, 2026-11-15); one this build has none for,
 * notAcceptedMessage. Typed by the schema, so a kind new on the server fails the
 * type check until it has words here. A line's packageSize refused, as a
 * build from before sizes were sent kept its lines (inventory-tng-1p8), is
 * in FastAPI's own 422, whose words are for whoever writes a client: these
 * are for the volunteer. */
function problemMessage(kind: string): MessageDescriptor {
  // Read as a kind the schema names, so the cases are checked against it.
  const named = kind as ProblemKind;
  switch (named) {
    case "not_found":
      return msg`There is no such row`;
    case "not_whole":
      return msg`This item is counted in whole units`;
    case "not_whole_packages":
      return msg`Whole packages only`;
    case "one_package":
      return msg`Open one package a line: it is followed until used up`;
    case "open_package_closed":
      return msg`That open package was closed as used up: take from another`;
    case "open_package_elsewhere":
      return msg`That open package is at another place now`;
    case "open_package_whole":
      return msg`Moving an open package whole takes all that is left on it, which changed: load the page again`;
    case "moved_whole":
      return msg`That open package moves whole, still open: it is not used up`;
    case "package_resized":
      return msg`This package's size changed since the page loaded: load the page again, and count it again`;
    case "unit_changed":
      return msg`This item's unit changed since the page loaded: load the page again, and count it again`;
    case "refused":
      return msg`The inventory's rules refuse this as sent: it changed since the page loaded. Load the page again, and do it again`;
    case "retired":
      return msg`This item is retired: what is left may be taken, never received`;
    case "retired_package":
      return msg`This package is retired: what is left may be taken, never received`;
    case "retired_package_none_left":
      return msg`This package is retired, and the inventory has none left sealed. Ask an administrator to count it.`;
    case "repeated":
      return msg`This item, in this package or loose, is on another line too: put it on one line`;
    case "package_size_required":
      return msg`A line of a package says the size it was counted in: load the page again, and count it again`;
    case "package_size_without_package":
      return msg`A loose line says a package's size: load the page again, and count it again`;
    default:
      return unnamed(named);
  }
}

/** A problem's kind no case names: never, to the type checker, so
 * problemMessage names every kind the schema has. */
function unnamed(_kind: never): MessageDescriptor {
  return notAcceptedMessage;
}

/** Words for an alert: a string is the page's own, its numbers counts it
 * wrote, shown in italic; `{ quoted }` is words it did not write, such as
 * a name or what an older build kept, shown as they are (Ali,
 * inventory-tng-93z). */
export type Said = readonly (string | { quoted: string })[];

/** A note on show: `bold`, then `plain`, not bold; then a refusal's
 * `problems` after "Not recorded.", not bold (Ali, inventory-tng-93z),
 * each on a line of its own (Ali, 2026-11-20, inventory-tng-61ys). */
export type Note = { bold: Said; plain?: Said; problems?: readonly Said[] };

/** `said` as plain text, where nothing is in italic. */
export function wordsOf(said: Said): string {
  return said
    .map((part) => (typeof part === "string" ? part : part.quoted))
    .join("");
}

/** A batch refused for its key (key_reused), in words. */
export const keyReusedMessage = msg`Not recorded: its key was already used for a different batch. Please report this.`;

/** What the page says first of a recorded_elsewhere, bold, as an alert,
 * with details below it (Ali, inventory-tng-0gg, 2026-11-15, 1). */
export const someNotRecordedMessage = msg`Some items were not recorded. Details below.`;

export const recordedHereMessage = msg`Already recorded from this tab in transaction {transaction}`;
export const recordedElsewhereMessage = msg`Recorded in another tab in transaction {transaction}`;

/**
 * The heading over what another tab recorded, by who recorded it
 * (Recorded.by): this browser's own tab, as when it could not empty the
 * cart it recorded, or another (Ali, inventory-tng-0gg, 2026-11-15, 1 and
 * 6).
 */
export function recordedHeading(recorded: Recorded): string {
  return say(
    recorded.by === "here" ? recordedHereMessage : recordedElsewhereMessage,
    {
      transaction: recorded.transactionId,
    },
  );
}

/** The heading over what a recorded_elsewhere holds otherwise than was
 * recorded (scan/recorded-elsewhere.ts), or, with nothing known of what
 * was recorded, over its lines (Ali, inventory-tng-0gg, 2026-11-15, 1).
 * What it held is recorded, but not the changes since, so it never goes in
 * a cart whole again, which would record it twice (Ali, inventory-tng-wyq,
 * question c, and inventory-tng-g0e, d). */
export const makeChangesMessage = msg`Not recorded. Make any changes and record again.`;

/** A batch waiting after no_answer, while the browser is online. */
export const noAnswerMessage = msg`No answer from the inventory. Trying again shortly.`;

/** noAnswerMessage's words while the browser says it is offline (Ali,
 * inventory-tng-wyq, 'Offline'). */
export const offlineMessage = msg`This device is offline. Sending when it's back.`;

/** Before a refused batch's problems (422), in bold. */
export const notRecordedMessage = msg`Not recorded.`;

export const unavailableMessage = msg`The inventory can't record this just now. Trying again shortly.`;
/** An unexpected answer to a batch, REPORT_AFTER times or more in a row. */
export const keepsFailingMessage = msg({
  message:
    "{tries, plural, one {The inventory keeps failing on this batch ({status}, # try). It is kept and tried again; please report this.} other {The inventory keeps failing on this batch ({status}, # tries). It is kept and tried again; please report this.}}",
});
export const unexpectedMessage = msg`The inventory answered unexpectedly ({status}). Trying again shortly.`;
/** After why this browser cannot save (registration.notRegistered). */
export const registerToSendMessage = msg`Register it to send this batch.`;

/** A 422's problem the page has no words for. */
export const notAcceptedMessage = msg`Not accepted`;
/** A problem with the line it names, numbered as the cart's. */
export const onLineMessage = msg`Line {n}: {why}`;
/** A problem with the report it names, numbered among those of its kind. */
const onReport: Record<ReportKind, MessageDescriptor> = {
  usedUp: msg`Open package said used up, {n}: {why}`,
  lengths: msg`What is on an open package, {n}: {why}`,
};

/** A box of pieces' amount left, said with a fraction, refused (not_whole
 * of a `lengths` report), by the box's name (Ali, 2026-11-24,
 * inventory-tng-uwi3). */
export const countWholeLeftMessage = msg`{box}: count whole pieces left.`;

/** What the page says of `reason`; of no_answer, as the browser is
 * `online` or not; a refusal's problems naming the open packages in
 * `boxes` (Summary.boxes) by name where it can. */
export function noteOf(
  reason: Reason,
  online = true,
  boxes: Summary["boxes"] = [],
): Note {
  switch (reason.code) {
    case "no_answer":
      return { bold: [say(online ? noAnswerMessage : offlineMessage)] };
    case "unavailable":
      return { bold: [say(unavailableMessage)] };
    case "must_upgrade":
      return { bold: [say(mustUpgradeMessage)] };
    case "key_reused":
      return { bold: [say(keyReusedMessage)] };
    case "recorded_elsewhere":
      return { bold: [say(someNotRecordedMessage)] };
    case "unexpected": {
      const { status, tries } = reason;
      return {
        bold: [
          tries >= REPORT_AFTER
            ? say(keepsFailingMessage, { status, tries })
            : say(unexpectedMessage, { status }),
        ],
      };
    }
    case "not_registered":
      return {
        bold: [
          `${say(notRegistered[reason.why])} ${say(registerToSendMessage)}`,
        ],
      };
    case "refused":
      return {
        bold: [say(notRecordedMessage)],
        problems: reason.problems.map((problem) => problemSaid(problem, boxes)),
      };
  }
}

/** One of a 422's problems: what it names, then why, in the page's words
 * for its kind; a fraction left in a box of pieces by the box's name, from
 * `boxes`, once known. */
function problemSaid(
  { names, kind }: Problem,
  boxes: NonNullable<Summary["boxes"]>,
): Said {
  const why = problemWords(kind);
  if (names === null) {
    return [why];
  }
  const box = names.of === "lengths" ? boxes[names.n - 1] : undefined;
  if (kind === "not_whole" && typeof box === "string") {
    return sayParts(countWholeLeftMessage, { box: { quoted: box } });
  }
  const where = names.of === "line" ? onLineMessage : onReport[names.of];
  return [say(where, { n: names.n, why })];
}

/** Why, for a problem of `kind`: the page's words for it, or, for one it
 * has none for, notAcceptedMessage. */
export function problemWords(kind: string): string {
  return say(problemMessage(kind));
}
