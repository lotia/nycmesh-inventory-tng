/** A small catalogue for the tests. Never bundled. */
import type { Catalogue, Item } from "../scan/cart";
import type { Offered } from "../scan/offered";

export const radio: Item = {
  id: 100,
  name: "LiteBeam 5AC",
  unit: "each",
  category: "Radios",
  manufacturer: "Ubiquiti",
  partNumber: "LBE-5AC-Gen2",
  oldCode: "LB5",
  searchText: "LiteBeam 5AC Ubiquiti LBE-5AC-Gen2 LB5 Radios",
  aliases: [],
  packages: [
    {
      id: 1000,
      name: "Box",
      size: "4.000",
      trackOpened: false,
      retired: false,
      shortBelow: null,
      sealed: [{ locationId: 10, count: 2 }],
    },
  ],
  retired: false,
  retiredPackages: [],
};

export const cable: Item = {
  id: 101,
  name: "Cat6 cable",
  unit: "m",
  category: "Cables",
  manufacturer: null,
  partNumber: null,
  oldCode: null,
  searchText: "Cat6 cable Cables",
  aliases: [],
  packages: [
    {
      id: 1001,
      name: "Spool",
      size: "305.000",
      trackOpened: true,
      retired: false,
      shortBelow: null,
      sealed: [
        { locationId: 10, count: 3 },
        { locationId: 12, count: 1 },
      ],
    },
  ],
  retired: false,
  retiredPackages: [],
};

/** Accented, its text folded as the server does (models.search_text.fold). */
const cafe: Item = {
  ...cable,
  id: 102,
  name: "Café Łódź patch",
  category: "Câbles",
  searchText: "Cafe Lodz patch Cables",
  packages: [],
};

export const testCatalogue: Catalogue = {
  settings: { nameCheckMinutes: 15 },
  volunteers: [
    { id: 1, name: "Ada" },
    { id: 2, name: "Grace" },
  ],
  locations: [
    { id: 10, name: "Hub", kind: "store", parentId: null },
    { id: 11, name: "Shelf A", kind: "area", parentId: 10 },
    { id: 12, name: "Van", kind: "vehicle", parentId: null },
  ],
  items: [radio, cable],
  openPackages: [],
  // Retired with none left: named only.
  retiredItems: [
    {
      id: 103,
      name: "NanoStation M5",
      unit: "each",
      packages: [{ id: 1003, name: "Pair", size: "2.000" }],
    },
  ],
  saved: [],
  readingRules: [],
  labels: [
    { code: "K7QX2M", itemId: 101, packageId: 1001, locationId: null },
    { code: "B3ZT9W", itemId: 100, packageId: null, locationId: null },
    { code: "S4HELF", itemId: null, packageId: null, locationId: 11 },
  ],
};

/** The catalogue, and the accented item. */
export const withCafe: Catalogue = {
  ...testCatalogue,
  items: [...testCatalogue.items, cafe],
};

type OpenPackage = Catalogue["openPackages"][number];

/** A spool of the cable open at the hub, as the catalogue lists one, with
 * `fields` changed. */
export function openSpool(fields: Partial<OpenPackage> = {}): OpenPackage {
  return {
    id: 5,
    key: "11111111-1111-4111-8111-111111111111",
    itemId: 101,
    packageId: 1001,
    packageName: "Spool",
    locationId: 10,
    openedAt: "2026-11-03T10:00:00Z",
    left: "120.000",
    shortBelow: null,
    ...fields,
  };
}

/** Item 101's open spool `id` at place 10, `left` in thousandths. */
export const openAt = (
  id: number,
  left: number,
  fields: Partial<Offered> = {},
): Offered => ({
  id,
  key: `open-${id}`,
  itemId: 101,
  packageId: 1001,
  packageName: "Spool",
  locationId: 10,
  openedAt: "2026-11-03T10:00:00Z",
  left,
  shortBelow: null,
  ...fields,
});
