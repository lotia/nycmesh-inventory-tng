// What camel-case.grit flags, each line marked "flagged", and what it
// leaves alone. plugins.test.ts lints this file with it.
declare const LIMITS: { max: number };
declare function makeApi(): object;
declare function say(words: string): string;
declare const source: string;

const API = makeApi(); // flagged
const KNOWN = new Set(["a"]); // flagged
const PATTERN = new RegExp(source); // flagged
const SAID = say("a"); // flagged
const TABLE = { a: 1 }; // flagged
const LIST = ["a"]; // flagged
const ONLY_HERE = { a: 1 } as const; // flagged
const RUN = () => 1; // flagged

const NAME = "a";
const COUNT = 3;
const ON = true;
const NOTHING = null;
const BELOW = -1;
const MAX_ID = 2 ** 31 - 1;
const RE = /a/;
const SOURCE = String.raw`a\b`;
const HOLE = `a ${NAME}`;
const ALIAS = NAME;
const READ = LIMITS.max;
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
  api,
  BELOW,
  COUNT,
  HOLE,
  inside,
  KNOWN,
  LIST,
  MAX_ID,
  NAME,
  NOTHING,
  ON,
  ONLY_HERE,
  PATTERN,
  RE,
  READ,
  RUN,
  SAID,
  SOURCE,
  TABLE,
};
