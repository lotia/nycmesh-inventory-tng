import { afterEach, describe, expect, test, vi } from "vitest";
import openapi from "../api/generated/openapi.json";
import { HOUR_MS } from "./durations";
import { HTTP_STATUS } from "./http-status";

// Each callback the page gives web-vitals, by the vital it reports.
const vitals = vi.hoisted(() => new Map<string, (metric: object) => void>());
vi.mock("web-vitals", () => ({
  // biome-ignore lint/style/useNamingConvention: web-vitals' export, named by web-vitals
  onLCP: (report: (metric: object) => void) => vitals.set("LCP", report),
  // biome-ignore lint/style/useNamingConvention: web-vitals' export, named by web-vitals
  onINP: (report: (metric: object) => void) => vitals.set("INP", report),
  // biome-ignore lint/style/useNamingConvention: web-vitals' export, named by web-vitals
  onCLS: (report: (metric: object) => void) => vitals.set("CLS", report),
}));

import {
  type Event,
  FLUSH_AT,
  KINDS,
  PATH,
  PER_HOUR_IN_ALL,
  perHour,
  Telemetry,
} from "./telemetry";

const retry: Event = { kind: "outbox_retry", reason: "no_answer" };

test("KINDS names every kind of event the server takes, once", () => {
  const { mapping } =
    openapi.components.schemas.Report.properties.events.items.discriminator;
  expect([...KINDS].sort()).toEqual(Object.keys(mapping).sort());
});

/** What stops each test's Telemetry listening, so no other test's events
 * reach it. */
const stops: (() => void)[] = [];
afterEach(() => {
  for (const stop of stops.splice(0)) {
    stop();
  }
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function started(telemetry: Telemetry, page: "scan" | "register" = "scan") {
  stops.push(telemetry.start(page));
  return telemetry;
}

/** A Telemetry whose reports are kept here, as the events in each. */
function kept(): { telemetry: Telemetry; reports: Promise<Event[]>[] } {
  const reports: Promise<Event[]>[] = [];
  const telemetry = new Telemetry((body) =>
    reports.push(body.text().then((text) => JSON.parse(text).events)),
  );
  return { telemetry, reports };
}

describe("reporting", () => {
  test("nothing is kept or sent before the page starts it", () => {
    const { telemetry, reports } = kept();
    telemetry.record(retry);
    telemetry.flush();
    expect(reports).toEqual([]);
  });

  test("events wait, and go together when enough are waiting", async () => {
    const { telemetry, reports } = kept();
    started(telemetry, "scan");
    for (let i = 1; i < FLUSH_AT; i++) {
      telemetry.record(retry);
    }
    expect(reports).toEqual([]);
    telemetry.record(retry);
    expect(reports).toHaveLength(1);
    expect(await reports[0]).toHaveLength(FLUSH_AT);
  });

  test("what waits goes when the page is hidden or left", async () => {
    const { telemetry, reports } = kept();
    started(telemetry, "register");
    telemetry.record(retry);
    // Shown again: nothing goes.
    document.dispatchEvent(new Event("visibilitychange"));
    expect(reports).toEqual([]);
    Object.defineProperty(document, "visibilityState", {
      value: "hidden",
      configurable: true,
    });
    document.dispatchEvent(new Event("visibilitychange"));
    // Back to the document's own.
    Reflect.deleteProperty(document, "visibilityState");
    telemetry.record(retry);
    window.dispatchEvent(new Event("pagehide"));
    expect(await Promise.all(reports)).toEqual([[retry], [retry]]);
  });

  test("a page's errors are reported, saying only that one happened", async () => {
    const { telemetry, reports } = kept();
    started(telemetry, "scan");
    window.dispatchEvent(new Event("error"));
    window.dispatchEvent(new Event("unhandledrejection"));
    telemetry.flush();
    expect(await reports[0]).toEqual([
      { kind: "error", page: "scan", source: "error" },
      { kind: "error", page: "scan", source: "unhandledrejection" },
    ]);
  });

  test("a page sends perHour's sum an hour at most, however many come", async () => {
    const { telemetry, reports } = kept();
    started(telemetry);
    const each: Event[] = [
      {
        kind: "web_vital",
        page: "scan",
        name: "LCP",
        value: 900,
        rating: "good",
      },
      { kind: "error", page: "scan", source: "error" },
      retry,
      { kind: "scan_to_save", seconds: 30 },
      { kind: "out_of_date", learned: "server" },
      { kind: "older_storage", held: "cart", action: "found" },
      { kind: "cart_discarded" },
      { kind: "line_removed" },
      { kind: "removal_undone" },
      { kind: "back_to_camera" },
      { kind: "difference_added", how: "tap" },
      { kind: "rest_put_back" },
      { kind: "other_separator", separator: "point" },
      {
        kind: "camera_session",
        outcome: "opened",
        decoder: "native",
        openSeconds: 1,
        seconds: 60,
        labels: { item: 1, package: 0, place: 0, unknown: 0 },
      },
    ];
    expect(each.map((event) => event.kind)).toEqual(KINDS);
    for (const event of each) {
      for (let i = 0; i <= PER_HOUR_IN_ALL; i++) {
        telemetry.record(event);
      }
    }
    telemetry.flush();
    expect((await Promise.all(reports)).flat()).toHaveLength(PER_HOUR_IN_ALL);
  });

  test("each kind's share is as decided", () => {
    // The build events (out_of_date, older_storage) were added beside
    // scan_to_save's and web_vital's shares, not taken from them: a busy hub
    // tablet saves many, and a page loaded three times an hour reports each.
    // cart_discarded's share was added the same way; difference_added's was
    // taken from scan_to_save's (Ali, inventory-tng-0gg).
    expect(perHour("scan_to_save")).toBe(18);
    expect(perHour("difference_added")).toBe(2);
    expect(perHour("web_vital")).toBe(10);
    // Errors 10 and camera sessions 20 (Ali, inventory-tng-8i4.63).
    expect(perHour("error")).toBe(10);
    expect(perHour("camera_session")).toBe(20);
  });

  test("each kind has its own share an hour, so none crowds out the rest", async () => {
    let now = 0;
    const reports: Promise<Event[]>[] = [];
    const telemetry = new Telemetry(
      (body) =>
        reports.push(body.text().then((text) => JSON.parse(text).events)),
      () => now,
    );
    started(telemetry);
    const error: Event = { kind: "error", page: "scan", source: "error" };
    // Offline all hour: retries use up their share, and only theirs.
    for (let i = 0; i < perHour("outbox_retry") * 3; i++) {
      telemetry.record(retry);
    }
    telemetry.record(error);
    telemetry.flush();
    const kinds = async () =>
      (await Promise.all(reports)).flat().map((e) => e.kind);
    expect(
      (await kinds()).filter((kind) => kind === "outbox_retry"),
    ).toHaveLength(perHour("outbox_retry"));
    expect(await kinds()).toContain("error");
    // An hour on, each kind has its share again.
    now += HOUR_MS;
    telemetry.record(retry);
    telemetry.flush();
    expect(
      (await kinds()).filter((kind) => kind === "outbox_retry"),
    ).toHaveLength(perHour("outbox_retry") + 1);
  });
});

test("each Web Vital is reported with its page and rating", async () => {
  const { telemetry, reports } = kept();
  started(telemetry, "register");
  vitals.get("LCP")?.({ name: "LCP", value: 900, rating: "good", id: "x" });
  vitals.get("INP")?.({ name: "INP", value: 300, rating: "needs-improvement" });
  vitals.get("CLS")?.({ name: "CLS", value: 0.3, rating: "poor" });
  telemetry.flush();
  expect(await reports[0]).toEqual([
    {
      kind: "web_vital",
      page: "register",
      name: "LCP",
      value: 900,
      rating: "good",
    },
    {
      kind: "web_vital",
      page: "register",
      name: "INP",
      value: 300,
      rating: "needs-improvement",
    },
    {
      kind: "web_vital",
      page: "register",
      name: "CLS",
      value: 0.3,
      rating: "poor",
    },
  ]);
});

describe("sending", () => {
  test("by sendBeacon, to this origin", () => {
    const beacon = vi.fn(() => true);
    vi.stubGlobal("navigator", { sendBeacon: beacon });
    const telemetry = new Telemetry();
    started(telemetry, "scan");
    telemetry.record(retry);
    telemetry.flush();
    expect(beacon).toHaveBeenCalledWith(PATH, expect.any(Blob));
  });

  test("by a fetch that outlives the page where there is no beacon", () => {
    const sent = vi.fn(() =>
      Promise.resolve(new Response(null, { status: HTTP_STATUS.noContent })),
    );
    vi.stubGlobal("navigator", {});
    vi.stubGlobal("fetch", sent);
    const telemetry = new Telemetry();
    started(telemetry, "scan");
    telemetry.record(retry);
    telemetry.flush();
    expect(sent).toHaveBeenCalledWith(
      PATH,
      expect.objectContaining({ method: "POST", keepalive: true }),
    );
  });
});
