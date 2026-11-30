import { msg } from "@lingui/core/macro";
import * as v from "valibot";
import { say } from "../shared/i18n";
import type { BoxCheck } from "./hold-refused";
import { stripped } from "./text-length";

export const notAnEmailMessage = msg({
  message: "That doesn't look like an email address.",
});

export const plainOnlyMessage = msg({
  comment:
    "Under an email box holding an accented letter, or another script's, which mail to it might not reach.",
  message:
    "Use only letters a to z without accents, digits 0 to 9, and symbols such as . + - _",
});

/** An address as the HTML standard's email box takes one: ASCII only.
 * Laxer than the server's email-validator, never stricter, as
 * email-cases.json shows. */
const address = v.pipe(v.string(), v.rfcEmail());

/** Why the server refuses `typed` as an email address, in its words, or
 * "" if it may take it (backend web/typed_emails.email_problem). */
export function emailProblem(typed: string): string {
  const email = stripped(typed);
  if (email === "") {
    return "";
  }
  // Any character outside ASCII, as Python's str.isascii finds one.
  if (/\P{ASCII}/u.test(email)) {
    return say(plainOnlyMessage);
  }
  return v.is(address, email) ? "" : say(notAnEmailMessage);
}

/**
 * An email box holding what the server would not take as an address,
 * held back by holdRefused, with the server's words (Ali, 2026-11-30,
 * inventory-tng-0nz2). The box is text with `inputmode="email"`, so these
 * words, not the browser's, are shown (docs/decisions/0025).
 */
export const notAnEmail: BoxCheck = {
  boxes: 'input[inputmode="email"]',
  problem: (box) => emailProblem(box.value),
};
