/**
 * Digits of any script, as typed, read as 0-9 (Ali, 2026-11-23,
 * inventory-tng-qnwz), as the server reads them (backend
 * core/typed_digits.py).
 */

/** A decimal digit of any script. */
const DIGIT = /\p{Nd}/u;

/** A digit of any script as 0-9: Unicode keeps each script's in runs of
 * ten, from zero, so its place in its run of digits is its value. */
function asciiDigit(char: string): string {
  // One code point, as a string's iterator gives them.
  const point = char.codePointAt(0) as number;
  let zero = point;
  while (DIGIT.test(String.fromCodePoint(zero - 1))) {
    zero -= 1;
  }
  return String((point - zero) % 10);
}

/** `typed` with each decimal digit of any script, such as an Arabic-Indic
 * one, as its 0-9; all else as it was. Not "²" or "½", which are no
 * decimal digit. */
export function asciiDigits(typed: string): string {
  let plain = "";
  for (const char of typed) {
    plain += DIGIT.test(char) ? asciiDigit(char) : char;
  }
  return plain;
}
