import { msg } from "@lingui/core/macro";
import { say, sayNumber } from "../shared/i18n";
import type { BoxCheck } from "./hold-refused";
import { characters } from "./text-length";

export const tooLongMessage = msg({
  comment:
    "Under a box holding more than the server takes; {typed} is how many characters it holds, more than {most}.",
  message:
    "Too long: {typed} of {most, plural, one {# character} other {# characters}}",
});

/**
 * A box holding more text than the server takes: "Too long: 12 of 10
 * characters", held back by holdRefused (Ali, 2026-11-30,
 * inventory-tng-k3ku). The box carries `data-most-characters`, the
 * longest the server takes, `data-canonical` if it counts as a name, and
 * `data-unstripped` if the spaces around it count, as a password's do
 * (backend web/text_limits.py, which puts them on); it is counted as the
 * server counts it (text-length.ts).
 */
export const tooLong: BoxCheck = {
  boxes: "input[data-most-characters]",
  takesStored: true,
  problem(box) {
    const most = Number(box.dataset.mostCharacters);
    const typed = characters(box.value, {
      canonical: box.hasAttribute("data-canonical"),
      unstripped: box.hasAttribute("data-unstripped"),
    });
    return typed > most
      ? say(tooLongMessage, { typed: sayNumber(typed), most })
      : "";
  },
};
