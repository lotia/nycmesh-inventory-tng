/**
 * Places and sizes measured in a page, compared with others measured
 * before. Engines lay out in fractions of a pixel, and Firefox measures
 * a box that has not moved a little differently each time (473.00006,
 * then 473.000015): two measurements are the same within a twentieth of
 * a pixel, far less than any box moved or resized by the page.
 */
import { expect } from "@playwright/test";

/** How far apart two measurements of one place may be, in pixels: for a
 * comparison made inside the page, where samePlace cannot run. */
export const SAME_PLACE_PX = 0.05;

/** expect.closeTo's digits after the point: within SAME_PLACE_PX. */
const A_TWENTIETH_OF_A_PIXEL = 1;

/** What a test measured: a number, or numbers in arrays and objects. */
type Measured =
  | number
  | null
  | undefined
  | Measured[]
  | { [key: string]: Measured };

/**
 * What toEqual takes to match `measured` again: each number in it within
 * a twentieth of a pixel, anything else as it is.
 */
export function samePlace(measured: Measured): unknown {
  if (typeof measured === "number") {
    return expect.closeTo(measured, A_TWENTIETH_OF_A_PIXEL);
  }
  if (Array.isArray(measured)) {
    return measured.map(samePlace);
  }
  if (measured === null || measured === undefined) {
    return measured;
  }
  return Object.fromEntries(
    Object.entries(measured).map(([key, value]) => [key, samePlace(value)]),
  );
}
