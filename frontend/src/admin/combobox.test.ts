import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { HTTP_STATUS } from "../shared/http-status";
import { deferred, json } from "../testing/fetch";
import { type Suggestion, suggest } from "./combobox";

const found: Suggestion[] = [
  { name: "LiteBeam 5AC", hint: "Radios", href: "/admin/items?pick=1" },
  { name: "LiteAP", hint: "", href: "/admin/items?pick=2" },
];

let input: HTMLInputElement;
let asked: URL[];
let went: string[];
let answer: (init?: RequestInit) => Promise<Response>;

beforeEach(() => {
  vi.useFakeTimers();
  document.body.innerHTML = `<form><label>Find items
    <input name="q" data-suggest="/admin/items/suggest?show=all"></label></form>`;
  input = document.querySelector("input") as HTMLInputElement;
  asked = [];
  went = [];
  answer = async () => json(found, HTTP_STATUS.ok);
  suggest(input, {
    fetch: (async (url: URL, init?: RequestInit) => {
      asked.push(url);
      return answer(init);
    }) as typeof fetch,
    go: (href) => went.push(href),
  });
});

afterEach(() => {
  document.body.replaceChildren();
});

function list(): HTMLElement {
  return document.getElementById(
    input.getAttribute("aria-controls") ?? "",
  ) as HTMLElement;
}

/** Types `text` without waiting for the pause. */
function key(text: string) {
  input.value = text;
  input.dispatchEvent(new Event("input"));
}

async function type(text: string) {
  key(text);
  await vi.runAllTimersAsync();
}

/** Holds the next ask's answer until the test sends it. */
function hold(): (found: Suggestion[]) => void {
  const late = deferred();
  answer = () => late.promise;
  return (found) => late.resolve(json(found, HTTP_STATUS.ok));
}

function press(key: string): KeyboardEvent {
  const event = new KeyboardEvent("keydown", { key, cancelable: true });
  input.dispatchEvent(event);
  return event;
}

/** The list is closed, with nothing picked. */
function expectClosed() {
  expect(list().hidden).toBe(true);
  expect(input.getAttribute("aria-expanded")).toBe("false");
  expect(input.getAttribute("aria-activedescendant")).toBeNull();
}

/** The arrows open nothing, and Enter sends the form. */
function expectNothingToPick() {
  expect(press("ArrowDown").defaultPrevented).toBe(false);
  expect(list().hidden).toBe(true);
  expect(press("Enter").defaultPrevented).toBe(false);
  expect(went).toEqual([]);
}

describe("the search box", () => {
  it("is a combobox, closed at first", () => {
    expect(input.getAttribute("role")).toBe("combobox");
    expect(input.getAttribute("aria-expanded")).toBe("false");
    expect(list().getAttribute("role")).toBe("listbox");
    expect(list().hidden).toBe(true);
  });

  it("asks once typing pauses, keeping the list's filter", async () => {
    await type("lite");
    expect(asked).toHaveLength(1);
    expect(asked[0]?.pathname).toBe("/admin/items/suggest");
    expect(asked[0]?.searchParams.get("show")).toBe("all");
    expect(asked[0]?.searchParams.get("q")).toBe("lite");
    expect(input.getAttribute("aria-expanded")).toBe("true");
    const options = list().querySelectorAll('[role="option"]');
    expect([...options].map((option) => option.textContent)).toEqual([
      "LiteBeam 5ACRadios",
      "LiteAP",
    ]);
  });

  it("moves through them with the arrows, round through the box", async () => {
    await type("lite");
    press("ArrowDown");
    expect(input.getAttribute("aria-activedescendant")).toBe(
      list().children[0]?.id,
    );
    expect(list().children[0]?.getAttribute("aria-selected")).toBe("true");
    press("ArrowDown");
    press("ArrowDown");
    expect(input.hasAttribute("aria-activedescendant")).toBe(false);
    press("ArrowUp");
    expect(input.getAttribute("aria-activedescendant")).toBe(
      list().children[1]?.id,
    );
  });

  it("starts from the last with the up arrow", async () => {
    await type("lite");
    press("ArrowUp");
    expect(input.getAttribute("aria-activedescendant")).toBe(
      list().children[1]?.id,
    );
    press("ArrowUp");
    expect(input.getAttribute("aria-activedescendant")).toBe(
      list().children[0]?.id,
    );
  });

  it("sends the form on Enter once closed, though one was picked", async () => {
    await type("lite");
    press("ArrowDown");
    press("Escape");
    expect(press("Enter").defaultPrevented).toBe(false);
    expect(went).toEqual([]);
  });

  it("goes to the one picked with Enter", async () => {
    await type("lite");
    press("ArrowDown");
    expect(press("Enter").defaultPrevented).toBe(true);
    expect(went).toEqual(["/admin/items?pick=1"]);
  });

  it("sends the form on Enter with none picked", async () => {
    await type("lite");
    expect(press("Enter").defaultPrevented).toBe(false);
    expect(went).toEqual([]);
  });

  it("goes to one tapped", async () => {
    await type("lite");
    (list().children[1] as HTMLElement).click();
    expect(went).toEqual(["/admin/items?pick=2"]);
  });

  it("closes on Escape, and opens again with an arrow", async () => {
    await type("lite");
    expect(press("Escape").defaultPrevented).toBe(true);
    expect(list().hidden).toBe(true);
    expect(press("Escape").defaultPrevented).toBe(false);
    press("ArrowDown");
    expect(list().hidden).toBe(false);
  });

  it("closes when it loses focus", async () => {
    await type("lite");
    input.dispatchEvent(new Event("blur"));
    expect(input.getAttribute("aria-expanded")).toBe("false");
  });

  it("offers nothing for nothing typed, or nothing found", async () => {
    await type("  ");
    expect(asked).toHaveLength(0);
    answer = async () => json([], HTTP_STATUS.ok);
    await type("zzz");
    expect(list().hidden).toBe(true);
    expect(press("ArrowDown").defaultPrevented).toBe(false);
  });

  it("keeps quiet when asking fails", async () => {
    answer = async () =>
      new Response("", { status: HTTP_STATUS.internalServerError });
    await type("lite");
    expect(list().hidden).toBe(true);
    answer = async () => {
      throw new TypeError("offline");
    };
    await type("liteb");
    expect(list().hidden).toBe(true);
  });
});

describe("answers", () => {
  it("asks once for a burst of keys", async () => {
    key("li");
    await type("lite");
    expect(asked.map((url) => url.searchParams.get("q"))).toEqual(["lite"]);
  });

  it("never shows an older answer over a newer one", async () => {
    // The first ask answers only after the second; the guard holds even
    // for a fetch that ignores its abort.
    const older = hold();
    await type("lit");
    answer = async () => json(found.slice(1), HTTP_STATUS.ok);
    await type("lite");
    older(found);
    await vi.runAllTimersAsync();
    expect([...list().children].map((option) => option.textContent)).toEqual([
      "LiteAP",
    ]);
  });

  it("never shows an answer for text typed over since", async () => {
    const older = hold();
    await type("lit");
    key("litx");
    older(found);
    await vi.advanceTimersByTimeAsync(1);
    expect(list().hidden).toBe(true);
    expect(press("ArrowDown").defaultPrevented).toBe(false);
  });

  it("keeps a pick made while a newer answer was on its way", async () => {
    await type("lit");
    const late = hold();
    await type("lite");
    // Picked from the list for "lit", after "lite" was typed.
    press("ArrowDown");
    press("ArrowDown");
    late([
      ...found.slice(1),
      { name: "LiteBeam 5AC", hint: "Radios", href: "/x" },
    ]);
    await vi.runAllTimersAsync();
    expect(input.getAttribute("aria-activedescendant")).toBe(
      list().children[0]?.id,
    );
    expect(list().children[0]?.getAttribute("aria-selected")).toBe("true");
    press("Enter");
    expect(went).toEqual(["/admin/items?pick=2"]);
  });

  it("drops a pick when a newer answer no longer offers it", async () => {
    await type("lit");
    const late = hold();
    await type("lite");
    press("ArrowDown");
    late(found.slice(1));
    await vi.runAllTimersAsync();
    expect(input.hasAttribute("aria-activedescendant")).toBe(false);
    expect(press("Enter").defaultPrevented).toBe(false);
    expect(went).toEqual([]);
  });
});

describe("the list offers only an answer for the text in the box", () => {
  const failures: [string, () => Promise<Response>][] = [
    [
      "a refusal",
      async () => new Response("", { status: HTTP_STATUS.internalServerError }),
    ],
    [
      "being offline",
      async () => {
        throw new TypeError("offline");
      },
    ],
    ["a body that is no list", async () => json(null, HTTP_STATUS.ok)],
  ];

  it.each(failures)("drops the older list on %s", async (_, failing) => {
    await type("lit");
    answer = failing;
    await type("litex");
    expectClosed();
    expectNothingToPick();
  });

  it.each(failures)(
    "drops a pick from the older list on %s",
    async (_, failing) => {
      await type("lit");
      answer = failing;
      key("litex");
      press("ArrowDown");
      expect(input.getAttribute("aria-activedescendant")).not.toBeNull();
      await vi.runAllTimersAsync();
      expectClosed();
    },
  );

  it("keeps the list open while an ask is aborted by newer typing", async () => {
    await type("lit");
    answer = (init) =>
      new Promise((_, reject) =>
        init?.signal?.addEventListener("abort", () =>
          reject(new DOMException("Aborted", "AbortError")),
        ),
      );
    await type("lite");
    key("liteb");
    await vi.advanceTimersByTimeAsync(1);
    expect(list().hidden).toBe(false);
  });

  it("does not open a closed list again once the text has changed", async () => {
    await type("lite");
    press("Escape");
    key("litex");
    expectNothingToPick();
  });

  it("does not open a closed list again once the form is reset", async () => {
    await type("lite");
    press("Escape");
    input.form?.reset();
    expectNothingToPick();
  });

  it("closes when the form is reset with the list open", async () => {
    await type("lite");
    press("ArrowDown");
    input.form?.reset();
    expectClosed();
    expectNothingToPick();
  });

  it("opens again for the text it answered, an arrow moving to the first", async () => {
    await type("lite");
    press("Escape");
    expect(input.getAttribute("aria-expanded")).toBe("false");
    press("ArrowDown");
    expect(list().hidden).toBe(false);
    expect(input.getAttribute("aria-expanded")).toBe("true");
    expect(input.getAttribute("aria-activedescendant")).toBe(
      list().children[0]?.id,
    );
  });

  it("closes at once when the box is emptied", async () => {
    await type("lite");
    press("ArrowDown");
    key("");
    expectClosed();
    expectNothingToPick();
  });
});

describe("typing after a pick", () => {
  it("drops the pick, so Enter sends the new text", async () => {
    await type("lite");
    press("ArrowDown");
    key("litex");
    expect(input.hasAttribute("aria-activedescendant")).toBe(false);
    expect(press("Enter").defaultPrevented).toBe(false);
    await vi.runAllTimersAsync();
    expect(input.hasAttribute("aria-activedescendant")).toBe(false);
    expect(went).toEqual([]);
  });
});

describe("closing", () => {
  it("drops what typing had started", async () => {
    key("lite");
    input.dispatchEvent(new Event("blur"));
    await vi.runAllTimersAsync();
    expect(asked).toHaveLength(0);
    expect(list().hidden).toBe(true);
  });

  const closes: [string, () => void][] = [
    ["Escape", () => press("Escape")],
    ["leaving the box", () => input.dispatchEvent(new Event("blur"))],
    ["a form reset", () => input.form?.reset()],
  ];

  it.each(closes)(
    "drops an answer already on its way, on %s",
    async (_, closing) => {
      await type("lit");
      const late = hold();
      await type("lite");
      expect(asked).toHaveLength(2);
      closing();
      late(found);
      await vi.runAllTimersAsync();
      expectClosed();
      expectNothingToPick();
    },
  );
});
