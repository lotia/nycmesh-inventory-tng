/**
 * What one session of the scan page's camera reports (inventory-tng-8i4.63,
 * docs/decisions/0006): how it ended, the decoder that read, how long the
 * camera took to open, how long it stayed open, and the labels it read by
 * kind. Nothing names a label, an item or a place.
 *
 * One report a session, sent at once as the camera closes or is refused,
 * and as the page is hidden or left with it open, since a page may not come
 * back. Shown again with the camera open, what follows is a session of its
 * own, `resumed`.
 */
import type { Schemas } from "../api/client";
import { SECOND_MS } from "../shared/durations";
import { SECONDS_MAX, type Telemetry, telemetry } from "../shared/telemetry";
import { DecoderUnavailable } from "./camera";
import type { DecoderKind } from "./decoder";
import type { Scanned } from "./label-codes";

type CameraSession = Schemas["CameraSession"];
export type Outcome = CameraSession["outcome"];
/** How a camera that could not be used ended: the one classification the
 * report sends and the volunteer's words are chosen from (Scanner). */
export type Refused = Exclude<Outcome, "opened" | "resumed" | "cancelled">;
export type LabelKind = keyof Schemas["LabelsRead"];

/** The most seconds to open the backend takes
 * (page_telemetry_api.OPEN_SECONDS_MAX): a number past it would have the
 * whole report refused. */
export const OPEN_SECONDS_MAX = 120;
/** The most labels of each kind the backend takes
 * (page_telemetry_api.LABELS_MAX), for the same reason. */
export const LABELS_MAX = 10_000;

/** What a label read names, as counted: a package's own label apart from
 * its item's. */
export function labelKind(read: Scanned): LabelKind {
  if (read.kind === "item") {
    return read.packageId === undefined ? "item" : "package";
  }
  return read.kind;
}

/** Why the camera could not be used, as the report says it. */
export function outcomeOf(error: unknown): Refused {
  if (error instanceof DecoderUnavailable) {
    return "decoder_failed";
  }
  // No camera at all off HTTPS and localhost: mediaDevices is missing.
  if (globalThis.isSecureContext === false) {
    return "insecure";
  }
  if (!(error instanceof DOMException)) {
    return "other";
  }
  switch (error.name) {
    case "NotAllowedError":
    case "SecurityError":
      return "not_allowed";
    case "NotFoundError":
    case "OverconstrainedError":
      return "not_found";
    case "NotReadableError":
    case "AbortError":
      return "in_use";
    default:
      return "other";
  }
}

type Unsent = Omit<CameraSession, "kind" | "decoder" | "seconds">;

const none = (): Schemas["LabelsRead"] => ({
  item: 0,
  package: 0,
  place: 0,
  unknown: 0,
});

/** One camera session's report, from asking for the camera on. */
export class CameraReport {
  /** When this session began: the camera asked for, or the page shown
   * again. */
  private from: number;
  private decoder: CameraSession["decoder"] = "none";
  /** What is not sent yet: nothing before the camera opens or is refused,
   * nor once sent. */
  private unsent: Unsent | null = null;
  /** Sent as the page was hidden with the camera open. */
  private hiddenOpen = false;

  constructor(
    private readonly to: Telemetry = telemetry,
    // Monotonic, so a clock put back never makes a time below zero, which
    // would have the whole report refused.
    private readonly now: () => number = () => performance.now(),
  ) {
    this.from = now();
  }

  opened(decoder: DecoderKind): void {
    this.decoder = decoder;
    this.unsent = {
      outcome: "opened",
      open_seconds: Math.min(this.since(this.from), OPEN_SECONDS_MAX),
      labels: none(),
    };
  }

  refused(outcome: Refused): void {
    this.ended(outcome);
  }

  /** Closed while the camera was opening, and so not opened: the browser
   * then says why it stopped, which is no refusal. */
  cancelled(): void {
    this.ended("cancelled");
  }

  read(kind: LabelKind): void {
    if (this.unsent !== null) {
      const { labels } = this.unsent;
      labels[kind] = Math.min(labels[kind] + 1, LABELS_MAX);
    }
  }

  /** The page hidden or left: sent now, as it may not come back. */
  hidden(): void {
    this.hiddenOpen ||= this.unsent !== null;
    this.send();
  }

  /** The page shown again: a session of its own, if the camera was open. */
  shown(): void {
    if (!this.hiddenOpen) {
      return;
    }
    this.hiddenOpen = false;
    this.from = this.now();
    this.unsent = { outcome: "resumed", labels: none() };
  }

  closed(): void {
    this.hiddenOpen = false;
    this.send();
  }

  private ended(outcome: Outcome): void {
    this.unsent = { outcome, labels: none() };
    this.send();
  }

  private send(): void {
    if (this.unsent === null) {
      return;
    }
    const unsent = this.unsent;
    this.unsent = null;
    this.to.record({
      kind: "camera_session",
      ...unsent,
      decoder: this.decoder,
      seconds: Math.min(this.since(this.from), SECONDS_MAX),
    });
    this.to.flush();
  }

  private since(from: number): number {
    return Math.max(this.now() - from, 0) / SECOND_MS;
  }
}
