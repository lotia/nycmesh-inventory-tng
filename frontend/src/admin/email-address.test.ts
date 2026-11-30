import { expect, test } from "vitest";
import { say } from "../shared/i18n";
import {
  emailProblem,
  notAnEmail,
  notAnEmailMessage,
  plainOnlyMessage,
} from "./email-address";
import shared from "./email-cases.json";
import { holdRefused } from "./hold-refused";
import { tooLong } from "./too-long";

const said = {
  taken: "",
  plain: say(plainOnlyMessage),
  refused: say(notAnEmailMessage),
};

test("the page says what the server says", () => {
  expect({ plain: said.plain, refused: said.refused }).toEqual(shared.words);
});

test.each(shared.cases)("$why: $page on the page", (each) => {
  expect(emailProblem(each.typed)).toBe(said[each.page as keyof typeof said]);
});

test("the page never refuses what the server takes", () => {
  const stricter = shared.cases.filter(
    (each) => each.server === "taken" && each.page !== "taken",
  );
  expect(stricter).toEqual([]);
});

/** An email box as the pages write one, made to follow what is typed. */
function page(value = ""): HTMLInputElement {
  document.body.innerHTML = `
    <form><label>Email
      <input name="email" type="text" inputmode="email"
        data-most-characters="254" value="${value}">
    </label></form>`;
  holdRefused(document, [tooLong, notAnEmail]);
  return document.querySelector("input") as HTMLInputElement;
}

function type(box: HTMLInputElement, text: string): void {
  box.value = text;
  box.dispatchEvent(new Event("input"));
}

const words = (box: HTMLInputElement) => box.nextElementSibling as HTMLElement;

test("an accented address says only plain letters are taken, and holds its form back", () => {
  const box = page();
  for (const typed of ["jürgen@example.com", "user@bücher.example"]) {
    type(box, typed);
    expect(box.validationMessage).toBe(said.plain);
    expect(words(box).textContent).toBe(said.plain);
    expect(words(box).hidden).toBe(false);
    expect(box.getAttribute("aria-invalid")).toBe("true");
  }
  type(box, "jurgen@example.com");
  expect(box.validity.valid).toBe(true);
  expect(words(box).hidden).toBe(true);
  expect(box.hasAttribute("aria-invalid")).toBe(false);
});

test("an address too long says so first, as one box has one line of words", () => {
  const box = page();
  type(box, `${"ü".repeat(255)}@example.org`);
  expect(box.validationMessage).toMatch(/^Too long/);
});

test("an address the page was sent with is checked at once, as the server checks it on every save", () => {
  const box = page("jürgen@example.com");
  expect(box.validationMessage).toBe(said.plain);
  expect(words(box).hidden).toBe(false);
});
