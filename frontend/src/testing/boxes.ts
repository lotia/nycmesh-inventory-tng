/** What is wrong with the boxes a page's script makes, checked as the
 * server's sweep checks its own pages' (backend/tests/across/
 * test_boxes.py). Never bundled. */

// The keyboards a box a person types into may name with inputmode.
const KEYBOARDS = new Set(["numeric", "decimal", "text", "email"]);
// The types of box whose keyboard the box must name.
const TYPED = new Set(["text", "number"]);

function allBoxes(root: ParentNode): HTMLElement[] {
  return [...root.querySelectorAll<HTMLElement>("input, textarea")];
}

/** The boxes in `root` a person types into: text areas, and inputs of no
 * type, type text or type number. */
export function typedBoxes(root: ParentNode): HTMLElement[] {
  return allBoxes(root).filter(isTyped);
}

function isTyped(box: HTMLElement): boolean {
  return (
    box instanceof HTMLTextAreaElement ||
    TYPED.has((box as HTMLInputElement).type)
  );
}

/** Each box in `root` that is wrong, by its label, and why: the browser's
 * own email box, whose words are the browser's; a maxlength or minlength,
 * which counts an emoji as two; a typed box naming no keyboard; a number
 * box without the numeric one, as iOS shows a keypad only for that. */
export function boxProblems(root: ParentNode): string[] {
  const named = (box: HTMLElement) =>
    box.getAttribute("aria-label") ??
    (box as HTMLInputElement).labels?.[0]?.textContent ??
    box.outerHTML;
  return allBoxes(root).flatMap((box) => {
    const type = (box as HTMLInputElement).type;
    const mode = box.getAttribute("inputmode") ?? "";
    return [
      type === "email" && "type email",
      box.hasAttribute("maxlength") && "maxlength",
      box.hasAttribute("minlength") && "minlength",
      isTyped(box) &&
        (!KEYBOARDS.has(mode) || (type === "number" && mode !== "numeric")) &&
        "no keyboard named",
    ]
      .filter((problem) => problem !== false)
      .map((problem) => `${named(box)}: ${problem}`);
  });
}
