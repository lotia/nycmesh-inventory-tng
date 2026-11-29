/**
 * The server's limits, as its schema gives them (openapi-limits.ts, read
 * as the page is built), so the pages check what the server checks without
 * copying a number: a batch past one is never queued, and a report past
 * one would be refused whole. A limit the schema does not carry stays a
 * named constant on each side instead (scan/batch.ts AMOUNT_MAX).
 *
 * Only code Vite builds or tests can import it, as Vite supplies
 * __LIMITS__. A Playwright spec would read LIMITS in openapi-limits.ts.
 */
import type { LIMITS } from "./openapi-limits";

declare const __LIMITS__: typeof LIMITS;

/** The highest install number a batch takes. */
export const INSTALL_NUMBER_MAX = __LIMITS__.INSTALL_NUMBER_MAX;
/** Lines in a batch: a cart line may be several. */
export const LINES_MAX = __LIMITS__.LINES_MAX;
/** Batch keys a catalogue is asked about. */
export const KEYS_ASKED_MAX = __LIMITS__.KEYS_ASKED_MAX;
/** The most seconds an event takes, as scan_to_save's. */
export const SECONDS_MAX = __LIMITS__.SECONDS_MAX;
/** The most seconds a camera session takes to open. */
export const OPEN_SECONDS_MAX = __LIMITS__.OPEN_SECONDS_MAX;
/** The most labels of each kind a camera session counts. */
export const LABELS_MAX = __LIMITS__.LABELS_MAX;
