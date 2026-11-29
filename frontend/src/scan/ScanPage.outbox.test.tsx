import { act, fireEvent, screen, within } from "@testing-library/preact";
import { describe, expect, type MockInstance, test, vi } from "vitest";
import { messages as pseudo } from "../locales/pseudo.po";
import { HTTP_STATUS } from "../shared/http-status";
import { say, speak } from "../shared/i18n";
import { STORAGE_KEY } from "../shared/outbox";
import {
  noAnswerMessage,
  notRecordedMessage,
  offlineMessage,
  problemWords,
} from "../shared/outbox-notes";
import { SETTLE_MS } from "../shared/settling";
import { testCatalogue } from "../testing/catalogue";
import { deferred, json, saved } from "../testing/fetch";
import { KEY, moveBody, outboxEntry, storeOutbox } from "../testing/saves";
import {
  expectBold,
  expectRefusal,
  expectSpaceBlank,
  fillMove,
  find,
  open,
  pick,
  ready,
  save,
  saveQueued,
  server,
  tap,
} from "../testing/scan-page";
import { itemsMessage, moveMessage } from "./batch";
import {
  cartMessage,
  fromMessage,
  sendingWhatMessage,
  toMessage,
  yourNameMessage,
} from "./CartForm";
import { kindWords } from "./cart";
import {
  cartsFromDeviceMessage,
  dismissMessage,
  sendingMessage,
} from "./OutboxList";

// The camera, faked: it sees whatever a test puts in `inView`.
vi.mock("./camera", () => ({ openCamera: vi.fn() }));

/** The browser says it is `online`, or not, and tells the page so. */
function setOnline(onLine: MockInstance<() => boolean>, online: boolean) {
  onLine.mockReturnValue(online);
  act(() => {
    window.dispatchEvent(new Event(online ? "online" : "offline"));
  });
}

describe("the batches listed in the outbox", () => {
  test("a refused batch says why in the alert's style, and lists its lines", async () => {
    const detail = [
      { type: "not_whole", loc: ["body", "lines", 1, "quantity"] },
    ];
    open(server(() => json({ detail }, HTTP_STATUS.unprocessableContent)).api);
    await ready();
    fillMove();
    find("LiteBeam");
    tap(screen.getByRole("button", { name: "LiteBeam 5AC" }));
    save();
    const note = await screen.findByText(
      (_, element) =>
        element?.classList.contains("alert") === true &&
        element.textContent ===
          `Not recorded.Line 2: ${problemWords("not_whole")}`,
    );
    // Only say(notRecordedMessage) in bold; in what follows, the line's number
    // the page wrote in italic (Ali, inventory-tng-93z); each problem on a
    // line of its own (Ali, 2026-11-20, inventory-tng-61ys).
    expectRefusal(
      note,
      say(notRecordedMessage),
      ["2"],
      [`Line 2: ${problemWords("not_whole")}`],
    );
    const entry = note.closest("li") as HTMLElement;
    // Numbered as the problems name them.
    expect(
      [...entry.querySelectorAll(":scope > ul li")].map(
        (each) => each.textContent,
      ),
    ).toEqual(["1. LiteBeam 5AC: 1", "2. Cat6 cable: 1 m"]);
    within(entry).getByRole("button", { name: say(dismissMessage) });
  });

  test("two batches under one key are listed each with its own lines, and dismissed alone (inventory-tng-suo)", async () => {
    // Saved, then queued again under its key by a tab of an older build,
    // changed, and refused as the key was used.
    const batch = (quantity: string) =>
      moveBody({ key: KEY, lines: [{ itemId: 101, quantity, unit: "m" }] });
    storeOutbox([
      outboxEntry({
        body: batch("1"),
        summary: { from: "Hub", to: "Van" },
        state: "saved",
        transactionId: 41,
      }),
      outboxEntry({
        body: batch("2"),
        summary: { from: "Hub", to: "Shelf" },
        state: "refused",
        reason: { code: "key_reused" },
      }),
    ]);
    const outbox = open();
    await ready();
    const row = (what: string) =>
      screen.getByText(what).closest("li") as HTMLElement;
    const lines = (what: string) =>
      [...row(what).querySelectorAll("ul li")].map((each) => each.textContent);
    const first = "Move: 1 item from Hub to Van";
    const second = "Move: 1 item from Hub to Shelf";
    expect(lines(first)).toEqual([]);
    expect(lines(second)).toEqual(["1. Cat6 cable: 2 m"]);
    // Each Dismiss is described by its batch's words, read out with it, so
    // two named alike are told apart (inventory-tng-zwnj).
    const dismiss = (what: string) =>
      screen.getByRole("button", {
        name: say(dismissMessage),
        description: what,
      });
    expect(row(first).contains(dismiss(first))).toBe(true);
    tap(dismiss(second));
    expect(screen.queryByText(second)).toBeNull();
    screen.getByText(first);
    expect(outbox.entries.value).toHaveLength(1);
    expect(outbox.entries.value[0]).not.toHaveProperty("dismissed");
  });

  test("a batch being sent keeps Dismiss's room, unseen, unfocusable and not read out, and shows it once saved (Ali, 2026-11-19, inventory-tng-2lad)", async () => {
    const answer = deferred();
    const outbox = open(server(() => answer.promise).api);
    await ready();
    fillMove();
    await saveQueued(outbox, 1);
    const entry = screen
      .getByText("Move: 1 item from Hub to Van")
      .closest("li") as HTMLElement;
    within(entry).getByText(say(sendingMessage));
    const room = within(entry).getByText(say(dismissMessage));
    expect(room.tagName).toBe("BUTTON");
    expect(room.classList).toContain("invisible");
    expect(room.getAttribute("aria-hidden")).toBe("true");
    expect(room.tabIndex).toBe(-1);
    expect(
      within(entry).queryByRole("button", { name: say(dismissMessage) }),
    ).toBeNull();
    answer.resolve(saved());
    await within(entry).findByText("Recorded (transaction 77).");
    const dismiss = within(entry).getByRole("button", {
      name: say(dismissMessage),
    });
    expect(dismiss.classList).not.toContain("invisible");
    expect(dismiss.tabIndex).toBe(0);
  });

  test("a batch queued is worded in the language spoken as it is shown, its places as named when queued (inventory-tng-ar8)", async () => {
    const answer = deferred();
    const outbox = open(server(() => answer.promise).api);
    await ready();
    fillMove();
    fireEvent.input(screen.getByLabelText("Loose m"), {
      target: { value: "2" },
    });
    await saveQueued(outbox, 1);
    const english = "Move: 1 item from Hub to Van";
    screen.getByText(`Sending: ${english}. A new cart is ready.`);
    screen.getByText(english);
    act(() => speak("pseudo", pseudo));
    const words = say(moveMessage, {
      items: say(itemsMessage, { count: 1 }),
      from: "Hub",
      to: "Van",
    });
    expect(words).not.toBe(english);
    screen.getByText(say(sendingWhatMessage, { what: words }));
    screen.getByText(words);
    expect(screen.queryByText(english)).toBeNull();
  });

  test("a cart's problem puts in italic the counts the page wrote, not a name's numbers", async () => {
    const named = {
      ...testCatalogue,
      items: testCatalogue.items.map((item) =>
        item.id === 101 ? { ...item, name: "Cat 6 cable" } : item,
      ),
    };
    const { api } = server(saved, named);
    open(api);
    await ready();
    fillMove("Cat 6 cable");
    fireEvent.input(screen.getByLabelText("Loose m"), {
      target: { value: "1.2345" },
    });
    save();
    // Ali, inventory-tng-93z.
    expectBold(
      (await screen.findByText(/^Cat 6 cable: Enter the loose amount/)).closest(
        "li",
      ),
      "Cat 6 cable: Enter the loose amount in m, up to 3 decimals.",
      ["3"],
    );
  });

  test("a cart's problem puts in italic the counts the page wrote, even where a name is the same number", async () => {
    // The cart names what it quotes (batch.ts, toBatch), so the page's "3"
    // is not taken for the name "3" (inventory-tng-wyq).
    const named = {
      ...testCatalogue,
      items: testCatalogue.items.map((item) =>
        item.id === 101 ? { ...item, name: "3" } : item,
      ),
    };
    const { api } = server(saved, named);
    open(api);
    await ready();
    pick(say(yourNameMessage), "1");
    pick(say(fromMessage), "10");
    pick(say(toMessage), "12");
    find("3");
    tap(screen.getByRole("button", { name: "3" }));
    fireEvent.input(screen.getByLabelText("Loose m"), {
      target: { value: "1.2345" },
    });
    save();
    expectBold(
      (await screen.findByText(/^3: Enter the loose amount/)).closest("li"),
      "3: Enter the loose amount in m, up to 3 decimals.",
      ["3"],
    );
  });

  test("saved with no connection, the batch waits in the outbox", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { api } = server(() =>
      Promise.reject(new TypeError("Failed to fetch")),
    );
    const outbox = open(api);
    await ready();
    pick(say(yourNameMessage), "2");
    tap(screen.getByLabelText(say(kindWords.receipt)));
    pick(say(toMessage), "11");
    find("cable");
    tap(screen.getByRole("button", { name: "Cat6 cable" }));
    save();
    // A failure, in the alert's style, in bold, but not read out: every
    // note in the list is there as the page loads (Ali, inventory-tng-93z).
    const note = await screen.findByText(say(noAnswerMessage));
    expect(note.tagName).toBe("STRONG");
    expect(note.parentElement?.classList).toContain("alert");
    expect(outbox.entries.value[0]).toMatchObject({
      state: "waiting",
      summary: { from: null, to: "Hub › Shelf A" },
    });
  });

  test("while the browser is offline, a batch waiting for an answer says so, and online again, as before", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const onLine = vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    const { api } = server(() =>
      Promise.reject(new TypeError("Failed to fetch")),
    );
    open(api);
    await ready();
    fillMove();
    fireEvent.input(screen.getByLabelText(/^Loose/), {
      target: { value: "3" },
    });
    save();
    // Bold whole, in the alert's style (Ali, inventory-tng-wyq, 'Offline').
    const note = await screen.findByText(say(offlineMessage));
    expect(note.tagName).toBe("STRONG");
    expect(screen.queryByText(say(noAnswerMessage))).toBeNull();
    setOnline(onLine, true);
    await screen.findByText(say(noAnswerMessage));
    expect(screen.queryByText(say(offlineMessage))).toBeNull();
    setOnline(onLine, false);
    await screen.findByText(say(offlineMessage));
    onLine.mockRestore();
  });
});

describe("a double tap on Dismiss (Ali, 2026-11-27, inventory-tng-34ns)", () => {
  /** A save refused for its key, `at`, to `to`. */
  const refused = (to: string, at: number) =>
    outboxEntry({
      body: moveBody({ key: `00000000-0000-4000-8000-00000000000${at}` }),
      summary: { from: "Hub", to },
      queuedAt: at,
      state: "refused",
      reason: { code: "key_reused" },
    });
  /** Saves refused for their key, each to `to`, listed newest first. */
  function refusedTo(...places: string[]) {
    storeOutbox(places.map(refused));
  }
  /** The outbox as another tab leaves it: `saves`, told to this one. */
  const savedElsewhere = (...saves: ReturnType<typeof refused>[]) => {
    storeOutbox(saves);
    window.dispatchEvent(new StorageEvent("storage", { key: STORAGE_KEY }));
  };
  const words = (to: string) => `Move: 1 item from Hub to ${to}`;
  const dismissOf = (to: string) =>
    screen.getByRole("button", {
      name: say(dismissMessage),
      description: words(to),
    });
  const listHeading = () =>
    screen.getByRole("heading", { name: say(cartsFromDeviceMessage) });
  const cartHeading = () =>
    screen.getByRole("heading", { name: say(cartMessage) });

  test("one dismissed makes every entry's taps wait, and focuses the heading of the one that moved up", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    refusedTo("Van", "Shelf");
    open();
    await ready();
    fireEvent.click(dismissOf("Shelf"), { detail: 1 });
    expect(screen.queryByText(words("Shelf"))).toBeNull();
    await vi.waitFor(() => expect(document.activeElement?.id).toBe("outbox-0"));
    expect(document.activeElement?.textContent).toBe(words("Van"));
    // The second tap, on the one moved up: ignored, focus back on its
    // heading.
    const movedUp = dismissOf("Van");
    movedUp.focus();
    fireEvent.click(movedUp, { detail: 1 });
    screen.getByText(words("Van"));
    expect(document.activeElement?.id).toBe("outbox-0");
    // Pressed by key: ignored, focus left where the volunteer put it.
    movedUp.focus();
    fireEvent.click(movedUp, { detail: 0 });
    screen.getByText(words("Van"));
    expect(document.activeElement).toBe(movedUp);
    // Once settled, a tap is taken again.
    await vi.advanceTimersByTimeAsync(SETTLE_MS);
    fireEvent.click(dismissOf("Van"), { detail: 1 });
    expect(screen.queryByText(words("Van"))).toBeNull();
  });

  test("one saved in another tab as one is dismissed moves focus with the entry that moved up, not its place", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    refusedTo("Van", "Shelf", "Desk");
    open();
    await ready();
    // Listed Desk, Shelf, Van: Shelf goes, and before the list is drawn
    // again another tab saves one more, listed first.
    act(() => {
      fireEvent.click(dismissOf("Shelf"), { detail: 1 });
      savedElsewhere(refused("Van", 0), refused("Desk", 2), refused("Roof", 3));
    });
    screen.getByText(words("Roof"));
    await vi.waitFor(() =>
      expect(document.activeElement?.textContent).toBe(words("Van")),
    );
    // An ignored tap, once yet another is saved elsewhere, goes back to
    // Van's heading too.
    act(() => {
      savedElsewhere(
        refused("Van", 0),
        refused("Desk", 2),
        refused("Roof", 3),
        refused("Yard", 4),
      );
    });
    const tapped = dismissOf("Desk");
    tapped.focus();
    fireEvent.click(tapped, { detail: 1 });
    screen.getByText(words("Desk"));
    expect(document.activeElement?.textContent).toBe(words("Van"));
  });

  test("the last listed dismissed focuses the list's heading, and an ignored tap puts it back there", async () => {
    refusedTo("Van", "Shelf");
    open();
    await ready();
    fireEvent.click(dismissOf("Van"), { detail: 1 });
    await vi.waitFor(() => expect(document.activeElement).toBe(listHeading()));
    const above = dismissOf("Shelf");
    above.focus();
    fireEvent.click(above, { detail: 1 });
    screen.getByText(words("Shelf"));
    expect(document.activeElement).toBe(listHeading());
  });

  test("the only one dismissed keeps the list's space blank a moment, and focuses the Cart heading", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const tall = vi
      .spyOn(HTMLElement.prototype, "getBoundingClientRect")
      .mockReturnValue({ height: 240 } as DOMRect);
    refusedTo("Van");
    open();
    await ready();
    fireEvent.click(dismissOf("Van"), { detail: 1 });
    expect(screen.queryByText(say(cartsFromDeviceMessage))).toBeNull();
    await vi.waitFor(() => expect(document.activeElement).toBe(cartHeading()));
    await expectSpaceBlank(
      screen.getByRole("main").lastElementChild as HTMLElement,
      240,
      cartHeading,
    );
    tall.mockRestore();
  });

  test("focus moved by a Dismiss never scrolls the page", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const focus = vi.spyOn(HTMLElement.prototype, "focus");
    refusedTo("Van", "Shelf");
    open();
    await ready();
    fireEvent.click(dismissOf("Van"), { detail: 1 });
    await vi.waitFor(() => expect(document.activeElement).toBe(listHeading()));
    fireEvent.click(dismissOf("Shelf"), { detail: 1 });
    await vi.advanceTimersByTimeAsync(SETTLE_MS);
    fireEvent.click(dismissOf("Shelf"), { detail: 1 });
    await vi.waitFor(() => expect(document.activeElement).toBe(cartHeading()));
    // The list's heading twice, then the Cart's.
    const onHeadings = focus.mock.calls.filter(
      (_, at) => (focus.mock.contexts[at] as HTMLElement).tagName === "H2",
    );
    expect(onHeadings).toEqual([
      [{ preventScroll: true }],
      [{ preventScroll: true }],
      [{ preventScroll: true }],
    ]);
    focus.mockRestore();
  });
});
