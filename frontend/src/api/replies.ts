/**
 * What the API's replies must look like before the pages use them, checked
 * with Valibot (decision 0010). The generated types say what the server
 * promises; these check what arrived. types.typecheck.ts proves that each
 * matches its generated type exactly, so the two cannot drift apart. One
 * exception: BuildTooOldReply.
 */
import * as v from "valibot";

/** A row's id. */
export const id = v.pipe(v.number(), v.integer());

export const Registered = v.object({ deviceId: id });

export const CodeRefusedReply = v.object({
  reason: v.picklist(["unknown", "expired", "used_up", "revoked"]),
});

export const RateLimitedReply = v.object({ reason: v.literal("rate_limited") });

export const DeviceRefusedReply = v.object({
  reason: v.picklist(["unregistered", "revoked"]),
});

/** A line of the transaction recorded under a batch's key, as a batch
 * sends one (backend scan/batch_schemas.RecordedLine). */
export const RecordedLine = v.object({
  itemId: id,
  quantity: v.string(),
  packageId: v.nullable(id),
  packageSize: v.nullable(v.string()),
  openPackageKey: v.nullable(v.pipe(v.string(), v.uuid())),
  whole: v.nullable(v.boolean()),
  /** The unit it was recorded in. */
  unit: v.string(),
});

/** The transaction recorded under a batch's key, as a batch sends one,
 * with its id (backend scan/batch_schemas.RecordedBatch). */
export const RecordedBatch = v.object({
  transactionId: id,
  kind: v.picklist(["move", "receipt", "install", "open", "report"]),
  volunteerId: id,
  fromLocationId: v.nullable(id),
  toLocationId: v.nullable(id),
  installNumber: v.nullable(id),
  lines: v.array(RecordedLine),
  usedUp: v.array(v.pipe(v.string(), v.uuid())),
  lengths: v.array(
    v.object({
      openPackageKey: v.pipe(v.string(), v.uuid()),
      left: v.string(),
      unit: v.string(),
    }),
  ),
});

/** The key was used for another batch: which, if a volunteer's batch
 * recorded it. A server from before inventory-tng-0gg sends none. */
export const KeyReusedReply = v.object({
  reason: v.literal("key_reused"),
  recorded: v.exactOptional(v.nullable(RecordedBatch)),
});

/** A batch from a build of the page older than the server takes: kept,
 * not refused (backend scan/page_builds.py). The one reply checked loosely, by
 * its reason alone (Ali, 2026-11-12, inventory-tng-op6): only a page older
 * than the server reads it, so a later server may add, drop or rename its
 * other fields without that page failing to recognise it and sending the
 * batch again for ever. */
export const BuildTooOldReply = v.looseObject({
  reason: v.literal("build_too_old"),
});

export const Saved = v.object({ transactionId: id });

/** FastAPI's 422, and the ledger's, which has the same shape: only the parts
 * the pages read are checked, where and of what kind, never the words
 * (backend scan/batch_schemas.BatchProblem). */
export const ValidationFailed = v.object({
  detail: v.array(
    v.looseObject({
      loc: v.array(v.union([v.string(), v.number()])),
      type: v.string(),
    }),
  ),
});

export const VolunteerEntry = v.object({ id, name: v.string() });

export const LocationEntry = v.object({
  id,
  name: v.string(),
  kind: v.string(),
  parentId: v.nullable(id),
});

export const PackageEntry = v.object({
  id,
  name: v.string(),
  size: v.string(),
  // Opening one makes an open package, followed, rather than loose units.
  trackOpened: v.boolean(),
  // Retired, with sealed ones left: taken, never received.
  retired: v.boolean(),
  // Too short to use, if set (OpenPackageEntry).
  shortBelow: v.nullable(v.string()),
  // The places with some sealed, and how many: where opening its item
  // opens it.
  sealed: v.array(
    v.object({ locationId: id, count: v.pipe(id, v.minValue(1)) }),
  ),
});

/** A package opened and followed, not reported used up (0020). */
export const OpenPackageEntry = v.object({
  id,
  key: v.pipe(v.string(), v.uuid()),
  itemId: id,
  packageId: id,
  // Its package's name: a retired one may no longer be in the catalogue.
  packageName: v.string(),
  locationId: id,
  openedAt: v.string(),
  // What is left on it, in the item's unit.
  left: v.string(),
  // Its package's too-short-to-use length, if set.
  shortBelow: v.nullable(v.string()),
});

/** A retired package with none sealed left: named, for what an older
 * build left, never offered. */
export const RetiredPackage = v.object({
  id,
  name: v.string(),
  size: v.string(),
});

export const ItemEntry = v.object({
  id,
  name: v.string(),
  unit: v.string(),
  category: v.string(),
  manufacturer: v.nullable(v.string()),
  partNumber: v.nullable(v.string()),
  oldCode: v.nullable(v.string()),
  // What it is found by, folded by the server: matched, never shown.
  searchText: v.string(),
  // Other names it is found by, as spelt: matched, never shown.
  aliases: v.array(v.string()),
  packages: v.array(PackageEntry),
  // Retired, with stock left: it may be taken, never received.
  retired: v.boolean(),
  // Its retired packages with none sealed left: named, never offered.
  retiredPackages: v.array(RetiredPackage),
});

/** A retired item with none left: named, for what an older build left,
 * never offered. */
export const RetiredItem = v.object({
  id,
  name: v.string(),
  unit: v.string(),
  packages: v.array(RetiredPackage),
});

export const LabelEntry = v.object({
  code: v.string(),
  itemId: v.nullable(id),
  packageId: v.nullable(id),
  locationId: v.nullable(id),
});

export const Catalogue = v.object({
  settings: v.object({ nameCheckMinutes: v.pipe(id, v.minValue(0)) }),
  volunteers: v.array(VolunteerEntry),
  locations: v.array(LocationEntry),
  items: v.array(ItemEntry),
  labels: v.array(LabelEntry),
  openPackages: v.array(OpenPackageEntry),
  retiredItems: v.array(RetiredItem),
  // Of the batch keys asked about, those saved, which the rest shows.
  saved: v.array(v.pipe(v.string(), v.uuid())),
  // How a number and its unit as typed read (units/units.Rules): its symbol, or
  // null, no unit.
  readingRules: v.array(
    v.object({ token: v.string(), reading: v.nullable(v.string()) }),
  ),
});
