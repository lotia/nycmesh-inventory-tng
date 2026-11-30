/**
 * A list's search box, suggesting as one types (docs/decisions/0019): an
 * ARIA combobox with a listbox of the closest records, from the address
 * in its `data-suggest` (backend web/listing.py). Arrows move through
 * them, Enter or a tap goes to the one picked, Escape closes them. Enter
 * with none picked sends the form, which lists every close match, as it
 * does without this script.
 */
import { msg } from "@lingui/core/macro";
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

  let shown: Suggestion[] = [];
  let active = -1;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let asking: AbortController | undefined;

  function close() {
    // Nothing still waiting may open it again.
    clearTimeout(timer);
    asking?.abort();
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    mark(-1);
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

  function show(found: Suggestion[]) {
    // Keep a pick made since the last key if this answer still offers it.
    const picked = shown[active]?.href;
    shown = found;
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
        option.addEventListener("click", () => go(each.href));
        return option;
      }),
    );
    if (found.length === 0) {
      close();
      return;
    }
    mark(found.findIndex((each) => each.href === picked));
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
  }

  async function ask(typed: string) {
    if (!typed.trim()) {
      show([]);
      return;
    }
    asking = new AbortController();
    const { signal } = asking;
    // admin.ts makes a combobox only of a box with an address.
    const url = new URL(String(input.dataset.suggest), location.href);
    url.searchParams.set("q", typed);
    try {
      const answer = await get(url, { signal });
      if (!answer.ok) return;
      const found = (await answer.json()) as Suggestion[];
      // Aborted after it arrived, or by a fetch that ignores its signal:
      // newer typing or a close wins.
      if (!signal.aborted) show(found);
    } catch {
      // Aborted by newer typing, or offline: the form still searches.
    }
  }

  input.addEventListener("input", () => {
    // Neither a pick nor an answer on its way for the old text answers the
    // new text.
    asking?.abort();
    mark(-1);
    clearTimeout(timer);
    timer = setTimeout(() => ask(input.value), wait);
  });

  input.addEventListener("keydown", (event) => {
    const open = !list.hidden;
    switch (event.key) {
      case "ArrowDown":
      case "ArrowUp": {
        if (shown.length === 0) return;
        event.preventDefault();
        if (!open) {
          list.hidden = false;
          input.setAttribute("aria-expanded", "true");
        }
        // Past either end, back to the box itself (-1), then round again.
        const last = shown.length - 1;
        if (event.key === "ArrowDown") mark(active === last ? -1 : active + 1);
        else mark(active === -1 ? last : active - 1);
        return;
      }
      case "Enter": {
        const picked = open ? shown[active] : undefined;
        if (picked) {
          event.preventDefault();
          go(picked.href);
        }
        return;
      }
      case "Escape":
        if (open) {
          event.preventDefault();
          close();
        }
        return;
    }
  });

  input.addEventListener("blur", close);
}
