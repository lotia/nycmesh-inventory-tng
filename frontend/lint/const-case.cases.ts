// What const-case.grit flags, each line marked "flagged", and what it
// leaves alone. plugins.test.ts lints this file with it.
declare const __LIMITS__: { max: number };
declare const __BUILD__: string;
declare function __made(): { max: number };
declare const LIMITS: { max: number };
declare function makeApi(): object;
declare function say(words: string): string;
declare function tag(parts: TemplateStringsArray): object;
declare const source: string;

// A fixed value, named in camelCase.
const name = "a"; // flagged
const count = 3; // flagged
const on = true; // flagged
const nothing = null; // flagged
const below = -1; // flagged
const pattern = /a+/; // flagged
const plain = `text`; // flagged
const withHole = `a ${source}`; // flagged
const raw = String.raw`a\b`; // flagged
const idMax = 2 ** 31 - 1; // flagged
const doubled = count * 2; // flagged
const notOn = !on; // flagged
const typed: number = 4; // flagged
const narrowed = "a" as const; // flagged
const checkedOne = 5 satisfies number; // flagged
const build = __BUILD__; // flagged
const builtMax = __LIMITS__.max; // flagged
export const exported = 5; // flagged
export const table = { a: 1 } as const; // flagged
export const list = ["a", "b"] as const; // flagged
export const checked = { a: 1 } as const satisfies Record<string, number>; // flagged
const first = 1, // flagged
  second = 2; // flagged

// No fixed value, named in CONSTANT_CASE.
const API = makeApi(); // flagged
const KNOWN = new Set(["a"]); // flagged
const PATTERN_MADE = new RegExp(source); // flagged
const SAID = say("a"); // flagged
const TABLE_PLAIN = { a: 1 }; // flagged
const ONLY_HERE = { a: 1 } as const; // flagged
const RUN = () => 1; // flagged
const TAGGED = tag`a`; // flagged
const HOLE_CALLED = `a ${say("b")}`; // flagged
const FROM_CALL = 2 * Math.floor(2.5); // flagged
const MADE = new Set().size + 1; // flagged
const NOT_MADE = !makeApi(); // flagged
const EITHER = source ?? "a"; // flagged
const ALIAS = source; // flagged
const READ = LIMITS.max; // flagged
const MADE_READ = __made().max; // flagged
const FIXED = 1,
  SECOND_API = makeApi(); // flagged

// Named as the rule says.
const NAME = "a";
const ID_MAX = 2 ** 31 - 1;
const PATTERN = /a+/;
const SOURCE = String.raw`a\b`;
const HOLE = `a ${NAME}`;
const BUILD = __BUILD__;
const BUILT_MAX = __LIMITS__.max;
export const TABLE = { a: 1 } as const;
export const CHECKED = { a: 1 } as const satisfies Record<string, number>;
const api = makeApi();
const unexportedTable = { a: 1 } as const;
const fromCall = 2 * Math.floor(2.5);
const alias = source;
const read = LIMITS.max;
export const satisfied = { a: 1 } satisfies Record<string, number>;
const msg = (parts: TemplateStringsArray) => parts.join("");
const descriptor = msg`Hello`;
let changes = 1;
changes += 1;
function inside() {
  const local = 1;
  // biome-ignore lint/style/useNamingConvention: a case: Biome's own rule checks names inside a function
  const LOCAL = makeApi();
  return [local, LOCAL];
}

export {
  ALIAS,
  API,
  alias,
  api,
  BUILD,
  BUILT_MAX,
  below,
  build,
  builtMax,
  changes,
  checkedOne,
  count,
  descriptor,
  doubled,
  EITHER,
  FIXED,
  FROM_CALL,
  first,
  fromCall,
  HOLE,
  HOLE_CALLED,
  ID_MAX,
  idMax,
  inside,
  KNOWN,
  MADE,
  MADE_READ,
  NAME,
  NOT_MADE,
  name,
  narrowed,
  nothing,
  notOn,
  ONLY_HERE,
  on,
  PATTERN,
  PATTERN_MADE,
  pattern,
  plain,
  READ,
  RUN,
  raw,
  read,
  SAID,
  SECOND_API,
  SOURCE,
  second,
  TABLE_PLAIN,
  TAGGED,
  typed,
  unexportedTable,
  withHole,
};
