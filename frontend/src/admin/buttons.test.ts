import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { copyButtons, printButtons, showPasswordsButtons } from "./buttons";

beforeEach(() => {
  document.body.innerHTML = `
    <p id="link">https://inventory.example/admin/password?token=t</p>
    <button type="button" data-print hidden>Print</button>
    <button type="button" data-copy="link" data-status="said"
      data-copied="Copied." data-failed="Couldn't copy." hidden>Copy</button>
    <span id="said"></span>`;
});

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

const button = (selector: string) =>
  document.querySelector(selector) as HTMLButtonElement;
const said = () => document.getElementById("said")?.textContent;

test("a print button shows, and prints the page", () => {
  // happy-dom has no print().
  const print = vi.fn();
  vi.stubGlobal("print", print);
  printButtons(document);
  expect(button("[data-print]").hidden).toBe(false);
  button("[data-print]").click();
  expect(print).toHaveBeenCalledOnce();
});

test("a copy button copies its text and says so", async () => {
  const writeText = vi
    .spyOn(navigator.clipboard, "writeText")
    .mockResolvedValue(undefined);
  copyButtons(document);
  expect(button("[data-copy]").hidden).toBe(false);
  button("[data-copy]").click();
  expect(writeText).toHaveBeenCalledWith(
    "https://inventory.example/admin/password?token=t",
  );
  await vi.waitFor(() => expect(said()).toBe("Copied."));
});

test("a copy that fails says so", async () => {
  vi.spyOn(navigator.clipboard, "writeText").mockRejectedValue(new Error("no"));
  copyButtons(document);
  button("[data-copy]").click();
  await vi.waitFor(() => expect(said()).toBe("Couldn't copy."));
});

test("a copy button naming nothing copies nothing, and says nothing", () => {
  document.body.innerHTML = `<button type="button" data-copy hidden>Copy</button>`;
  const writeText = vi
    .spyOn(navigator.clipboard, "writeText")
    .mockResolvedValue(undefined);
  copyButtons(document);
  button("[data-copy]").click();
  expect(writeText).toHaveBeenCalledWith("");
});

test("without a clipboard, there is no copy button", () => {
  vi.spyOn(navigator, "clipboard", "get").mockReturnValue(
    undefined as unknown as Clipboard,
  );
  copyButtons(document);
  expect(button("[data-copy]").hidden).toBe(true);
});

test("Show passwords shows both new-password boxes, then hides them", () => {
  document.body.innerHTML = `
    <form>
      <input name="password" type="password" autocomplete="new-password">
      <input name="password_again" type="password" autocomplete="new-password">
      <input name="code" type="password" autocomplete="one-time-code">
      <button type="button" data-show-passwords aria-pressed="false" hidden>Show passwords</button>
    </form>`;
  showPasswordsButtons(document);
  const show = button("[data-show-passwords]");
  const types = () =>
    [...document.querySelectorAll("input")].map((box) => box.type);
  expect(show.hidden).toBe(false);
  show.click();
  expect(types()).toEqual(["text", "text", "password"]);
  expect(show.getAttribute("aria-pressed")).toBe("true");
  show.click();
  expect(types()).toEqual(["password", "password", "password"]);
  expect(show.getAttribute("aria-pressed")).toBe("false");
});

test("passwords shown are hidden again as the form is sent", () => {
  document.body.innerHTML = `
    <form>
      <input name="password" type="password" autocomplete="new-password">
      <button type="button" data-show-passwords aria-pressed="false" hidden>Show passwords</button>
    </form>`;
  showPasswordsButtons(document);
  button("[data-show-passwords]").click();
  document
    .querySelector("form")
    ?.dispatchEvent(new Event("submit", { cancelable: true }));
  expect(document.querySelector("input")?.type).toBe("password");
});

test("Show passwords outside a form stays hidden", () => {
  document.body.innerHTML = `<button type="button" data-show-passwords hidden>Show passwords</button>`;
  showPasswordsButtons(document);
  expect(button("[data-show-passwords]").hidden).toBe(true);
});
