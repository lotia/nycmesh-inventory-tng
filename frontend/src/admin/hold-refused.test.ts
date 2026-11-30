import { expect, test } from "vitest";
import { type BoxCheck, holdRefused } from "./hold-refused";

/** Refuses a box holding `word`, saying `said`. */
const refusing = (word: string, said: string): BoxCheck => ({
  boxes: "input",
  problem: (box) => (box.value.includes(word) ? said : ""),
});

test("a box two checks refuse says the first, and only one line of words", () => {
  document.body.innerHTML = `<label>Name <input></label>`;
  holdRefused(document, [refusing("a", "First"), refusing("b", "Second")]);
  const box = document.querySelector("input") as HTMLInputElement;
  box.value = "ab";
  box.dispatchEvent(new Event("input"));
  expect(box.validationMessage).toBe("First");
  box.value = "b";
  box.dispatchEvent(new Event("input"));
  expect(box.validationMessage).toBe("Second");
  expect(document.querySelectorAll(".problem")).toHaveLength(1);
});

test("a check refuses only the boxes it names", () => {
  document.body.innerHTML = `<input aria-label="One" class="checked"><input aria-label="Two">`;
  holdRefused(document, [{ ...refusing("a", "No"), boxes: ".checked" }]);
  const [one, two] = [...document.querySelectorAll("input")] as [
    HTMLInputElement,
    HTMLInputElement,
  ];
  for (const box of [one, two]) {
    box.value = "a";
    box.dispatchEvent(new Event("input"));
  }
  expect(one.validity.valid).toBe(false);
  expect(two.validity.valid).toBe(true);
});

test("text the page was sent with is held back only by a check that does not take it again", () => {
  document.body.innerHTML = `<input aria-label="Name" value="ab">`;
  holdRefused(document, [{ ...refusing("a", "Again"), takesStored: true }]);
  const box = document.querySelector("input") as HTMLInputElement;
  expect(box.validity.valid).toBe(true);
  holdRefused(document, [refusing("b", "Checked")]);
  expect(box.validationMessage).toBe("Checked");
});

const LABELLED = `<label>Email <input aria-invalid="true" value="ab"> <span class="problem" id="email-problem">No</span></label>`;
const DESCRIBED = `<input aria-label="Email" aria-invalid="true" aria-describedby="email-problem" value="ab"><span class="problem" id="email-problem">No</span>`;

test.each([
  ["the same words says them once", LABELLED, "No", 1],
  ["the same words, described by them, says them once", DESCRIBED, "No", 1],
  ["other words says both", LABELLED, "Other", 2],
])("a box the server sent back refused in %s", (_, page, words, lines) => {
  document.body.innerHTML = page;
  holdRefused(document, [refusing("a", words)]);
  const box = document.querySelector("input") as HTMLInputElement;
  const shown = () =>
    [...document.querySelectorAll<HTMLElement>(".problem")].filter(
      (p) => !p.hidden,
    );
  expect(box.validationMessage).toBe(words);
  expect(box.getAttribute("aria-invalid")).toBe("true");
  expect(shown()).toHaveLength(lines);
  box.value = "a";
  box.dispatchEvent(new Event("input"));
  expect(shown()).toHaveLength(lines);
});
