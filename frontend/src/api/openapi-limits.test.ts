import { describe, expect, test } from "vitest";
import * as limits from "./limits";
import openapi from "./openapi.json";
import { bound, LIMITS } from "./openapi-limits";

describe("the server's limits", () => {
  test("each read from the schema reaches the pages, by the same name", () => {
    expect({ ...limits }).toEqual(LIMITS);
  });

  test("a bound is read from a field's schema, or from its anyOf", () => {
    const { Batch } = openapi.components.schemas;
    expect(bound("Batch", "lines", "maxItems")).toBe(
      Batch.properties.lines.maxItems,
    );
    expect(bound("Batch", "install_number", "maximum")).toBe(
      Batch.properties.install_number.anyOf[0]?.maximum,
    );
  });

  test("a field without the bound fails, naming it", () => {
    expect(() => bound("Batch", "kind", "maximum")).toThrow(
      "Batch.kind has no maximum in openapi.json",
    );
  });
});
