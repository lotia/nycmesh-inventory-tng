/**
 * A list's search box, suggesting as one types (docs/decisions/0019): an
 * ARIA combobox with a listbox of the closest records, from the address
 * in its `data-suggest` (backend web/listing.py). Arrows move through
 * them, or ask for the text in the box when nothing has answered it;
 * Enter or a tap goes to the one picked, Escape closes them. Enter
 * with none picked sends the form, which lists every close match, as it
 * does without this script. Text being composed with an input method is
 * asked for as typing is, but its keys are left to it.
 */
import { msg } from "@lingui/core/macro";
import { composing } from "../shared/composing";
import { say } from "../shared/i18n";

/** The list's name, for a screen reader. */
export const suggestionsMessage = msg`Suggestions`;

/** A suggestion, as the backend sends it. */
export interface Suggestion {
  name: string;
  hint: string;
  href: string;
}

export interface Options {
  /** How long typing must pause before asking, in milliseconds. */
  wait?: number;
  fetch?: typeof fetch;
  /** Goes to a picked suggestion's address. */
  go: (href: string) => void;
}

/** How long typing pauses, in milliseconds, before suggestions are asked
 * for: long enough to ask once a burst of keys, not once a key. */
const SUGGEST_WAIT_MS = 150;

let made = 0;

/** Makes `input` a combobox suggesting from its `data-suggest` address. */
export function suggest(
  input: HTMLInputElement,
  { wait = SUGGEST_WAIT_MS, fetch: get = fetch, go }: Options,
): void {
  const document = input.ownerDocument;
  const id = `suggestions-${++made}`;
  const list = document.createElement("ul");
  list.id = id;
  list.setAttribute("role", "listbox");
  list.setAttribute("aria-label", say(suggestionsMessage));
  list.className =
    "absolute inset-x-0 top-full z-10 m-0 list-none rounded border border-line bg-page p-0 font-normal shadow-md";
  list.hidden = true;
  input.after(list);
  input.setAttribute("role", "combobox");
  input.setAttribute("aria-autocomplete", "list");
  input.setAttribute("aria-controls", id);
  input.setAttribute("aria-expanded", "false");

  // The list offers only an answer for the text now in the box: `shown`
  // answers `answered`, the text the last answer was for ("" at first,
  // after Back or a failed ask), and stays open while newer typing waits
  // on its own answer, so the list does not flicker.
  let shown: Suggestion[] = [];
  let answered = "";
  let active = -1;
  // An ask on its way, pause and all, dropped by one abort; unset once
  // answered or dropped.
  let pending: AbortController | undefined;

  function open() {
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
  }

  function close() {
    // Nothing still waiting may open it again.
    pending?.abort();
    pending = undefined;
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    mark(-1);
  }

  // Drop an answer on its way, so it cannot open the list as the page leaves.
  function pick(href: string) {
    close();
    go(href);
  }

  function mark(index: number) {
    active = index;
    for (const [at, option] of [...list.children].entries()) {
      option.setAttribute("aria-selected", String(at === index));
      option.classList.toggle("bg-highlight", at === index);
    }
    if (index < 0) input.removeAttribute("aria-activedescendant");
    else input.setAttribute("aria-activedescendant", `${id}-${index}`);
  }

  function show(found: Suggestion[], typed: string) {
    // Keep a pick made since the last key if this answer still offers it.
    const picked = shown[active]?.href;
    shown = found;
    answered = typed;
    list.replaceChildren(
      ...found.map((each, at) => {
        const option = document.createElement("li");
        option.id = `${id}-${at}`;
        option.setAttribute("role", "option");
        option.setAttribute("aria-selected", "false");
        option.className =
          "flex min-h-11 cursor-pointer flex-col justify-center px-2 py-1 hover:bg-highlight";
        option.append(each.name);
        if (each.hint) {
          const hint = document.createElement("span");
          hint.className = "hint";
          hint.textContent = each.hint;
          option.append(hint);
        }
        // Keep focus in the box, so it stays a combobox, then go.
        option.addEventListener("mousedown", (event) => event.preventDefault());
        option.addEventListener("click", () => pick(each.href));
        return option;
      }),
    );
    if (found.length === 0) {
      close();
      return;
    }
    mark(found.findIndex((each) => each.href === picked));
    open();
  }

  async function ask(typed: string, signal: AbortSignal) {
    if (signal.aborted) return;
    let found: unknown;
    try {
      // admin.ts makes a combobox only of a box with an address.
      const url = new URL(String(input.dataset.suggest), location.href);
      url.searchParams.set("q", typed);
      const answer = await get(url, { signal });
      if (answer.ok) found = await answer.json();
    } catch {
      // Left unset: see below.
    }
    // Aborted, even by a fetch that ignores its signal: newer typing or a
    // close wins.
    if (signal.aborted) return;
    pending = undefined;
    // A refusal, a bad address, being offline or a body that is no list
    // is no answer: it empties the list, quietly, as the form still
    // searches, and leaves the text unanswered, so an arrow asks again.
    if (Array.isArray(found)) show(found, typed);
    else show([], "");
  }

  /** Asks for the text in the box once `pause` has passed, dropping any
   * ask still on its way. */
  function askAfter(pause: number) {
    pending?.abort();
    pending = new AbortController();
    const { signal } = pending;
    setTimeout(() => ask(input.value, signal), pause);
  }

  input.addEventListener("input", () => {
    // Nothing typed is nothing to suggest, so nothing to wait for.
    if (!input.value.trim()) {
      show([], input.value);
      return;
    }
    // Neither a pick nor an answer on its way for the old text answers the
    // new text: askAfter drops that answer.
    mark(-1);
    askAfter(wait);
  });

  input.addEventListener("keydown", (event) => {
    // An input method's arrows, Enter and Escape are its own.
    if (composing(event)) return;
    const isOpen = !list.hidden;
    switch (event.key) {
      case "ArrowDown":
      case "ArrowUp": {
        // With Shift, Control or Meta, the arrow is the browser's: Shift
        // selects text. Alt is kept, as the ARIA combobox opens on Alt+Down.
        if (event.shiftKey || event.ctrlKey || event.metaKey) return;
        // A closed list opens again only for the text it answered. Text
        // with no answer, and none on its way (a fresh load, Back, a failed
        // ask, or a close dropped it), is asked for at once (Ali,
        // 2026-12-01); the answer opens the list as typing's does, with
        // none picked. Each press asks, not a held key's repeats, so a fast
        // failure is not asked again many times a second.
        if (!isOpen && answered !== input.value) {
          if (!pending && !event.repeat && input.value.trim()) {
            event.preventDefault();
            askAfter(0);
          }
          return;
        }
        if (shown.length === 0) return;
        event.preventDefault();
        if (!isOpen) open();
        // Past either end, back to the box itself (-1), then round again.
        const last = shown.length - 1;
        if (event.key === "ArrowDown") mark(active === last ? -1 : active + 1);
        else mark(active === -1 ? last : active - 1);
        return;
      }
      case "Enter": {
        const picked = isOpen ? shown[active] : undefined;
        if (picked) {
          event.preventDefault();
          pick(picked.href);
        }
        return;
      }
      case "Escape":
        // An open list takes Escape; a closed one leaves it to the browser,
        // which may empty the box. Either way, nothing on its way opens it.
        if (isOpen) event.preventDefault();
        close();
        return;
    }
  });

  // Each way of being done with the suggestions closes them: a pick (above),
  // leaving the box (Tab too), a reset, which changes the text with no input
  // event, and sending the form (Enter with none picked, or its button).
  input.addEventListener("blur", close);
  input.form?.addEventListener("reset", close);
  input.form?.addEventListener("submit", close);

  // Back may bring the page back as it was left, with the suggestions
  // fetched before; a record may have been renamed or retired since. Forget
  // them, so the arrows or typing ask again (Ali, 2026-12-01).
  document.defaultView?.addEventListener("pageshow", (event) => {
    if (event.persisted) show([], "");
  });
}
