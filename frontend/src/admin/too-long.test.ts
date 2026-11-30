import { expect, test } from "vitest";
import { say } from "../shared/i18n";
import { holdRefused } from "./hold-refused";
import { tooLong, tooLongMessage } from "./too-long";

/** A character a browser's maxlength counts twice, the server once. */
const EMOJI = "\u{1F600}";

/** `html` as the page, made to follow its boxes; its first box. */
function page(html: string): HTMLInputElement {
  document.body.innerHTML = html;
  holdRefused(document, [tooLong]);
  return document.querySelector("input") as HTMLInputElement;
}

function type(box: HTMLInputElement, text: string): void {
  box.value = text;
  box.dispatchEvent(new Event("input"));
}

/** The words under `box`, shown or not. */
const words = (box: HTMLInputElement) => box.nextElementSibling as HTMLElement;

test("a box within its limit shows nothing and can be sent", () => {
  const box = page(`<label>Name <input data-most-characters="3"></label>`);
  type(box, EMOJI.repeat(3));
  expect(box.validity.valid).toBe(true);
  expect(words(box).hidden).toBe(true);
  expect(box.hasAttribute("aria-invalid")).toBe(false);
});

test("a box over its limit says so, is marked, and holds its form back, until it fits again", () => {
  const box = page(`<label>Name <input data-most-characters="3"></label>`);
  type(box, EMOJI.repeat(4));
  const said = say(tooLongMessage, { typed: "4", most: 3 });
  expect(said).toBe("Too long: 4 of 3 characters");
  expect(box.validationMessage).toBe(said);
  expect(box.validity.customError).toBe(true);
  expect(words(box).hidden).toBe(false);
  expect(words(box).textContent).toBe(said);
  expect(box.getAttribute("aria-invalid")).toBe("true");
  // Its words sit in its label, so are in its name already.
  expect(box.hasAttribute("aria-describedby")).toBe(false);

  type(box, EMOJI.repeat(3));
  expect(box.validity.valid).toBe(true);
  expect(words(box).hidden).toBe(true);
  expect(box.hasAttribute("aria-invalid")).toBe(false);
});

test("spaces around the text are not counted, as the server strips them", () => {
  const box = page(`<input aria-label="Name" data-most-characters="2">`);
  type(box, "  ab  ");
  expect(box.validity.valid).toBe(true);
});

test("a password's spaces are counted, as the server takes it unstripped", () => {
  const box = page(
    `<input type="password" aria-label="Password" data-most-characters="2" data-unstripped>`,
  );
  type(box, " ab");
  expect(box.validity.valid).toBe(false);
  type(box, "ab");
  expect(box.validity.valid).toBe(true);
});

test("a name is counted as the server spells it, other text as typed", () => {
  // e and a combining accent: one character as a name, two as typed.
  const accented = "é";
  const name = page(
    `<input aria-label="Name" data-most-characters="1" data-canonical>`,
  );
  type(name, accented);
  expect(name.validity.valid).toBe(true);
  const label = page(`<input aria-label="Label" data-most-characters="1">`);
  type(label, accented);
  expect(label.validity.valid).toBe(false);
});

test("a box outside a label is described by its words first, and marked again as the page sent it once it fits", () => {
  const box = page(`
    <input aria-label="Reason" data-most-characters="1"
      aria-invalid="true" aria-describedby="reason-problem">
    <span id="reason-problem">Taken</span>`);
  type(box, "ab");
  const id = words(box).id;
  expect(box.getAttribute("aria-describedby")).toBe(`${id} reason-problem`);
  expect(box.getAttribute("aria-invalid")).toBe("true");
  type(box, "a");
  expect(box.getAttribute("aria-describedby")).toBe("reason-problem");
  // The server's refusal still stands until it is sent again.
  expect(box.getAttribute("aria-invalid")).toBe("true");
});

test("each box has words of its own", () => {
  page(`
    <input aria-label="One" data-most-characters="1">
    <input aria-label="Two" data-most-characters="1">`);
  const ids = [...document.querySelectorAll(".problem")].map((each) => each.id);
  expect(new Set(ids).size).toBe(2);
});

test("a box the page sends back too long says so at once", () => {
  const box = page(
    `<input aria-label="Name" data-most-characters="1" value="ab" aria-invalid="true">`,
  );
  expect(box.validity.valid).toBe(false);
  expect(words(box).hidden).toBe(false);
});

test("a name stored over the limit, as a rule respelt it, is sent back as it is; changed, it is counted", () => {
  const box = page(
    `<input aria-label="Name" data-most-characters="1" value="ab">`,
  );
  expect(box.validity.valid).toBe(true);
  expect(words(box).hidden).toBe(true);
  type(box, "abc");
  expect(box.validity.valid).toBe(false);
  type(box, "ab");
  expect(box.validity.valid).toBe(true);
});

test("a box alone in a row of actions has its words under the row", () => {
  const box = page(`
    <form class="actions">
      <input aria-label="Reason" data-most-characters="1">
      <button>Rename</button>
    </form>`);
  type(box, "ab");
  const form = box.closest("form") as HTMLFormElement;
  const said = form.nextElementSibling as HTMLElement;
  expect(said.hidden).toBe(false);
  expect(box.getAttribute("aria-describedby")).toBe(said.id);
});
