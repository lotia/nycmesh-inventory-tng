import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { HTTP_STATUS } from "../shared/http-status";
import { deferred, json } from "../testing/fetch";
import { pageShown } from "../testing/page-shown";
import { type Suggestion, suggest } from "./combobox";

const found: Suggestion[] = [
  { name: "LiteBeam 5AC", hint: "Radios", href: "/admin/items?pick=1" },
  { name: "LiteAP", hint: "", href: "/admin/items?pick=2" },
];

let input: HTMLInputElement;
let asked: URL[];
let went: string[];
let answer: (init?: RequestInit) => Promise<Response>;

/** The default answer: both suggestions. */
const answerFound = async () => json(found, HTTP_STATUS.ok);
/** The server refusing the ask. */
const refused = async () =>
  new Response("", { status: HTTP_STATUS.internalServerError });

beforeEach(() => {
  vi.useFakeTimers();
  document.body.innerHTML = `<form><label>Find items
    <input name="q" data-suggest="/admin/items/suggest?show=all"></label></form>`;
  input = document.querySelector("input") as HTMLInputElement;
  asked = [];
  went = [];
  answer = answerFound;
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

function press(key: string, held: KeyboardEventInit = {}): KeyboardEvent {
  const event = new KeyboardEvent("keydown", {
    key,
    cancelable: true,
    ...held,
  });
  input.dispatchEvent(event);
  return event;
}

/** The list is closed, with nothing picked. */
function expectClosed() {
  expect(list().hidden).toBe(true);
  expect(input.getAttribute("aria-expanded")).toBe("false");
  expect(input.getAttribute("aria-activedescendant")).toBeNull();
}

/** Enter sends the form, going to no suggestion. */
function expectEnterSends() {
  expect(press("Enter").defaultPrevented).toBe(false);
  expect(went).toEqual([]);
}

/** The arrows open nothing, and Enter sends the form. */
function expectNothingToPick() {
  expect(press("ArrowDown").defaultPrevented).toBe(false);
  expect(list().hidden).toBe(true);
  expectEnterSends();
}

/** Presses `arrow`, which asks at once, and waits for the answer. */
async function expectArrowAsks(text: string, arrow = "ArrowDown") {
  const before = asked.length;
  expect(press(arrow).defaultPrevented).toBe(true);
  await vi.runAllTimersAsync();
  expect(asked).toHaveLength(before + 1);
  expect(asked.at(-1)?.searchParams.get("q")).toBe(text);
  expect(list().hidden).toBe(false);
  expect(input.getAttribute("aria-expanded")).toBe("true");
  // Opened as typing's answer opens it, with none picked.
  expect(input.getAttribute("aria-activedescendant")).toBeNull();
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
    expectEnterSends();
  });

  it("goes to the one picked with Enter", async () => {
    await type("lite");
    press("ArrowDown");
    expect(press("Enter").defaultPrevented).toBe(true);
    expect(went).toEqual(["/admin/items?pick=1"]);
  });

  it("sends the form on Enter with none picked", async () => {
    await type("lite");
    expectEnterSends();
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
    expect(input.getAttribute("aria-expanded")).toBe("true");
    expect(input.getAttribute("aria-activedescendant")).toBe(
      list().children[0]?.id,
    );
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
    // Nothing found is an answer, so an arrow asks nothing more.
    expect(press("ArrowDown").defaultPrevented).toBe(false);
    await vi.runAllTimersAsync();
    expect(asked).toHaveLength(1);
  });

  it("keeps quiet when asking fails", async () => {
    answer = refused;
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
    expectEnterSends();
  });
});

/** Each way of being done with the suggestions but a pick. */
const closes: [string, () => void][] = [
  ["Escape", () => press("Escape")],
  ["leaving the box", () => input.dispatchEvent(new Event("blur"))],
  ["a form reset", () => input.form?.reset()],
  [
    "sending the form",
    () => input.form?.dispatchEvent(new SubmitEvent("submit")),
  ],
];

/** Each way an ask can fail: none of them answers its text. */
const failures: [string, () => Promise<Response>][] = [
  ["a refusal", refused],
  [
    "being offline",
    async () => {
      throw new TypeError("offline");
    },
  ],
  ["a body that is no list", async () => json(null, HTTP_STATUS.ok)],
];

describe("the list offers only an answer for the text in the box", () => {
  it.each(failures)("drops the older list on %s", async (_, failing) => {
    await type("lit");
    answer = failing;
    await type("litex");
    expectClosed();
    expectEnterSends();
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

  it.each([
    ["the text has changed", () => key("litex")],
    ["the form is reset", () => input.form?.reset()],
  ])("does not open a closed list again once %s", async (_, changing) => {
    await type("lite");
    press("Escape");
    changing();
    expectNothingToPick();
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
  // The list may be open with an older answer, or not opened yet.
  it.each(
    [true, false].flatMap((open) =>
      closes.map(([name, closing]) => [name, open, closing] as const),
    ),
  )(
    "drops an answer on its way, on %s with the list open: %s",
    async (_, open, closing) => {
      if (open) await type("lit");
      const late = hold();
      await type("lite");
      expect(asked).toHaveLength(open ? 2 : 1);
      expect(list().hidden).toBe(!open);
      closing();
      late(found);
      await vi.runAllTimersAsync();
      expectClosed();
      expectEnterSends();
    },
  );

  it.each(closes)(
    "drops typing's pause with the list closed, on %s",
    async (_, closing) => {
      key("lite");
      closing();
      await vi.runAllTimersAsync();
      expect(asked).toHaveLength(0);
      expectClosed();
    },
  );

  it("Escape on a closed list drops an answer on its way", async () => {
    await type("lit");
    press("Escape");
    const late = hold();
    await type("lite");
    expect(press("Escape").defaultPrevented).toBe(false);
    late(found);
    await vi.runAllTimersAsync();
    expectClosed();
    expectEnterSends();
  });

  const picks: [string, () => void][] = [
    ["Enter", () => press("Enter")],
    ["a tap", () => (list().children[0] as HTMLElement).click()],
  ];

  it.each(picks)(
    "closes on a pick, dropping an answer on its way, with %s",
    async (_, picking) => {
      await type("lit");
      const late = hold();
      await type("lite");
      press("ArrowDown");
      picking();
      expect(went).toEqual(["/admin/items?pick=1"]);
      expectClosed();
      late(found);
      await vi.runAllTimersAsync();
      expectClosed();
    },
  );
});

describe("back to a kept page", () => {
  it.each([
    ["open", () => press("ArrowDown")],
    ["closed", () => press("Escape")],
  ])("forgets the suggestions, with the list %s", async (_, leaving) => {
    await type("lite");
    leaving();
    pageShown(true);
    expectClosed();
    expect(list().children).toHaveLength(0);
    expectEnterSends();
  });

  it.each(["ArrowDown", "ArrowUp"])(
    "asks again on %s, for the text in the box",
    async (arrow) => {
      await type("lite");
      press("Escape");
      pageShown(true);
      answer = async () => json([found[1]], HTTP_STATUS.ok);
      await expectArrowAsks("lite", arrow);
      expect(list().textContent).toBe("LiteAP");
    },
  );

  it("drops an answer on its way when Back brings the page back", async () => {
    const late = hold();
    await type("lite");
    pageShown(true);
    late(found);
    await vi.runAllTimersAsync();
    expectClosed();
    expect(list().children).toHaveLength(0);
  });

  it("keeps the suggestions on a page shown afresh", async () => {
    await type("lite");
    press("Escape");
    pageShown(false);
    press("ArrowDown");
    expect(list().hidden).toBe(false);
    expect(asked).toHaveLength(1);
  });
});

describe("an arrow with text in the box and no answer for it", () => {
  it.each(["ArrowDown", "ArrowUp"])(
    "asks on %s on a fresh load with text in the box",
    async (arrow) => {
      input.value = "litex";
      await expectArrowAsks("litex", arrow);
    },
  );

  it("asks for all the text, over the server's limit too, as typing does", async () => {
    const long = "lite".repeat(100);
    input.value = long;
    await expectArrowAsks(long);
  });

  // A reset empties the box, so leaves nothing to ask for.
  it.each(closes.filter(([name]) => name !== "a form reset"))(
    "asks again after %s dropped an ask",
    async (_, closing) => {
      const late = hold();
      await type("lite");
      closing();
      late(found);
      await vi.runAllTimersAsync();
      expectClosed();
      answer = answerFound;
      await expectArrowAsks("lite");
    },
  );

  it.each(failures)(
    "asks again after %s, which answers nothing",
    async (_, failing) => {
      answer = failing;
      await type("lite");
      expectClosed();
      answer = answerFound;
      await expectArrowAsks("lite");
    },
  );

  it("asks again after a bad address, which answers nothing", async () => {
    const address = input.dataset.suggest;
    input.dataset.suggest = "http://[";
    input.value = "lite";
    expect(press("ArrowDown").defaultPrevented).toBe(true);
    await vi.runAllTimersAsync();
    expect(asked).toHaveLength(0);
    expectClosed();
    input.dataset.suggest = address;
    await expectArrowAsks("lite");
  });

  it.each([
    ["an arrow", () => press("ArrowDown")],
    ["typing", () => key("lite")],
  ])("asks only once while %s's ask is on its way", async (_, asking) => {
    input.value = "lite";
    const late = hold();
    asking();
    press("ArrowDown");
    press("ArrowUp");
    await vi.runAllTimersAsync();
    expect(asked).toHaveLength(1);
    late(found);
    await vi.runAllTimersAsync();
    expect(list().hidden).toBe(false);
    expect(asked).toHaveLength(1);
  });

  it("asks on each press of an arrow, not on a held one's repeats", async () => {
    answer = refused;
    input.value = "lite";
    press("ArrowDown");
    await vi.runAllTimersAsync();
    expect(asked).toHaveLength(1);
    expect(press("ArrowDown", { repeat: true }).defaultPrevented).toBe(false);
    await vi.runAllTimersAsync();
    expect(asked).toHaveLength(1);
    answer = answerFound;
    await expectArrowAsks("lite");
  });

  describe("a held arrow's repeats move through a list on screen", () => {
    /** Holds `arrow` down for one more repeat; the mark is then on
     * option `at`, or on the box itself with -1. */
    function repeatTo(arrow: string, at: number) {
      expect(press(arrow, { repeat: true }).defaultPrevented).toBe(true);
      expect(input.getAttribute("aria-activedescendant")).toBe(
        at === -1 ? null : list().children[at]?.id,
      );
    }

    it("one option a repeat, round through the box and back", async () => {
      await type("lite");
      repeatTo("ArrowDown", 0);
      repeatTo("ArrowDown", 1);
      repeatTo("ArrowDown", -1);
      repeatTo("ArrowUp", 1);
      repeatTo("ArrowUp", 0);
    });

    it("through the list the press's ask opened", async () => {
      input.value = "lite";
      const late = hold();
      expect(press("ArrowDown").defaultPrevented).toBe(true);
      press("ArrowDown", { repeat: true });
      late(found);
      await vi.runAllTimersAsync();
      expect(asked).toHaveLength(1);
      expect(list().hidden).toBe(false);
      expect(input.getAttribute("aria-activedescendant")).toBeNull();
      repeatTo("ArrowDown", 0);
      repeatTo("ArrowDown", 1);
    });
  });

  it.each([
    ["empty", ""],
    ["only spaces", "   "],
  ])("asks nothing with the box %s", async (_, text) => {
    input.value = text;
    expectNothingToPick();
    await vi.runAllTimersAsync();
    expect(asked).toHaveLength(0);
  });

  it.each([
    ["Shift", { shiftKey: true }],
    ["Control", { ctrlKey: true }],
    ["Meta", { metaKey: true }],
  ])("leaves an arrow held with %s to the browser", async (_, held) => {
    input.value = "lite";
    expect(press("ArrowUp", held).defaultPrevented).toBe(false);
    await vi.runAllTimersAsync();
    expect(asked).toHaveLength(0);
    await type("lite");
    expect(press("ArrowDown", held).defaultPrevented).toBe(false);
    expect(input.getAttribute("aria-activedescendant")).toBeNull();
  });
});

describe("an input method composing text", () => {
  // Its arrows choose a candidate, its Enter commits it and its Escape
  // drops it. Which browser sends what is in shared/composing.test.ts.
  const composing: KeyboardEventInit = { isComposing: true, keyCode: 229 };
  const keys = ["ArrowDown", "ArrowUp", "Enter", "Escape"];

  it.each(keys)("leaves %s to it, with the list open", async (each) => {
    await type("lite");
    press("ArrowDown");
    expect(press(each, composing).defaultPrevented).toBe(false);
    expect(list().hidden).toBe(false);
    expect(input.getAttribute("aria-activedescendant")).toBe(`${list().id}-0`);
    expect(went).toEqual([]);
  });

  it.each(keys)(
    "leaves %s to it, with no answer for the text",
    async (each) => {
      input.value = "lite";
      expect(press(each, composing).defaultPrevented).toBe(false);
      await vi.runAllTimersAsync();
      expect(asked).toHaveLength(0);
      expect(list().hidden).toBe(true);
    },
  );

  it("leaves an answer on its way to come, on Escape", async () => {
    await type("lit");
    const late = hold();
    await type("lite");
    press("Escape", composing);
    late(found);
    await vi.runAllTimersAsync();
    expect(list().hidden).toBe(false);
  });

  it("goes to the one picked with an Android keyboard's Enter", async () => {
    await type("lite");
    press("ArrowDown");
    const enter = { isComposing: true, keyCode: 13 };
    expect(press("Enter", enter).defaultPrevented).toBe(true);
    expect(went).toEqual(["/admin/items?pick=1"]);
  });

  // As typing does, so the list follows the text being composed, as
  // established comboboxes do (inventory-tng-vami).
  it("asks for the text being composed once typing pauses", async () => {
    input.value = "りて";
    input.dispatchEvent(new InputEvent("input", { isComposing: true }));
    await vi.runAllTimersAsync();
    expect(asked.map((url) => url.searchParams.get("q"))).toEqual(["りて"]);
  });
});
