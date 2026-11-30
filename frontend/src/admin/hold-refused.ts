import { refusedBox } from "../shared/refused-box";
import { follow } from "./follow-fields";

/** Something the server refuses in a box, said as it is typed. */
export interface BoxCheck {
  /** The boxes it checks. */
  boxes: string;
  /** What is wrong with what `box` holds, in words; "" if nothing. */
  problem(box: HTMLInputElement): string;
  /** Whether the server takes again, as it is, a value it stored and
   * sent with the page, so this check never holds that value back. */
  takesStored?: boolean;
}

/**
 * A box holding what the server would refuse says why under it and holds
 * its form's Save back until it is put right (Ali, 2026-11-30,
 * inventory-tng-k3ku). A box several checks refuse says the first of
 * `checks` that refuses it. Put right, the box shows nothing of it.
 * Without this, the server refuses it after Save, as it still does.
 *
 * The words go right after the box, in its label if it has one; a box
 * alone in a row of actions has them under the row, where the server's
 * problem follows its form. Refused, the box is marked as a refused box is
 * (refusedBox): invalid, and described by the words first, unless they sit
 * in its label, as the server's problem does (_described_by.html). Put
 * right, it is marked as the page sent it. A box the server sent back
 * refused says why at once, beside the server's problem, unless in the
 * server's very words, which are not said twice. Text the page
 * was sent with and the server did not refuse is stored: a check that
 * `takesStored` never holds it back, as a name a reading rule respelt
 * longer (catalogue/forms.item_name_problem); others say at once what the
 * server would refuse of it, as an email address stored under an older,
 * laxer rule.
 */
export function holdRefused(
  document: Document,
  checks: readonly BoxCheck[],
): void {
  let made = 0;
  for (const box of document.querySelectorAll<HTMLInputElement>(
    checks.map((check) => check.boxes).join(", "),
  )) {
    const its = checks.filter((check) => box.matches(check.boxes));
    const label = box.closest("label");
    const labelled = label !== null;
    const described = (box.getAttribute("aria-describedby") ?? "")
      .split(" ")
      .filter((id) => id !== "");
    const theirs =
      box.getAttribute("aria-invalid") === "true"
        ? (label?.querySelector(".problem") ??
          document.getElementById(described[0] ?? ""))
        : null;
    const serverSaid = theirs?.textContent?.trim();
    const words = document.createElement("span");
    made += 1;
    words.id = `refused-${made}`;
    words.className = "problem";
    words.hidden = true;
    const row = box.parentElement;
    (!labelled && row?.matches(".actions") ? row : box).after(words);
    const refused = refusedBox(words.id, described, labelled);
    const sent = Object.fromEntries(
      Object.keys(refused).map((name) => [name, box.getAttribute(name)]),
    );
    const stored = sent["aria-invalid"] === "true" ? null : box.defaultValue;
    follow(document, [box], () => {
      const said =
        its
          .filter((check) => !(check.takesStored && box.value === stored))
          .map((check) => check.problem(box))
          .find((p) => p !== "") ?? "";
      box.setCustomValidity(said);
      words.textContent = said;
      const unsaid = said === "" || said === serverSaid;
      words.hidden = unsaid;
      mark(box, unsaid ? sent : refused);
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
