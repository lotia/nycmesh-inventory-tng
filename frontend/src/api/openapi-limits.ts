/**
 * Reads the server's limits from its schema (openapi.json). vite.config.ts
 * runs this as the pages are built and hands the numbers to limits.ts, so
 * the schema itself is never bundled.
 *
 * Each is named by its schema and field, which the generated types check:
 * a field renamed in the API fails the type check here, and a bound gone
 * from the schema fails the build.
 */
// Each import written as Vite's own config loader wants it, file
// extension and all, since vite.config.ts imports this.
import openapi from "./openapi.json" with { type: "json" };
import type { components, paths } from "./schema.d.ts";

type Schemas = components["schemas"];

/** What bounds a number or a list in the schema. */
type Kind = "maximum" | "maxItems";
/** A field's schema, as far as its bounds go; one that may be left out
 * keeps them in its anyOf. */
type Described = {
  maximum?: number;
  maxItems?: number;
  anyOf?: Described[];
  [other: string]: unknown;
};

const schemas: Record<string, { properties: Record<string, Described> }> =
  openapi.components.schemas;

/** The bound of this kind on a field's schema, or its anyOf's. Throws for
 * one it has none of. */
function boundOf(
  described: Described | undefined,
  kind: Kind,
  where: string,
): number {
  const value = [described, ...(described?.anyOf ?? [])].find(
    (each) => each?.[kind] !== undefined,
  )?.[kind];
  if (value === undefined) {
    throw new Error(`${where} has no ${kind} in openapi.json`);
  }
  return value;
}

/** The bound of this kind on a schema's field. */
export function bound<S extends keyof Schemas>(
  schema: S,
  field: keyof Schemas[S] & string,
  kind: Kind,
): number {
  return boundOf(
    schemas[schema]?.properties[field],
    kind,
    `${schema}.${field}`,
  );
}

/** The bound of this kind on each of a schema's fields, a kind of label
 * added to the API included. */
function boundsOfEvery<S extends keyof Schemas>(
  schema: S,
  kind: Kind,
): number[] {
  return Object.keys(schemas[schema]?.properties ?? {}).map((field) =>
    bound(schema, field as keyof Schemas[S] & string, kind),
  );
}

/** The bound of this kind on a query parameter of GET /api/catalogue. */
function catalogueBound(
  name: keyof NonNullable<
    paths["/api/catalogue"]["get"]["parameters"]["query"]
  >,
  kind: Kind,
): number {
  const parameters: { name: string; schema: Described }[] =
    openapi.paths["/api/catalogue"].get.parameters;
  return boundOf(
    parameters.find((each) => each.name === name)?.schema,
    kind,
    `/api/catalogue's ${name}`,
  );
}

/** The one bound a limit's fields share. Throws if the schema gives them
 * different ones, since the pages check them all against one number. */
export function shared(name: string, ...bounds: number[]): number {
  const [first] = bounds;
  if (first === undefined || bounds.some((each) => each !== first)) {
    throw new Error(`${name} is not one bound in openapi.json: ${bounds}`);
  }
  return first;
}

/** Each limit the pages check, by the name limits.ts gives it, read from
 * every field the pages check against it. */
export const LIMITS = {
  INSTALL_NUMBER_MAX: bound("Batch", "install_number", "maximum"),
  LINES_MAX: bound("Batch", "lines", "maxItems"),
  KEYS_ASKED_MAX: catalogueBound("key", "maxItems"),
  SECONDS_MAX: shared(
    "SECONDS_MAX",
    bound("ScanToSave", "seconds", "maximum"),
    bound("CameraSession", "seconds", "maximum"),
  ),
  OPEN_SECONDS_MAX: bound("CameraSession", "open_seconds", "maximum"),
  LABELS_MAX: shared("LABELS_MAX", ...boundsOfEvery("LabelsRead", "maximum")),
} as const;
