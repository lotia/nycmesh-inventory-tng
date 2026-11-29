import { expect, test } from "vitest";
import { testCatalogue } from "../testing/catalogue";
import { readLabel } from "./label-codes";

test("a label names an item, a package of one, or a place", () => {
  expect(readLabel(testCatalogue, "B3ZT9W")).toEqual({
    kind: "item",
    itemId: 100,
  });
  expect(readLabel(testCatalogue, " k7qx2m\n")).toEqual({
    kind: "item",
    itemId: 101,
    packageId: 1001,
  });
  expect(readLabel(testCatalogue, "S4HELF")).toEqual({
    kind: "place",
    locationId: 11,
  });
  // An item's old code reads as its label does.
  expect(readLabel(testCatalogue, "lb5")).toEqual({
    kind: "item",
    itemId: 100,
  });
});

test("a label's digits typed in another script are its digits", () => {
  expect(readLabel(testCatalogue, "B٣ZT٩W")).toEqual({
    kind: "item",
    itemId: 100,
  });
});

test("a code the catalogue lacks says so, as read", () => {
  expect(readLabel(testCatalogue, "https://docs.google.com/forms/x")).toEqual({
    kind: "unknown",
    code: "HTTPS://DOCS.GOOGLE.COM/FORMS/X",
  });
});

test("a label that names nothing reads as unknown", () => {
  const catalogue = {
    ...testCatalogue,
    labels: [
      { code: "N0THNG", itemId: null, packageId: null, locationId: null },
    ],
  };
  expect(readLabel(catalogue, "N0THNG")).toEqual({
    kind: "unknown",
    code: "N0THNG",
  });
});
