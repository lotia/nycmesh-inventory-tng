import { fireEvent, screen, within } from "@testing-library/preact";
import { describe, expect, test, vi } from "vitest";
import { HTTP_STATUS } from "../shared/http-status";
import { say } from "../shared/i18n";
import { STORAGE_KEY as OUTBOX_KEY } from "../shared/outbox";
import { SETTLE_MS } from "../shared/settling";
import { telemetry } from "../shared/telemetry";
import { json, tooOld } from "../testing/fetch";
import {
  AT,
  addedBack,
  boxes,
  discardOf,
  heading,
  lastDiscard,
  leaveCart,
  leaveSave,
  listing,
  noted,
  notKept,
} from "../testing/older-list";
import {
  KEY,
  keep,
  keepOlderCart,
  moveBody,
  olderSave,
  outboxEntry,
  storeOutbox,
} from "../testing/saves";
import {
  expectBold,
  expectRefusal,
  expectSpaceBlank,
  fillMove,
  open,
  ready,
  save,
  saves,
  selected,
  server,
  status,
  storedCart,
  tap,
  UUID,
} from "../testing/scan-page";
import { refusingWrites } from "../testing/storage";
import {
  cartMessage,
  fromMessage,
  installNumberMessage,
  nothingInCartMessage,
  notRemovedMessage,
  toMessage,
  yourNameMessage,
} from "./CartForm";
import { removeMessage } from "./CartLine";
import { STORAGE_KEY as CART_KEY, freshCart, storeCart } from "./cart";
import {
  addToCartMessage,
  confirmDiscardMessage,
  discardMessage,
  keepItMessage,
} from "./Notes";
import {
  cannotAddMessage,
  cartNotEmptyMessage,
  changedCheckAgainMessage,
  changedElsewhereMessage,
  changedNotDiscardedMessage,
  fixThenRecordMessage,
  notDiscardedMessage,
  somethingMessage,
} from "./OlderList";
import { cartsFromDeviceMessage } from "./OutboxList";
import { rescanMessage } from "./older-to-cart";

// The camera, faked: it sees whatever a test puts in `inView`.
vi.mock("./camera", () => ({ openCamera: vi.fn() }));

describe("what an older build left", () => {
  // Failures, in bold (Ali, inventory-tng-93z).
  const notDiscarded = say(notDiscardedMessage);
  const notRemoved = say(notRemovedMessage);
  const rescan = say(rescanMessage);
  const older = "2026-11-12T09:00:00.000Z";
  const at = new Date(AT).toLocaleString([], {
    dateStyle: "medium",
    timeStyle: "short",
  });

  test("each is listed in words, and counted once as found", async () => {
    const record = vi.spyOn(telemetry, "record");
    leaveSave();
    leaveCart();
    open();
    await ready();
    const [save, cart] = listing().querySelector("ul")?.children ?? [];
    expect(save?.textContent).toContain("Moving stock from Hub to Van, by Ada");
    within(save as HTMLElement).getByText(
      `Kept on this device ${at}, not sent.`,
    );
    within(save as HTMLElement).getByText("LiteBeam 5AC: 2 × Box");
    // What cannot go back says why under it, in the alert's style, in
    // bold, and has its own Discard.
    const taken = within(save as HTMLElement)
      .getByText("Cat6 cable: 3 m from an open package")
      .closest("li") as HTMLElement;
    expectBold(within(taken).getByText(noted(rescan)), rescan);
    within(taken).getByRole("button", { name: say(discardMessage) });
    // What goes back has none.
    expect(
      within(
        within(save as HTMLElement)
          .getByText("LiteBeam 5AC: 2 × Box")
          .closest("li") as HTMLElement,
      ).queryByRole("button"),
    ).toBeNull();
    expect(cart?.textContent).toContain(
      "A cart: taking it to an install from Van for install 456, by Grace",
    );
    within(cart as HTMLElement).getByText(`Added on ${at} but not sent`);
    within(cart as HTMLElement).getByText("Cat6 cable: 12.5 m");
    expect(record.mock.calls.map(([event]) => event)).toEqual([
      { kind: "older_storage", held: "saves", action: "found" },
      { kind: "older_storage", held: "cart", action: "found" },
    ]);
    record.mockRestore();
  });

  test("each says the time it was kept, so two of one day differ", async () => {
    // Two saves and a cart of one day, by the device's clock (Ali,
    // 2026-11-16, inventory-tng-6fl).
    const morning = new Date(2026, 10, 14, 9, 30).getTime();
    const afternoon = new Date(2026, 10, 14, 14, 5).getTime();
    leaveSave({ queuedAt: morning });
    const [kept] = JSON.parse(
      localStorage.getItem("inventory.outbox.v3") ?? "[]",
    );
    keep("inventory.outbox.v3", [
      kept,
      {
        ...kept,
        body: { ...kept.body, key: "other" },
        queuedAt: afternoon,
      },
    ]);
    leaveCart({ usedAt: afternoon });
    open();
    await ready();
    const time = (at: number) =>
      new Date(at).toLocaleTimeString([], { timeStyle: "short" });
    const [first, second, cart] = [
      ...(listing().querySelector("ul")?.children ?? []),
    ].map((entry) => entry.querySelector("small")?.textContent ?? "");
    expect(first).toMatch(/^Kept on this device .+, not sent\.$/);
    expect(first).toContain(time(morning));
    expect(second).toContain(time(afternoon));
    expect(second).not.toBe(first);
    expect(cart).toMatch(/^Added on .+ but not sent$/);
    expect(cart).toContain(time(afternoon));
  });

  test("each kind, and what the catalogue no longer has, are told plainly", async () => {
    const save = (key: string, body: object, fields = {}) =>
      olderSave(
        { key, volunteerId: 99, lines: [], ...body },
        { queuedAt: null, ...fields },
      );
    keep("inventory.outbox.v3", [
      save("a", { kind: "report", fromLocationId: 10, usedUp: [KEY] }),
      save("b", {
        kind: "open",
        fromLocationId: 10,
        toLocationId: 10,
        lines: [{ itemId: 101, quantity: "305", packageId: 1001 }],
        // Not whole, so listed, not put in the cart.
        usedUp: [KEY],
      }),
      save("c", {
        kind: "receipt",
        toLocationId: 98,
        lines: [
          { itemId: 100, quantity: "4", packageId: 1000 },
          { itemId: 100, quantity: "3" },
          { itemId: 101, quantity: "0" },
          { itemId: 999, quantity: "1" },
        ],
      }),
      save("d", { kind: "install", installNumber: 77 }, { state: "refused" }),
    ]);
    open();
    await ready();
    const [report, opening, receipt, install] =
      listing().querySelector("ul")?.children ?? [];
    expect(report?.textContent).toContain(
      "Saying what is on open packages at HubKept on this device, not sent.",
    );
    // Nothing in it can go in the cart: discarding is all there is.
    expect(
      within(report as HTMLElement).queryByRole("button", {
        name: say(addToCartMessage),
      }),
    ).toBeNull();
    within(opening as HTMLElement).getByText("Cat6 cable: 1 × Spool");
    expect(receipt?.textContent).toContain(
      "Receiving stock to a place no longer in the catalogue",
    );
    within(receipt as HTMLElement).getByText("LiteBeam 5AC: 1 × Box, 3 loose");
    // Gone, it says how much (Ali, inventory-tng-93z).
    within(receipt as HTMLElement).getByText(
      "An item no longer in the catalogue: 1",
    );
    expect(install?.textContent).toContain(
      "Taking it to an install for install 77Add it to the cart, fix that, then record it.",
    );
  });

  test("a save of no kind this build knows is something saved", async () => {
    keep("inventory.outbox.v3", [
      olderSave({
        key: KEY,
        kind: "teleport",
        lines: [{ itemId: 102, quantity: "1" }],
      }),
    ]);
    open();
    await ready();
    within(listing()).getByText(say(somethingMessage));
  });

  test("a browser that will not keep the cart keeps the older one", async () => {
    leaveSave();
    open();
    await ready();
    const setItem = refusingWrites();
    tap(within(listing()).getByRole("button", { name: say(addToCartMessage) }));
    setItem.mockRestore();
    expect(within(listing()).getByText(notKept).tagName).toBe("STRONG");
    // Not filled either: saved from here, then put back, it would go twice.
    screen.getByText(say(nothingInCartMessage));
    expect(selected(say(fromMessage))).not.toBe("10");
    expect(localStorage.getItem("inventory.outbox.v3")).not.toBeNull();
  });

  test("a browser that will not forget a discarded one says so", async () => {
    leaveSave();
    const [first] = JSON.parse(
      localStorage.getItem("inventory.outbox.v3") ?? "",
    );
    keep("inventory.outbox.v3", [
      first,
      { ...first, body: { ...first.body, key: "other" } },
    ]);
    open();
    await ready();
    const setItem = refusingWrites();
    const [save] = within(listing()).getAllByRole("listitem");
    tap(lastDiscard(save as HTMLElement));
    tap(lastDiscard(save as HTMLElement));
    setItem.mockRestore();
    expect(within(listing()).getByText(notDiscarded).tagName).toBe("STRONG");
    expect(
      JSON.parse(localStorage.getItem("inventory.outbox.v3") ?? ""),
    ).toHaveLength(2);
  });

  test("a browser that will not forget the older one says so", async () => {
    leaveSave();
    const [first] = JSON.parse(
      localStorage.getItem("inventory.outbox.v3") ?? "",
    );
    keep("inventory.outbox.v3", [
      first,
      { ...first, body: { ...first.body, key: "other" } },
    ]);
    open();
    await ready();
    const setItem = refusingWrites("inventory.outbox.v3");
    tap(
      within(listing()).getAllByRole("button", {
        name: say(addToCartMessage),
      })[0] as HTMLElement,
    );
    setItem.mockRestore();
    expect(screen.getByText(notRemoved).tagName).toBe("STRONG");
    expect(selected(say(fromMessage))).toBe("10");
  });

  test("an older cart discarded goes", async () => {
    const record = vi.spyOn(telemetry, "record");
    leaveCart();
    open();
    await ready();
    tap(lastDiscard());
    tap(lastDiscard());
    expect(localStorage.getItem("inventory.cart.v1")).toBeNull();
    expect(record).toHaveBeenCalledWith({
      kind: "older_storage",
      held: "cart",
      action: "discarded",
    });
    record.mockRestore();
  });

  test("one gone meanwhile, discarded, just goes from the list", async () => {
    leaveSave();
    open();
    await ready();
    tap(lastDiscard());
    // Sent by an older tab, the storage event not yet heard.
    localStorage.removeItem("inventory.outbox.v3");
    tap(lastDiscard());
    expect(screen.queryByText(heading)).toBeNull();
  });

  test("a cart's line with nothing readable in it is not told", async () => {
    keepOlderCart({
      lines: [
        { itemId: 100, packages: { 1000: "some" }, loose: "lots" },
        { itemId: 101, packages: {}, loose: "2" },
        // Not whole, so listed, not put in the cart.
        { loose: 1 },
      ],
    });
    open();
    await ready();
    expect(within(listing()).queryByText(/LiteBeam/)).toBeNull();
    within(listing()).getByText("Cat6 cable: 2 m");
  });

  test("one an older build left under this build's key, held back as too old, goes back in the empty cart, and this tab is not too old", async () => {
    storeOutbox([outboxEntry({ build: older, queuedAt: AT })], older);
    // A server whose oldest build is after `older`.
    const { api } = server(() => json(tooOld, HTTP_STATUS.conflict));
    const outbox = open(api);
    await ready();
    await screen.findByText(addedBack);
    expect(outbox.builds.newer.value).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByText(say(cartsFromDeviceMessage))).toBeNull();
    expect(screen.queryByText(heading)).toBeNull();
    expect(
      (screen.getByLabelText("Box (4 each)") as HTMLInputElement).value,
    ).toBe("2");
    // Gone from the outbox, whose key stays.
    expect(JSON.parse(localStorage.getItem(OUTBOX_KEY) ?? "").entries).toEqual(
      [],
    );
  });

  test("one another tab held back as too old is listed here, and goes when put back there", async () => {
    open();
    await ready();
    // A cart with lines takes none without a tap.
    fillMove();
    expect(screen.queryByText(heading)).toBeNull();
    storeOutbox(
      [outboxEntry({ build: older, state: "too_old", queuedAt: AT })],
      older,
    );
    window.dispatchEvent(new StorageEvent("storage", { key: OUTBOX_KEY }));
    await vi.waitFor(() =>
      within(listing()).getByText(`Kept on this device ${at}, not sent.`),
    );
    // Put back in the cart there.
    storeOutbox([]);
    window.dispatchEvent(new StorageEvent("storage", { key: OUTBOX_KEY }));
    await vi.waitFor(() => expect(screen.queryByText(heading)).toBeNull());
  });

  test("a refused one says why", async () => {
    leaveSave({
      state: "refused",
      note: "Not saved. Line 1: no. Line 2: gone",
    });
    open();
    await ready();
    // In the alert's style: "Not saved." in bold, the rest not, its
    // numbers in italic (Ali, inventory-tng-93z), each problem on a line
    // of its own (Ali, 2026-11-20, inventory-tng-61ys).
    const why = within(listing()).getByText(
      noted(`Not saved.Line 1: no.Line 2: gone ${say(fixThenRecordMessage)}`),
    );
    expectRefusal(
      why,
      "Not saved.",
      ["1", "2"],
      ["Line 1: no.", "Line 2: gone"],
    );
    // What to do, in bold as after any other refusal (row 11).
    expect(
      [...why.querySelectorAll("strong")].map((each) => each.textContent),
    ).toEqual(["Not saved.", say(fixThenRecordMessage)]);
  });

  test("put in the cart, it fills the cart, goes from the list, and saves as any cart", async () => {
    const record = vi.spyOn(telemetry, "record");
    leaveSave();
    const { api, sent } = server();
    const outbox = open(api);
    await ready();
    tap(within(listing()).getByRole("button", { name: say(addToCartMessage) }));
    expect(screen.queryByText(heading)).toBeNull();
    expect(localStorage.getItem("inventory.outbox.v3")).toBeNull();
    screen.getByText(addedBack);
    // Each note left behind, naming its item (Ali, inventory-tng-0su).
    screen.getByText(`Cat6 cable: ${rescan}`);
    expect(selected(say(yourNameMessage))).toBe("1");
    expect(selected(say(fromMessage))).toBe("10");
    expect(selected(say(toMessage))).toBe("12");
    expect(
      (screen.getByLabelText("Box (4 each)") as HTMLInputElement).value,
    ).toBe("2");
    expect(record).toHaveBeenCalledWith({
      kind: "older_storage",
      held: "saves",
      action: "put_in_cart",
    });
    record.mockRestore();
    // The cable taken from an open package is left out, not put back as
    // its item's empty line.
    expect(screen.queryByText("Cat6 cable")).toBeNull();
    save();
    await screen.findByText(/^Sending: /);
    await vi.waitFor(() => expect(saves(sent)).toHaveLength(1));
    expect(outbox.entries.value[0]?.body).toMatchObject({
      kind: "move",
      fromLocationId: 10,
      toLocationId: 12,
      lines: [{ itemId: 100, packageId: 1000, quantity: "8" }],
    });
    // Under its key, which an older build's tab may have saved meanwhile.
    expect(outbox.entries.value[0]?.body.key).toBe(KEY);
    expect(outbox.entries.value[0]?.putBack).toBe(true);
  });

  test("one that only took from an open package has nothing to put back: its line, discarded, takes it", async () => {
    const record = vi.spyOn(telemetry, "record");
    leaveSave(
      {},
      {
        lines: [{ itemId: 101, quantity: "3", openPackageKey: KEY }],
      },
    );
    open();
    await ready();
    within(listing()).getByText(noted(rescan));
    expect(
      within(listing()).queryByRole("button", { name: say(addToCartMessage) }),
    ).toBeNull();
    const [line, entry] = within(listing()).getAllByRole("button", {
      name: say(discardMessage),
    });
    expect(line?.getAttribute("aria-describedby")).toBe("older-0-0");
    expect(screen.getByText("Cat6 cable: 3 m from an open package").id).toBe(
      "older-0-0",
    );
    expect(entry?.getAttribute("aria-describedby")).toBe("older-0");
    // Without asking: one line goes.
    tap(line as HTMLElement);
    expect(screen.queryByText(heading)).toBeNull();
    expect(localStorage.getItem("inventory.outbox.v3")).toBeNull();
    expect(record).toHaveBeenLastCalledWith({
      kind: "older_storage",
      held: "saves",
      action: "line_discarded",
    });
    record.mockRestore();
  });

  test("a line discarded goes alone, and the rest, whole, goes in the empty cart, under its key", async () => {
    const record = vi.spyOn(telemetry, "record");
    leaveSave();
    const { api, sent } = server();
    const outbox = open(api);
    await ready();
    tap(discardOf("Cat6 cable: 3 m from an open package"));
    // What is left goes back whole, so in the empty cart without a tap,
    // saying "Added back to cart. Review before Record." and nothing
    // left out to say (Ali, 2026-11-13, inventory-tng-0su).
    await screen.findByText(addedBack);
    expect(status().textContent).toBe(addedBack);
    expect(record).toHaveBeenCalledWith({
      kind: "older_storage",
      held: "saves",
      action: "put_in_cart_automatically",
    });
    record.mockRestore();
    expect(screen.queryByText(heading)).toBeNull();
    expect(boxes()).toBe("2");
    save();
    await vi.waitFor(() => expect(saves(sent)).toHaveLength(1));
    expect(outbox.entries.value[0]?.body.key).toBe(KEY);
  });

  test("a line's Discard, once it has gone, does not become the next line's", async () => {
    leaveSave(
      {},
      {
        lines: [
          { itemId: 101, quantity: "3", openPackageKey: KEY },
          { itemId: 101, quantity: "5", openPackageKey: KEY },
        ],
      },
    );
    open();
    await ready();
    const first = discardOf("Cat6 cable: 3 m from an open package");
    first.focus();
    tap(first);
    // Focus left on it, a second press would discard the next, unasked:
    // it goes to the entry's heading.
    await vi.waitFor(() => expect(document.activeElement?.id).toBe("older-0"));
    expect(document.activeElement).not.toBe(
      discardOf("Cat6 cable: 5 m from an open package"),
    );
  });

  test("just after a line's Discard, the page's taps are ignored, so a double tap discards one line", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    leaveSave(
      {},
      {
        lines: [
          { itemId: 101, quantity: "3", openPackageKey: KEY },
          { itemId: 101, quantity: "5", openPackageKey: KEY },
          { itemId: 101, quantity: "7", openPackageKey: KEY },
          { itemId: 100, quantity: "8", packageId: 1000 },
        ],
      },
    );
    open();
    await ready();
    tap(discardOf("Cat6 cable: 3 m from an open package"));
    await vi.waitFor(() => expect(document.activeElement?.id).toBe("older-0"));
    // The second tap of a double tap, on what moved up in its place and
    // focusing it, as a browser does: ignored, with focus back on the
    // heading so Enter cannot discard it later (inventory-tng-bz73).
    const movedUp = discardOf("Cat6 cable: 5 m from an open package");
    movedUp.focus();
    fireEvent.click(movedUp, { detail: 1 });
    within(listing()).getByText("Cat6 cable: 5 m from an open package");
    expect(document.activeElement?.id).toBe("older-0");
    // Moved to it by key, on purpose, and pressed: ignored, but focus
    // stays where the volunteer put it (a key's click has detail 0).
    movedUp.focus();
    fireEvent.click(movedUp, { detail: 0 });
    within(listing()).getByText("Cat6 cable: 5 m from an open package");
    expect(document.activeElement).toBe(movedUp);
    // What is below the entry moved up too: the cart's taps wait as well
    // (inventory-tng-r3jx).
    const kind = screen.getAllByRole("radio")[1] as HTMLInputElement;
    fireEvent.click(kind, { detail: 1 });
    expect(kind.checked).toBe(false);
    fireEvent.click(lastDiscard(), { detail: 1 });
    fireEvent.click(
      within(listing()).getByRole("button", { name: say(addToCartMessage) }),
      { detail: 1 },
    );
    expect(
      within(listing()).queryByText(say(confirmDiscardMessage)),
    ).toBeNull();
    expect(localStorage.getItem("inventory.outbox.v3")).not.toBeNull();
    await vi.advanceTimersByTimeAsync(SETTLE_MS);
    tap(lastDiscard());
    within(listing()).getByText(say(confirmDiscardMessage));
    // Asked, a line discarded meanwhile holds the answer back too.
    tap(discardOf("Cat6 cable: 5 m from an open package"));
    fireEvent.click(lastDiscard(), { detail: 1 });
    fireEvent.click(
      within(listing()).getByRole("button", { name: say(keepItMessage) }),
      { detail: 1 },
    );
    within(listing()).getByText(say(confirmDiscardMessage));
    await vi.advanceTimersByTimeAsync(SETTLE_MS);
    tap(within(listing()).getByRole("button", { name: say(keepItMessage) }));
    expect(
      within(listing()).queryByText(say(confirmDiscardMessage)),
    ).toBeNull();
  });

  test("a cart's line of an item no longer in the catalogue says so, and can be removed", async () => {
    storeCart({
      ...freshCart(),
      volunteerId: 1,
      lines: [{ itemId: 999, packages: {}, loose: "1", typed: true }],
    });
    open();
    await ready();
    tap(
      within(
        screen
          .getByText(/^No longer in the catalogue\./)
          .closest("li") as HTMLElement,
      ).getByRole("button", { name: say(removeMessage) }),
    );
    expect(screen.queryByText(/^No longer in the catalogue\./)).toBeNull();
  });

  test("one that could not read some lines stays, saying so, once its last line listed is discarded, until it is discarded itself", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    leaveSave(
      {},
      {
        lines: [
          { itemId: 101, quantity: "3", openPackageKey: KEY },
          { itemId: "lots" },
        ],
      },
    );
    open();
    await ready();
    const unread = "Could not read 1 previously added item, scan it again.";
    expectBold(within(listing()).getByText(noted(unread)), unread, ["1"]);
    tap(discardOf("Cat6 cable: 3 m from an open package"));
    expect(
      within(listing()).queryByText("Cat6 cable: 3 m from an open package"),
    ).toBeNull();
    within(listing()).getByText(noted(unread));
    await vi.waitFor(() => expect(document.activeElement?.id).toBe("older-0"));
    // Nothing left to put back: only its own Discard.
    expect(
      within(listing())
        .getAllByRole("button")
        .map((each) => each.textContent),
    ).toEqual([say(discardMessage)]);
    await vi.advanceTimersByTimeAsync(SETTLE_MS);
    tap(lastDiscard());
    tap(lastDiscard());
    expect(screen.queryByText(heading)).toBeNull();
    expect(localStorage.getItem("inventory.outbox.v3")).toBeNull();
  });

  test("a line the browser will not let go of says so, and stays", async () => {
    leaveSave();
    open();
    await ready();
    const setItem = refusingWrites();
    tap(discardOf("Cat6 cable: 3 m from an open package"));
    setItem.mockRestore();
    within(listing()).getByText(notDiscarded);
    within(listing()).getByText(noted(rescan));
  });

  test("a line of one changed meanwhile, by an older tab, is not discarded, says so, and the list shows it as it is", async () => {
    leaveSave();
    open();
    await ready();
    const [first] = JSON.parse(
      localStorage.getItem("inventory.outbox.v3") ?? "",
    );
    keep("inventory.outbox.v3", [{ ...first, state: "refused", note: "No." }]);
    tap(discardOf("Cat6 cable: 3 m from an open package"));
    expect(within(listing()).queryByText(notDiscarded)).toBeNull();
    expect(
      within(listing()).getByText(say(changedNotDiscardedMessage)).tagName,
    ).toBe("STRONG");
    within(listing()).getByText(
      noted("No. Add it to the cart, fix that, then record it."),
    );
    within(listing()).getByText(noted(rescan));
  });

  test("what cannot go back left out, the rest saves as it is", async () => {
    leaveSave();
    const { api, sent } = server();
    const outbox = open(api);
    await ready();
    tap(within(listing()).getByRole("button", { name: say(addToCartMessage) }));
    save();
    await screen.findByText(/^Sending: /);
    await vi.waitFor(() => expect(saves(sent)).toHaveLength(1));
    expect(outbox.entries.value[0]?.body.lines).toEqual([
      {
        itemId: 100,
        packageId: 1000,
        packageSize: "4",
        quantity: "8",
        unit: "each",
      },
    ]);
  });

  test("an older cart put in the cart fills it", async () => {
    leaveCart();
    open();
    await ready();
    tap(within(listing()).getByRole("button", { name: say(addToCartMessage) }));
    expect(localStorage.getItem("inventory.cart.v1")).toBeNull();
    expect(selected(say(yourNameMessage))).toBe("2");
    expect(
      (screen.getByLabelText(say(installNumberMessage)) as HTMLInputElement)
        .value,
    ).toBe("456");
  });

  test("with the cart filled, it asks for it to be saved first, and keeps the older one", async () => {
    leaveSave();
    open();
    await ready();
    fillMove();
    tap(within(listing()).getByRole("button", { name: say(addToCartMessage) }));
    expect(within(listing()).getByText(say(cartNotEmptyMessage)).tagName).toBe(
      "STRONG",
    );
    expect(localStorage.getItem("inventory.outbox.v3")).not.toBeNull();
  });

  /** Saves alike, each of one line from an open package, of each of
   * `quantities` metres in turn (3 m, then 5 m, by default), so each comes
   * up under the buttons of the one before. */
  function leaveSavesAlike(quantities = ["3", "5"]) {
    keep(
      "inventory.outbox.v3",
      quantities.map((quantity, n) => {
        const key = crypto.randomUUID();
        return olderSave(
          moveBody({
            key,
            lines: [{ itemId: 101, quantity, unit: "m", openPackageKey: key }],
          }),
          { queuedAt: AT + n },
        );
      }),
    );
  }
  const three = "Cat6 cable: 3 m from an open package";
  const five = "Cat6 cable: 5 m from an open package";
  const seven = "Cat6 cable: 7 m from an open package";
  /** The listed entry whose line says `words`. */
  const entryOf = (words: string) =>
    within(listing())
      .getByText(words)
      .closest("ul")
      ?.closest("li") as HTMLElement;

  test("a line's Discard that takes its entry away makes every entry's taps wait, and focuses the entry that moved up (inventory-tng-ensw)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    leaveSavesAlike();
    open();
    await ready();
    tap(discardOf(three));
    await vi.waitFor(() => expect(document.activeElement?.id).toBe("older-0"));
    expect(within(listing()).queryByText(three)).toBeNull();
    // The second tap, on the next entry's line, moved up: ignored, focus
    // back on that entry's heading.
    const movedUp = discardOf(five);
    movedUp.focus();
    fireEvent.click(movedUp, { detail: 1 });
    within(listing()).getByText(five);
    expect(document.activeElement?.id).toBe("older-0");
    // Pressed by key: ignored, focus left where the volunteer put it.
    movedUp.focus();
    fireEvent.click(movedUp, { detail: 0 });
    within(listing()).getByText(five);
    expect(document.activeElement).toBe(movedUp);
    fireEvent.click(lastDiscard(), { detail: 1 });
    expect(
      within(listing()).queryByText(say(confirmDiscardMessage)),
    ).toBeNull();
    await vi.advanceTimersByTimeAsync(SETTLE_MS);
    fireEvent.click(movedUp, { detail: 1 });
    expect(screen.queryByText(heading)).toBeNull();
  });

  test("an entry's Discard, confirmed, makes every entry's taps wait, and focuses the next entry's heading (inventory-tng-ensw)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    leaveSavesAlike();
    open();
    await ready();
    tap(lastDiscard(entryOf(three)));
    tap(lastDiscard(entryOf(three)));
    await vi.waitFor(() => expect(document.activeElement?.id).toBe("older-0"));
    expect(within(listing()).queryByText(three)).toBeNull();
    // The next entry's Discard, moved up: ignored.
    fireEvent.click(lastDiscard(), { detail: 1 });
    expect(
      within(listing()).queryByText(say(confirmDiscardMessage)),
    ).toBeNull();
    expect(document.activeElement?.id).toBe("older-0");
    await vi.advanceTimersByTimeAsync(SETTLE_MS);
    tap(lastDiscard());
    within(listing()).getByText(say(confirmDiscardMessage));
  });

  test("Add to cart, taking its entry away, makes every entry's taps wait, and focuses the next entry's heading (inventory-tng-ensw)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    leaveSavesAlike();
    // The first fills a cart too, with radios beside its line.
    const [first, second] = JSON.parse(
      localStorage.getItem("inventory.outbox.v3") ?? "[]",
    );
    first.body.lines.unshift({
      itemId: 100,
      quantity: "8",
      unit: "each",
      packageId: 1000,
    });
    keep("inventory.outbox.v3", [first, second]);
    open();
    await ready();
    tap(within(listing()).getByRole("button", { name: say(addToCartMessage) }));
    await screen.findByText(addedBack);
    await vi.waitFor(() => expect(document.activeElement?.id).toBe("older-0"));
    expect(within(listing()).queryByText(three)).toBeNull();
    fireEvent.click(discardOf(five), { detail: 1 });
    within(listing()).getByText(five);
    expect(document.activeElement?.id).toBe("older-0");
  });

  test("an ignored tap on an entry other than the one moved up puts focus back on the moved-up one's heading (inventory-tng-ensw)", async () => {
    leaveSavesAlike(["3", "5", "7"]);
    open();
    await ready();
    tap(discardOf(three));
    await vi.waitFor(() => expect(document.activeElement?.id).toBe("older-0"));
    // A tall entry gone, the tap lands two below.
    const below = discardOf(seven);
    below.focus();
    fireEvent.click(below, { detail: 1 });
    within(listing()).getByText(seven);
    expect(document.activeElement?.id).toBe("older-0");
  });

  test("an ignored tap after the last entry went puts focus back on the list's heading (inventory-tng-ensw)", async () => {
    leaveSavesAlike();
    open();
    await ready();
    const list = screen.getByRole("heading", { name: heading });
    tap(discardOf(five));
    await vi.waitFor(() => expect(document.activeElement).toBe(list));
    const above = discardOf(three);
    above.focus();
    fireEvent.click(above, { detail: 1 });
    within(listing()).getByText(three);
    expect(document.activeElement).toBe(list);
  });

  test("focus moved by the older list's taps never scrolls the page (Ali, 2026-11-27)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const focus = vi.spyOn(HTMLElement.prototype, "focus");
    leaveSavesAlike();
    open();
    await ready();
    const list = screen.getByRole("heading", { name: heading });
    // To the list's heading, the entry below gone.
    tap(discardOf(five));
    await vi.waitFor(() => expect(document.activeElement).toBe(list));
    // Back there, on an ignored tap.
    fireEvent.click(discardOf(three), { detail: 1 });
    expect(document.activeElement).toBe(list);
    // To the Cart heading, the last entry gone.
    await vi.advanceTimersByTimeAsync(SETTLE_MS);
    tap(discardOf(three));
    await vi.waitFor(() =>
      expect(document.activeElement).toBe(
        screen.getByRole("heading", { name: say(cartMessage) }),
      ),
    );
    // Each heading's focus, the list's twice and the Cart's.
    const onHeadings = focus.mock.calls.filter(
      (_, at) => (focus.mock.contexts[at] as HTMLElement).tagName === "H2",
    );
    expect(onHeadings).toHaveLength(3);
    expect(onHeadings).toEqual(onHeadings.map(() => [{ preventScroll: true }]));
    focus.mockRestore();
  });

  test("the last entry's Discard, confirmed, focuses the list's heading, none being below it (inventory-tng-ensw)", async () => {
    leaveSavesAlike();
    open();
    await ready();
    tap(lastDiscard(entryOf(five)));
    tap(lastDiscard(entryOf(five)));
    await vi.waitFor(() =>
      expect(document.activeElement).toBe(
        screen.getByRole("heading", { name: heading }),
      ),
    );
    expect(within(listing()).queryByText(five)).toBeNull();
    within(listing()).getByText(three);
  });

  /** The list's space, kept blank once its last entry went: the form's
   * first child, or something else once it has gone. */
  const keptSpace = () =>
    document.querySelector("form")?.firstElementChild as HTMLElement;
  const cartHeading = () =>
    screen.getByRole("heading", { name: say(cartMessage) });
  /** One entry, the 3 m from an open package and the `more` lines before
   * it, in a list 240 px high, which `take` then takes away. That the
   * list's space stays blank until taps are taken again, tapped there puts
   * focus back on the Cart heading, and then goes (Ali, 2026-11-27,
   * inventory-tng-lm1b). */
  async function expectSpaceKept(
    take: () => Promise<void> | void,
    more: object[] = [],
  ) {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const tall = vi
      .spyOn(HTMLElement.prototype, "getBoundingClientRect")
      .mockReturnValue({ height: 240 } as DOMRect);
    leaveSavesAlike(["3"]);
    const [only] = JSON.parse(
      localStorage.getItem("inventory.outbox.v3") ?? "[]",
    );
    only.body.lines.unshift(...more);
    keep("inventory.outbox.v3", [only]);
    open();
    await ready();
    await take();
    expect(screen.queryByText(heading)).toBeNull();
    await vi.waitFor(() => expect(document.activeElement).toBe(cartHeading()));
    const space = keptSpace();
    await expectSpaceBlank(space, 240, cartHeading);
    expect(keptSpace()).not.toBe(space);
    tall.mockRestore();
  }

  test("the last line's Discard, taking the last entry away, keeps the list's space blank a moment, and focuses the Cart heading (inventory-tng-lm1b)", async () => {
    await expectSpaceKept(() => {
      tap(discardOf(three));
    });
  });

  test("the last entry's Discard, confirmed, keeps the list's space blank a moment, and focuses the Cart heading (inventory-tng-lm1b)", async () => {
    await expectSpaceKept(() => {
      tap(lastDiscard());
      tap(lastDiscard());
    });
  });

  test("Add to cart on the last entry keeps the list's space blank a moment, and focuses the Cart heading (inventory-tng-lm1b)", async () => {
    await expectSpaceKept(
      async () => {
        tap(
          within(listing()).getByRole("button", {
            name: say(addToCartMessage),
          }),
        );
        await screen.findByText(addedBack);
      },
      // The entry fills a cart too, with radios beside its line.
      [{ itemId: 100, quantity: "8", unit: "each", packageId: 1000 }],
    );
  });

  test("discarding asks first, on the page; kept, nothing goes", async () => {
    // jsdom has none: one stubbed, to prove it is never asked.
    const confirm = vi.fn();
    vi.stubGlobal("confirm", confirm);
    const record = vi.spyOn(telemetry, "record");
    vi.useFakeTimers({ shouldAdvanceTime: true });
    leaveSave();
    open();
    await ready();
    tap(lastDiscard());
    within(listing()).getByText(say(confirmDiscardMessage));
    tap(within(listing()).getByRole("button", { name: say(keepItMessage) }));
    expect(localStorage.getItem("inventory.outbox.v3")).not.toBeNull();
    // Keep it took the question's alert away: its entry's taps wait.
    await vi.advanceTimersByTimeAsync(SETTLE_MS);
    tap(lastDiscard());
    tap(lastDiscard());
    expect(localStorage.getItem("inventory.outbox.v3")).toBeNull();
    expect(screen.queryByText(heading)).toBeNull();
    expect(confirm).not.toHaveBeenCalled();
    expect(record).toHaveBeenCalledWith({
      kind: "older_storage",
      held: "saves",
      action: "discarded",
    });
    record.mockRestore();
    vi.unstubAllGlobals();
  });

  test("discarding's question comes up under the finger: taps wait a moment, an ignored one focusing Keep it (Ali, 2026-11-27, inventory-tng-0c2z)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    leaveSave();
    open();
    await ready();
    tap(lastDiscard());
    const keepIt = within(listing()).getByRole("button", {
      name: say(keepItMessage),
    });
    expect(document.activeElement).toBe(keepIt);
    // The second tap of a double tap, on the question's Discard.
    fireEvent.click(lastDiscard(), { detail: 1 });
    expect(localStorage.getItem("inventory.outbox.v3")).not.toBeNull();
    expect(document.activeElement).toBe(keepIt);
    await vi.advanceTimersByTimeAsync(SETTLE_MS);
    fireEvent.click(lastDiscard(), { detail: 1 });
    expect(localStorage.getItem("inventory.outbox.v3")).toBeNull();
  });

  test("one an older tab sends meanwhile goes from the list, and is not put in the cart", async () => {
    leaveSave();
    open();
    await ready();
    const button = within(listing()).getByRole("button", {
      name: say(addToCartMessage),
    });
    // Sent, but the storage event not yet heard.
    const sent = JSON.parse(localStorage.getItem("inventory.outbox.v3") ?? "");
    sent[0].state = "saved";
    keep("inventory.outbox.v3", sent);
    tap(button);
    expect(screen.queryByText(heading)).toBeNull();
    expect(screen.getByText(say(nothingInCartMessage))).not.toBeNull();
  });

  test("one an older tab refused for its key meanwhile is not put in the cart under that key", async () => {
    leaveSave();
    open();
    await ready();
    const button = within(listing()).getByRole("button", {
      name: say(addToCartMessage),
    });
    // Refused for its key, which the inventory holds for another batch,
    // but the storage event not yet heard: put back under it, it would
    // be refused too, and never recorded.
    const kept = JSON.parse(localStorage.getItem("inventory.outbox.v3") ?? "");
    // In main's words, as its tab keeps them, said as kept.
    const words =
      "Not saved: its key was already used for a different batch. Please report this.";
    kept[0] = { ...kept[0], state: "refused", note: words };
    keep("inventory.outbox.v3", kept);
    tap(button);
    screen.getByText(say(nothingInCartMessage));
    expect(localStorage.getItem(CART_KEY)).toBeNull();
    // Listed as it is now, it goes back without its key.
    within(listing()).getByText(
      noted(`${words} Add it to the cart, fix that, then record it.`),
    );
    tap(within(listing()).getByRole("button", { name: say(addToCartMessage) }));
    expect(boxes()).toBe("2");
    // Under a key of its own, made as it went in.
    expect(storedCart().batchKey).toMatch(UUID);
    expect(storedCart().batchKey).not.toBe(KEY);
  });

  test("one an older tab changed meanwhile is not put in the cart, and says so, bold whole, under it as it is now", async () => {
    leaveSave();
    open();
    await ready();
    const button = within(listing()).getByRole("button", {
      name: say(addToCartMessage),
    });
    // Refused there, but the storage event not yet heard.
    const kept = JSON.parse(localStorage.getItem("inventory.outbox.v3") ?? "");
    kept[0] = { ...kept[0], state: "refused", note: "No." };
    keep("inventory.outbox.v3", kept);
    tap(button);
    screen.getByText(say(nothingInCartMessage));
    expect(
      within(listing()).getByText(say(changedElsewhereMessage)).tagName,
    ).toBe("STRONG");
    expect(within(listing()).queryByText(/has gone/)).toBeNull();
    within(listing()).getByText(
      noted("No. Add it to the cart, fix that, then record it."),
    );
    // Checked, it goes in.
    tap(within(listing()).getByRole("button", { name: say(addToCartMessage) }));
    expect(boxes()).toBe("2");
  });

  test.each([
    [
      "nothing of it goes back",
      [{ itemId: 101, quantity: "3", openPackageKey: KEY }],
      say(addToCartMessage),
    ],
    [
      "it holds an item retired since",
      [
        { itemId: 100, quantity: "8", packageId: 1000 },
        { itemId: 103, quantity: "4", packageId: 1003 },
      ],
      say(cannotAddMessage),
    ],
  ])(
    "one changed meanwhile so that %s says only to check it, bold whole",
    async (_, lines, gone) => {
      leaveSave();
      open();
      await ready();
      const button = within(listing()).getByRole("button", {
        name: say(addToCartMessage),
      });
      // Changed there, the storage event not yet heard.
      const kept = JSON.parse(
        localStorage.getItem("inventory.outbox.v3") ?? "",
      );
      kept[0] = { ...kept[0], body: { ...kept[0].body, lines } };
      keep("inventory.outbox.v3", kept);
      tap(button);
      screen.getByText(say(nothingInCartMessage));
      expect(
        within(listing()).getByText(say(changedCheckAgainMessage)).tagName,
      ).toBe("STRONG");
      expect(
        within(listing()).queryByText(/add it to the cart again/),
      ).toBeNull();
      expect(
        within(listing()).queryByRole("button", {
          name: say(addToCartMessage),
        }),
      ).toBeNull();
      if (gone !== say(addToCartMessage)) {
        within(listing()).getByRole("button", { name: gone });
      }
    },
  );

  test("an entry's Discard on one changed meanwhile discards nothing, and says so, bold whole", async () => {
    leaveSave();
    open();
    await ready();
    tap(lastDiscard());
    // Refused there, the storage event not yet heard.
    const kept = JSON.parse(localStorage.getItem("inventory.outbox.v3") ?? "");
    kept[0] = { ...kept[0], state: "refused", note: "No." };
    keep("inventory.outbox.v3", kept);
    tap(lastDiscard());
    expect(
      within(listing()).getByText(say(changedNotDiscardedMessage)).tagName,
    ).toBe("STRONG");
    expect(
      JSON.parse(localStorage.getItem("inventory.outbox.v3") ?? ""),
    ).toEqual(kept);
    within(listing()).getByText(
      noted("No. Add it to the cart, fix that, then record it."),
    );
    // Checked, it goes.
    tap(lastDiscard());
    tap(lastDiscard());
    expect(screen.queryByText(heading)).toBeNull();
  });

  test("an older cart's Discard, changed meanwhile, discards nothing, and says so", async () => {
    leaveCart();
    open();
    await ready();
    tap(lastDiscard());
    const kept = JSON.parse(localStorage.getItem("inventory.cart.v1") ?? "");
    const changed = { ...kept, installNumber: "789" };
    keep("inventory.cart.v1", changed);
    tap(lastDiscard());
    within(listing()).getByText(say(changedNotDiscardedMessage));
    expect(JSON.parse(localStorage.getItem("inventory.cart.v1") ?? "")).toEqual(
      changed,
    );
  });

  test("a cart another tab filled meanwhile, unheard, is not written over", async () => {
    leaveSave();
    open();
    await ready();
    screen.getByText(say(nothingInCartMessage));
    const theirs = {
      ...freshCart(),
      lines: [{ itemId: 101, packages: {}, loose: "4" }],
      revision: "theirs",
    };
    storeCart(theirs);
    tap(within(listing()).getByRole("button", { name: say(addToCartMessage) }));
    expect(within(listing()).getByText(say(cartNotEmptyMessage)).tagName).toBe(
      "STRONG",
    );
    expect(storedCart().lines).toEqual(theirs.lines);
    screen.getByText("4 m in all");
    expect(localStorage.getItem("inventory.outbox.v3")).not.toBeNull();
  });

  test("nothing is removed without the volunteer acting, but empty keys", async () => {
    leaveSave();
    const left = localStorage.getItem("inventory.outbox.v3");
    keepOlderCart();
    open();
    await ready();
    expect(localStorage.getItem("inventory.cart.v1")).toBeNull();
    fillMove();
    save();
    await screen.findByText(/^Sending: /);
    expect(localStorage.getItem("inventory.outbox.v3")).toBe(left);
  });

  test("put in the cart after a save, the cart no longer says it was saved", async () => {
    leaveSave();
    open();
    await ready();
    fillMove();
    save();
    await screen.findByText(/^Sending: /);
    tap(within(listing()).getByRole("button", { name: say(addToCartMessage) }));
    screen.getByText(addedBack);
    expect(screen.queryByText(/^Sending: /)).toBeNull();
  });
});
