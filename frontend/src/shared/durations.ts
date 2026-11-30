/**
 * Milliseconds in a second, a minute, an hour and a day, as Date.now() and
 * timers count: the one place each is written.
 */

/** Milliseconds in a second. */
export const SECOND_MS = 1000;
/** Milliseconds in a minute. */
export const MINUTE_MS = 60 * SECOND_MS;
/** Milliseconds in an hour. */
export const HOUR_MS = 60 * MINUTE_MS;
/** Milliseconds in a day, as Date.UTC counts them. */
export const DAY_MS = 24 * HOUR_MS;
