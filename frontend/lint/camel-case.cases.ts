// What camel-case.grit flags, each line marked "flagged", and what it
// leaves alone. plugins.test.ts lints this file with it.
declare const __LIMITS__: { max: number };
declare const __BUILD__: string;
declare function __made(): { max: number };
declare const LIMITS: { max: number };
declare function makeApi(): object;
declare function say(words: string): string;
declare function tag(parts: TemplateStringsArray): object;
declare const source: string;

const API = makeApi(); // flagged
const KNOWN = new Set(["a"]); // flagged
const PATTERN = new RegExp(source); // flagged
const SAID = say("a"); // flagged
const TABLE = { a: 1 }; // flagged
const LIST = ["a"]; // flagged
const ONLY_HERE = { a: 1 } as const; // flagged
const RUN = () => 1; // flagged
const TAGGED = tag`a`; // flagged
const HOLE_CALLED = `a ${say("b")}`; // flagged
const FROM_CALL = 2 * Math.floor(2.5); // flagged
const MADE = new Set().size + 1; // flagged
const NOT_MADE = !makeApi(); // flagged
const EITHER = source ?? "a"; // flagged
const FIRST = 1,
  SECOND_API = makeApi(); // flagged
const ALIAS = source; // flagged
const READ = LIMITS.max; // flagged
const MADE_READ = __made().max; // flagged

const NAME = "a";
const COUNT = 3;
const ON = true;
const NOTHING = null;
const BELOW = -1;
const MAX_ID = 2 ** 31 - 1;
const RE = /a/;
const SOURCE = String.raw`a\b`;
const HOLE = `a ${NAME}`;
const NARROWED = "a" as const;
const BUILD = __BUILD__;
const BUILT_MAX = __LIMITS__.max;
const alias = source;
const read = LIMITS.max;
export const TABLES = { a: 1 } as const;
export const CHECKED = { a: 1 } as const satisfies Record<string, number>;
const api = makeApi();
function inside() {
  // biome-ignore lint/style/useNamingConvention: a case: Biome's own rule checks names inside a function
  const LOCAL = makeApi();
  return LOCAL;
}

export {
  ALIAS,
  API,
  alias,
  api,
  BELOW,
  BUILD,
  BUILT_MAX,
  COUNT,
  EITHER,
  FIRST,
  FROM_CALL,
  HOLE,
  HOLE_CALLED,
  inside,
  KNOWN,
  LIST,
  MADE,
  MADE_READ,
  MAX_ID,
  NAME,
  NARROWED,
  NOT_MADE,
  NOTHING,
  ON,
  ONLY_HERE,
  PATTERN,
  RE,
  READ,
  RUN,
  read,
  SAID,
  SECOND_API,
  SOURCE,
  TABLE,
  TAGGED,
};
