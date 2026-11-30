/**
 * How many characters a box holds, as the server counts them against its
 * limit (backend web/text_limits.py): the spaces around it stripped as
 * Python's str.strip takes them, then code points, so an emoji is one
 * where a browser's maxlength counts two. A name is counted as the server
 * spells it (models/names.canonical): NFC, with the micro sign as mu and
 * ℃ and ℉ as two characters each. A password is counted with its spaces,
 * as the server takes it. text-length-cases.json holds what both
 * sides must count; both test against it (inventory-tng-k3ku).
 */

/** Every character Python's str.isspace takes, which str.strip takes off
 * both ends: not JavaScript's trim, which takes U+FEFF and leaves U+001C
 * to U+001F and U+0085. Each is one UTF-16 unit. */
const SPACES =
  "\t\n\v\f\r\u001c\u001d\u001e\u001f \u0085\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000";

/** `text` without the spaces around it, as Python's str.strip. */
export function stripped(text: string): string {
  let start = 0;
  let end = text.length;
  while (start < end && SPACES.includes(text.charAt(start))) {
    start += 1;
  }
  while (end > start && SPACES.includes(text.charAt(end - 1))) {
    end -= 1;
  }
  return text.slice(start, end);
}

/** `text` as the server stores a name (models/names.canonical): without
 * the signs of CANONICAL_SIGNS, then NFC. */
function stored(text: string): string {
  return text
    .replaceAll("\u00b5", "\u03bc")
    .replaceAll("\u2103", "\u00b0C")
    .replaceAll("\u2109", "\u00b0F")
    .normalize("NFC");
}

/** The characters in `typed`, as the server counts them: stripped unless
 * `unstripped`, and spelt as a name is if `canonical`. */
export function characters(
  typed: string,
  { canonical = false, unstripped = false } = {},
): number {
  const text = unstripped ? typed : stripped(typed);
  return [...(canonical ? stored(text) : text)].length;
}
