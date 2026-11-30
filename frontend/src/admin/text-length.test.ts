import { expect, test } from "vitest";
import { characters } from "./text-length";
import shared from "./text-length-cases.json";

test.each(shared.cases)("$typed, as the server counts it", (each) => {
  expect(characters(each.typed, { canonical: true })).toBe(each.canonical);
  expect(characters(each.typed)).toBe(each.asTyped);
  expect(characters(each.typed, { unstripped: true })).toBe(each.unstripped);
});
