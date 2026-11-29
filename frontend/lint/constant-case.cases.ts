// What constant-case.grit flags, each line marked "flagged", and what it
// leaves alone. plugins.test.ts lints this file with it.
declare const __LIMITS__: { max: number };
declare const __BUILD__: string;
declare const LIMITS: { max: number };
const NAME = "a";
const COUNT = 3;
const ON = true;

const name = "a"; // flagged
const count = 3; // flagged
const on = true; // flagged
const nothing = null; // flagged
const below = -1; // flagged
const pattern = /a+/; // flagged
const plain = `text`; // flagged
const withHole = `a ${NAME}`; // flagged
const raw = String.raw`a\b`; // flagged
const minute = 60 * 1000; // flagged
const maxId = 2 ** 31 - 1; // flagged
const doubled = COUNT * 2; // flagged
const notOn = !ON; // flagged
const typed: number = 4; // flagged
const narrowed = "a" as const; // flagged
const checkedOne = 5 satisfies number; // flagged
export const exported = 5; // flagged
export const table = { a: 1 } as const; // flagged
export const list = ["a", "b"] as const; // flagged
export const checked = { a: 1 } as const satisfies Record<string, number>; // flagged
const first = 1, // flagged
  second = 2; // flagged
const build = __BUILD__; // flagged
const builtMax = __LIMITS__.max; // flagged
const typedBuild: string = __BUILD__; // flagged

const MAX_ID = 2 ** 31 - 1;
const PATTERN = /a+/;
export const TABLE = { a: 1 } as const;
const BUILD = __BUILD__;
const BUILT_MAX = __LIMITS__.max;
const unexportedTable = { a: 1 } as const;
const msg = (parts: TemplateStringsArray) => parts.join("");
const descriptor = msg`Hello`;
const called = Math.floor(2.5);
const fromCall = 2 * Math.floor(2.5);
const holeCalled = `a ${called.toFixed()}`;
const made = new Set().size + 1;
const alias = NAME;
const read = LIMITS.max;
const plainObject = { a: 1 };
export const satisfied = { a: 1 } satisfies Record<string, number>;
const arrow = () => 1;
let changes = 1;
changes += 1;
function inside() {
  const local = 1;
  const regex = /b/;
  return local + regex.source.length;
}

export {
  alias,
  arrow,
  BUILD,
  BUILT_MAX,
  below,
  build,
  builtMax,
  called,
  changes,
  checkedOne,
  count,
  descriptor,
  doubled,
  first,
  fromCall,
  holeCalled,
  inside,
  MAX_ID,
  made,
  maxId,
  minute,
  name,
  narrowed,
  nothing,
  notOn,
  on,
  PATTERN,
  pattern,
  plain,
  plainObject,
  raw,
  read,
  second,
  typed,
  typedBuild,
  unexportedTable,
  withHole,
};
