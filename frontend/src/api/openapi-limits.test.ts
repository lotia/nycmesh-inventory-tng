import { describe, expect, test } from "vitest";
import openapi from "./generated/openapi.json";
import * as limits from "./limits";
import { bound, LIMITS, shared } from "./openapi-limits";

describe("the server's limits", () => {
  test("each read from the schema reaches the pages, by the same name", () => {
    const camel = (name: string) =>
      name.toLowerCase().replace(/_(.)/g, (_, letter) => letter.toUpperCase());
    expect(
      Object.fromEntries(
        Object.entries(limits).map(([name, limit]) => [camel(name), limit]),
      ),
    ).toEqual(LIMITS);
  });

  test("a bound is read from a field's schema, or from its anyOf", () => {
    const { Batch } = openapi.components.schemas;
    expect(bound("Batch", "lines", "maxItems")).toBe(
      Batch.properties.lines.maxItems,
    );
    expect(bound("Batch", "installNumber", "maximum")).toBe(
      Batch.properties.installNumber.anyOf[0]?.maximum,
    );
  });

  test("a field without the bound fails, naming it", () => {
    expect(() => bound("Batch", "kind", "maximum")).toThrow(
      "Batch.kind has no maximum in openapi.json",
    );
  });

  test("a limit several fields share fails when they differ", () => {
    expect(shared("SOME_MAX", 3, 3)).toBe(3);
    expect(() => shared("SOME_MAX", 3, 4)).toThrow(
      "SOME_MAX is not one bound in openapi.json: 3,4",
    );
  });
});
