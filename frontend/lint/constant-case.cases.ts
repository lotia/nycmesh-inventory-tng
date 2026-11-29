// What constant-case.grit flags, each line marked "flagged", and what it
// leaves alone. constant-case.test.ts lints this file with it.

const name = "a"; // flagged
const count = 3; // flagged
const on = true; // flagged
const nothing = null; // flagged
const below = -1; // flagged
const pattern = /a+/; // flagged
const plain = `text`; // flagged
const minute = 60 * 1000; // flagged
const maxId = 2 ** 31 - 1; // flagged
const typed: number = 4; // flagged
export const exported = 5; // flagged
export const table = { a: 1 } as const; // flagged
export const list = ["a", "b"] as const; // flagged
export const checked = { a: 1 } as const satisfies Record<string, number>; // flagged

const NAME = "a";
const MAX_ID = 2 ** 31 - 1;
const PATTERN = /a+/;
export const TABLE = { a: 1 } as const;
const unexportedTable = { a: 1 } as const;
const tagged = String.raw`a\b`;
const msg = (parts: TemplateStringsArray) => parts.join("");
const descriptor = msg`Hello`;
const withHole = `a ${NAME}`;
const called = Math.floor(2.5);
const fromCall = 2 * Math.floor(2.5);
const plainObject = { a: 1 };
export const satisfied = { a: 1 } satisfies Record<string, number>;
const arrow = () => 1;
function inside() {
  const local = 1;
  const regex = /b/;
  return local + regex.source.length;
}

export {
  arrow,
  below,
  called,
  count,
  descriptor,
  fromCall,
  inside,
  MAX_ID,
  maxId,
  minute,
  name,
  nothing,
  on,
  PATTERN,
  pattern,
  plain,
  plainObject,
  tagged,
  typed,
  unexportedTable,
  withHole,
};
