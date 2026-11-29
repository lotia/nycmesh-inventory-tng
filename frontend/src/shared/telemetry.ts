/**
 * What the pages tell the backend about themselves (docs/decisions/0006):
 * how they fare and what volunteers do on them. No OpenTelemetry here:
 * events go to POST /api/telemetry on this origin, whose schema is the list
 * of what may be sent, and the backend turns them into metrics. Nothing names a volunteer, an item or a place, and an error
 * sends only that one happened.
 *
 * Events wait in memory and go together: when FLUSH_AT are waiting, and
 * when the page is hidden or left, by sendBeacon, which outlives the page;
 * a camera session's report goes at once (scan/camera-report.ts).
 * Each kind has its own budget an hour (perHour), so a loop of errors
 * cannot flood the server, retries while offline cannot crowd out the
 * rest, and a scan page left open all day still reports.
 * Nothing is sent until start(), which only the pages' entry points call.
 */
import { onCLS, onINP, onLCP } from "web-vitals";
import type { Schemas } from "../api/client";
import { HOUR_MS } from "./durations";

/** Where events are sent (page_telemetry_api.PATH, under /api). */
export const PATH = "/api/telemetry";
/** How many events wait in memory before they are sent together. */
export const FLUSH_AT = 10;
/** Each kind's budget an hour, which perHour gives. */
const WEB_VITAL_PER_HOUR = 10;
const ERROR_PER_HOUR = 10;
const OUTBOX_RETRY_PER_HOUR = 10;
/** Gave part of its share to difference_added (Ali, inventory-tng-0gg,
 * 2026-11-15). */
const SCAN_TO_SAVE_PER_HOUR = 18;
/** Once a tab, or twice, then too old (build.ts). */
const OUT_OF_DATE_PER_HOUR = 2;
/** Once a load for each of saves and a cart an older build left, and once
 * for each put back in the cart, by a tap or not, discarded, or a line of
 * one discarded (scan/older-builds.ts): past its share, the hour's rest are
 * not counted. */
const OLDER_STORAGE_PER_HOUR = 4;
/** A volunteer starting again; more than its share an hour is no new
 * news. */
const CART_DISCARDED_PER_HOUR = 4;
/** Added beside the rest, not taken from them (inventory-tng-5uy): a line
 * removed is common, and Undo's own share keeps it from being crowded out
 * by removals. */
const LINE_REMOVED_PER_HOUR = 6;
const REMOVAL_UNDONE_PER_HOUR = 4;
/** Back to camera (inventory-tng-fdnt), added beside the rest, not taken
 * from them. */
const BACK_TO_CAMERA_PER_HOUR = 4;
/** Rare: a cart recorded in two tabs, changed in one. */
const DIFFERENCE_ADDED_PER_HOUR = 2;
/** Rare: a batch refused for some of its lines (inventory-tng-clvh), added
 * beside the rest, not taken from them. */
const REST_PUT_BACK_PER_HOUR = 2;
/** A box refused for the decimal separator the page does not use, as
 * Record is tapped (inventory-tng-qnwz), added beside the rest, not taken
 * from them. */
const OTHER_SEPARATOR_PER_HOUR = 4;
/** One a camera session (Ali, inventory-tng-8i4.63, 2026-11-19), added
 * beside the rest, not taken from them. */
const CAMERA_SESSION_PER_HOUR = 20;

/** How many of each kind a page sends an hour, perHourInAll in all,
 * under the server's limit (RATE_LIMIT_PAGE_REPORTS). */
export function perHour(kind: Event["kind"]): number {
  switch (kind) {
    case "web_vital":
      return WEB_VITAL_PER_HOUR;
    case "error":
      return ERROR_PER_HOUR;
    case "outbox_retry":
      return OUTBOX_RETRY_PER_HOUR;
    case "scan_to_save":
      return SCAN_TO_SAVE_PER_HOUR;
    case "out_of_date":
      return OUT_OF_DATE_PER_HOUR;
    case "older_storage":
      return OLDER_STORAGE_PER_HOUR;
    case "cart_discarded":
      return CART_DISCARDED_PER_HOUR;
    case "line_removed":
      return LINE_REMOVED_PER_HOUR;
    case "removal_undone":
      return REMOVAL_UNDONE_PER_HOUR;
    case "back_to_camera":
      return BACK_TO_CAMERA_PER_HOUR;
    case "difference_added":
      return DIFFERENCE_ADDED_PER_HOUR;
    case "rest_put_back":
      return REST_PUT_BACK_PER_HOUR;
    case "other_separator":
      return OTHER_SEPARATOR_PER_HOUR;
    case "camera_session":
      return CAMERA_SESSION_PER_HOUR;
  }
}
/** Every kind of event the server takes, once each: a test checks them
 * against its schema. */
export const KINDS = [
  "web_vital",
  "error",
  "outbox_retry",
  "scan_to_save",
  "out_of_date",
  "older_storage",
  "cart_discarded",
  "line_removed",
  "removal_undone",
  "back_to_camera",
  "difference_added",
  "rest_put_back",
  "other_separator",
  "camera_session",
] as const satisfies readonly Event["kind"][];
/** How many a page sends an hour in all: perHour's sum, never written
 * out. */
export const perHourInAll = KINDS.reduce((sum, kind) => sum + perHour(kind), 0);
/** As POST /api/telemetry takes them: its schema is the list. */
export type Event = Schemas["Report"]["events"][number];
type Page = Schemas["PageError"]["page"];
type Send = (body: Blob) => void;

/** By sendBeacon, or by a fetch that outlives the page where there is none;
 * a report that cannot go is dropped. */
function beacon(body: Blob): void {
  if (navigator.sendBeacon?.(PATH, body)) {
    return;
  }
  void fetch(PATH, { method: "POST", body, keepalive: true }).catch(() => {});
}

export class Telemetry {
  private page: Page | null = null;
  private waiting: Event[] = [];
  /** This hour's events of each kind, and when the hour began. */
  private recorded = new Map<Event["kind"], number>();
  private hourFrom = 0;

  constructor(
    private readonly send: Send = beacon,
    private readonly now: () => number = Date.now,
  ) {}

  /** Report from now on, as `page`; what was recorded before is dropped.
   * Returns what stops listening to the page (the Web Vitals aside, which
   * report once each). */
  start(page: Page, target: Window = window): () => void {
    this.page = page;
    // Each of LCPMetric, INPMetric and CLSMetric is one of these.
    const vital = ({
      name,
      value,
      rating,
    }: Omit<Schemas["WebVital"], "kind" | "page">) =>
      this.record({ kind: "web_vital", page, name, value, rating });
    onLCP(vital);
    onINP(vital);
    onCLS(vital);
    const listening = new AbortController();
    const { signal } = listening;
    for (const source of ["error", "unhandledrejection"] as const) {
      target.addEventListener(
        source,
        () => this.record({ kind: "error", page, source }),
        { signal },
      );
    }
    target.document.addEventListener(
      "visibilitychange",
      () => {
        if (target.document.visibilityState === "hidden") {
          this.flush();
        }
      },
      { signal },
    );
    target.addEventListener("pagehide", () => this.flush(), { signal });
    return () => listening.abort();
  }

  record(event: Event): void {
    if (this.page === null) {
      return;
    }
    const now = this.now();
    if (now - this.hourFrom >= HOUR_MS) {
      this.recorded.clear();
      this.hourFrom = now;
    }
    const recorded = this.recorded.get(event.kind) ?? 0;
    if (recorded >= perHour(event.kind)) {
      return;
    }
    this.recorded.set(event.kind, recorded + 1);
    this.waiting.push(event);
    if (this.waiting.length >= FLUSH_AT) {
      this.flush();
    }
  }

  flush(): void {
    if (this.waiting.length === 0) {
      return;
    }
    const events = this.waiting;
    this.waiting = [];
    this.send(
      new Blob([JSON.stringify({ events })], { type: "application/json" }),
    );
  }
}

/** The one every page on this browser reports through. */
export const telemetry = new Telemetry();
