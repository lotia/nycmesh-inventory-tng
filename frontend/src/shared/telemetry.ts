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
 * Each kind has its own budget an hour (PER_HOUR), so a loop of errors
 * cannot flood the server, retries while offline cannot crowd out the
 * rest, and a scan page left open all day still reports.
 * Nothing is sent until start(), which only the pages' entry points call.
 */
import { onCLS, onINP, onLCP } from "web-vitals";
import type { Schemas } from "../api/client";

/** Where events are sent (page_telemetry_api.PATH, under /api). */
export const PATH = "/api/telemetry";
/** How many events wait in memory before they are sent together. */
export const FLUSH_AT = 10;
/** How many of each kind a page sends an hour, PER_HOUR_IN_ALL in all,
 * under the server's limit (RATE_LIMIT_PAGE_REPORTS). */
export const PER_HOUR: Record<Event["kind"], number> = {
  web_vital: 10,
  error: 10,
  outbox_retry: 10,
  // Gave part of its share to difference_added (Ali, inventory-tng-0gg,
  // 2026-11-15).
  scan_to_save: 18,
  // Once a tab, or twice, then too old (build.ts); once a load for each
  // of saves and a cart an older build left, and once for each put back in
  // the cart, by a tap or not, discarded, or a line of one discarded
  // (scan/older-builds.ts): past each one's share, the hour's rest are not
  // counted.
  out_of_date: 2,
  older_storage: 4,
  // A volunteer starting again; more than its share an hour is no new news.
  cart_discarded: 4,
  // Added beside the rest, not taken from them (inventory-tng-5uy): a line
  // removed is common, and Undo's own share keeps it from being crowded
  // out by removals.
  line_removed: 6,
  removal_undone: 4,
  // Back to camera (inventory-tng-fdnt), added beside the rest, not taken
  // from them.
  back_to_camera: 4,
  // Rare: a cart recorded in two tabs, changed in one.
  difference_added: 2,
  // Rare: a batch refused for some of its lines (inventory-tng-clvh),
  // added beside the rest, not taken from them.
  rest_put_back: 2,
  // A box refused for the decimal separator the page does not use, as
  // Record is tapped (inventory-tng-qnwz), added beside the rest, not
  // taken from them.
  other_separator: 4,
  // One a camera session (Ali, inventory-tng-8i4.63, 2026-11-19), added
  // beside the rest, not taken from them.
  camera_session: 20,
};
/** How many a page sends an hour in all: PER_HOUR's sum, never written
 * out. */
export const PER_HOUR_IN_ALL = Object.values(PER_HOUR).reduce(
  (sum, n) => sum + n,
  0,
);
/** Milliseconds in an hour: PER_HOUR's budgets start again each. */
export const HOUR_MS = 3_600_000;
/** Milliseconds in a second: the backend takes times in seconds. */
export const SECOND_MS = 1000;
/** The most seconds the backend takes in an event, as scan_to_save's
 * (page_telemetry_api.SECONDS_MAX): an event outside its bounds would have the
 * whole report refused. */
export const SECONDS_MAX = 86_400;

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
    if (recorded >= PER_HOUR[event.kind]) {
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
