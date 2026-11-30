import { msg } from "@lingui/core/macro";
import { say, sayNumber } from "../shared/i18n";
import { refusedBox } from "../shared/refused-box";
import { follow } from "./follow-fields";
import { characters } from "./text-length";

// Translators: under a box holding more than the server takes; {typed} is
// how many characters it holds, more than {most}.
export const tooLongMessage = msg({
  message:
    "Too long: {typed} of {most, plural, one {# character} other {# characters}}",
});

/**
 * A box holding more text than the server takes says so under it, "Too
 * long: 212 of 200 characters", and holds its form's Save back until the
 * text fits (Ali, 2026-11-30, inventory-tng-k3ku). Within its limit, the
 * box shows nothing of it. The box carries `data-most-characters`, the
 * longest the server takes, `data-canonical` if it counts as a name, and
 * `data-unstripped` if the spaces around it count, as a password's do
 * (backend web/text_limits.py, which puts them on); it is counted as the
 * server counts it (text-length.ts). Without this, the server refuses
 * the text after Save, as it still does.
 *
 * The words go right after the box, in its label if it has one; a box
 * alone in a row of actions has them under the row, where the server's
 * problem follows its form. Over, the box is marked as a refused box is
 * (refusedBox): invalid, and described by the words first, unless they sit
 * in its label, as the server's problem does (_described_by.html). Back
 * within, it is marked as the page sent it. A box the server sent back
 * too long says so at once, beside the server's problem, which keeps the
 * count it was refused at. Text the page was sent with and the server did
 * not refuse is never held back: it is a name stored, which a reading rule
 * may have respelt longer, and the server takes it again as it is
 * (catalogue/forms.item_name_problem).
 */
export function holdTooLong(document: Document): void {
  let made = 0;
  for (const box of document.querySelectorAll<HTMLInputElement>(
    "input[data-most-characters]",
  )) {
    const most = Number(box.dataset.mostCharacters);
    const counted = {
      canonical: box.hasAttribute("data-canonical"),
      unstripped: box.hasAttribute("data-unstripped"),
    };
    const words = document.createElement("span");
    made += 1;
    words.id = `too-long-${made}`;
    words.className = "problem";
    words.hidden = true;
    const labelled = box.closest("label") !== null;
    const row = box.parentElement;
    (!labelled && row?.matches(".actions") ? row : box).after(words);
    const described = (box.getAttribute("aria-describedby") ?? "")
      .split(" ")
      .filter((id) => id !== "");
    const over = refusedBox(words.id, described, labelled);
    const sent = Object.fromEntries(
      Object.keys(over).map((name) => [name, box.getAttribute(name)]),
    );
    const stored = sent["aria-invalid"] === "true" ? null : box.defaultValue;
    follow(document, [box], () => {
      const typed = characters(box.value, counted);
      const said =
        typed > most && box.value !== stored
          ? say(tooLongMessage, { typed: sayNumber(typed), most })
          : "";
      box.setCustomValidity(said);
      words.textContent = said;
      words.hidden = said === "";
      mark(box, said === "" ? sent : over);
    });
  }
}

/** Sets each of `marks` on `box`, or takes it off if it has no value. */
function mark(
  box: Element,
  marks: Record<string, string | true | null | undefined>,
): void {
  for (const [name, value] of Object.entries(marks)) {
    if (value === null || value === undefined) {
      box.removeAttribute(name);
    } else {
      box.setAttribute(name, String(value));
    }
  }
}
