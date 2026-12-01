import { cleanup, fireEvent, screen, within } from "@testing-library/preact";
import { describe, expect, test, vi } from "vitest";
import { SECONDS_MAX } from "../api/limits";
import { SECOND_MS } from "../shared/durations";
import { HTTP_STATUS } from "../shared/http-status";
import { say } from "../shared/i18n";
import { STORAGE_KEY as OUTBOX_KEY } from "../shared/outbox";
import { someNotRecordedMessage } from "../shared/outbox-notes";
import { telemetry } from "../shared/telemetry";
import { testCatalogue, withCafe } from "../testing/catalogue";
import { answering, json } from "../testing/fetch";
import {
  expectBold,
  fillMove,
  find,
  open,
  pick,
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
import { pickFromMessage, pickToMessage, pickYourNameMessage } from "./batch";
import {
  changedBeforeDiscardMessage,
  discardCartMessage,
  fromMessage,
  notAddedMessage,
  nothingInCartMessage,
  notKeepingMessage,
  notSentMessage,
  toMessage,
  yourNameMessage,
} from "./CartForm";
import { removeMessage } from "./CartLine";
import {
  STORAGE_KEY as CART_KEY,
  freshCart,
  kindWords,
  storeCart,
} from "./cart";
import { findMessage } from "./Finder";
import { confirmDiscardMessage, discardMessage, keepItMessage } from "./Notes";

// The camera, faked: it sees whatever a test puts in `inView`.
vi.mock("./camera", () => ({ openCamera: vi.fn() }));

describe("filling and saving a cart", () => {
  test("a cart gets its key with its first line, and Record sends it under that key, then drops it (inventory-tng-e2d)", async () => {
    const { api, sent } = server();
    const outbox = open(api);
    await ready();
    pick(say(yourNameMessage), "1");
    expect(storedCart()).not.toHaveProperty("batchKey");
    fillMove();
    const key = storedCart().batchKey;
    expect(key).toMatch(UUID);
    find("litebeam");
    tap(screen.getByRole("button", { name: "LiteBeam 5AC" }));
    expect(storedCart().batchKey).toBe(key);
    save();
    await vi.waitFor(() => expect(saves(sent)).toHaveLength(1));
    expect(outbox.entries.value[0]?.body.key).toBe(key);
    // Another tab sending it too would send this key: refused changed,
    // it was recorded there first.
    expect(outbox.entries.value[0]?.putBack).toBe(true);
    expect(storedCart()).not.toHaveProperty("batchKey");
  });

  test("a cart recorded again under its key, as it was or changed, is not said to be sending nor counted as a save (inventory-tng-e2d)", async () => {
    open();
    await ready();
    fillMove();
    const left = localStorage.getItem(CART_KEY) ?? "";
    save();
    await screen.findByText("Recorded (transaction 77).");
    const record = vi.spyOn(telemetry, "record");
    // Only what follows: a spy another test left may hold calls already.
    record.mockClear();
    // Its emptying not kept: the same cart again, loaded again.
    const again = async (cart: string) => {
      cleanup();
      localStorage.setItem(CART_KEY, cart);
      // Asked about under the cart's key, a batch listed recorded
      // elsewhere is refused: by a server from before inventory-tng-0gg,
      // without saying what it recorded.
      const { api, sent } = server(() =>
        json({ reason: "key_reused" }, HTTP_STATUS.conflict),
      );
      open(api);
      await ready();
      save();
      await screen.findByText(say(nothingInCartMessage));
      expect(screen.queryByText(/^Sending:/)).toBeNull();
      return sent;
    };
    expect(saves(await again(left))).toHaveLength(0);
    expect(screen.queryByText(say(someNotRecordedMessage))).toBeNull();
    // Changed, by a tab that had not heard: listed as recorded elsewhere,
    // and asked about once, under the cart's key, not recorded.
    const changed = JSON.parse(left);
    changed.lines.push({ itemId: 100, packages: {}, loose: "1" });
    const asked = await again(JSON.stringify(changed));
    await screen.findByText(say(someNotRecordedMessage));
    expect(saves(asked)).toHaveLength(1);
    expect(record).not.toHaveBeenCalledWith(
      expect.objectContaining({ kind: "scan_to_save" }),
    );
  });

  test("a batch the browser would not keep is not saved, and the cart stays", async () => {
    const outbox = open();
    await ready();
    fillMove();
    const setItem = refusingWrites(OUTBOX_KEY);
    save();
    await screen.findByText(say(notSentMessage));
    setItem.mockRestore();
    screen.getByText("Cat6 cable");
    expect(outbox.entries.value).toEqual([]);
  });

  test("a cart the browser would not keep says so, until it keeps it again", async () => {
    open();
    await ready();
    const setItem = refusingWrites(CART_KEY);
    const notKeeping = say(notKeepingMessage);
    fillMove();
    expectBold(screen.getByText(notKeeping).closest("li"), notKeeping);
    setItem.mockRestore();
    pick(say(toMessage), "10");
    expect(screen.queryByText(notKeeping)).toBeNull();
  });

  test("Discard cart asks first, in the page, then empties the cart and counts it, keeping who and where", async () => {
    const record = vi.spyOn(telemetry, "record");
    const { api, sent } = server();
    open(api);
    await ready();
    // Nothing to discard in an empty cart.
    expect(
      screen.queryByRole("button", { name: say(discardCartMessage) }),
    ).toBeNull();
    fillMove();
    tap(screen.getByRole("button", { name: say(discardCartMessage) }));
    // Row 15's pattern (Ali, inventory-tng-wyq).
    expect(screen.getByRole("alert").textContent).toBe(
      say(confirmDiscardMessage),
    );
    expect(
      screen.getByRole("button", { name: say(discardMessage) }).classList,
    ).toContain("danger");
    expect(
      screen.queryByRole("button", { name: say(discardCartMessage) }),
    ).toBeNull();
    tap(screen.getByRole("button", { name: say(keepItMessage) }));
    screen.getByText("Cat6 cable");
    expect(screen.queryByText(say(confirmDiscardMessage))).toBeNull();
    tap(screen.getByRole("button", { name: say(discardCartMessage) }));
    tap(screen.getByRole("button", { name: say(discardMessage) }));
    screen.getByText(say(nothingInCartMessage));
    expect(screen.queryByText(say(confirmDiscardMessage))).toBeNull();
    expect(
      screen.queryByRole("button", { name: say(discardCartMessage) }),
    ).toBeNull();
    expect(storedCart().lines).toEqual([]);
    expect(selected(say(yourNameMessage))).toBe("1");
    expect(selected(say(fromMessage))).toBe("10");
    expect(
      record.mock.calls.filter(([event]) => event.kind === "cart_discarded"),
    ).toEqual([[{ kind: "cart_discarded" }]]);
    expect(saves(sent)).toHaveLength(0);
  });

  test.each([
    ["heard", true],
    ["not yet heard", false],
  ])(
    "Discard cart confirmed after another tab changed the cart, %s, discards nothing",
    async (_, heard) => {
      const record = vi.spyOn(telemetry, "record");
      open();
      await ready();
      fillMove();
      tap(screen.getByRole("button", { name: say(discardCartMessage) }));
      // Another tab counts 4 m, which this tab's volunteer never confirmed.
      const theirs = {
        ...freshCart(),
        volunteerId: 1,
        fromId: 10,
        toId: 12,
        lines: [{ itemId: 101, packages: {}, loose: "4" }],
        revision: "theirs",
      };
      storeCart(theirs);
      if (heard) {
        await vi.waitFor(() => {
          window.dispatchEvent(new StorageEvent("storage", { key: CART_KEY }));
          screen.getByText("4 m in all");
        });
      }
      tap(screen.getByRole("button", { name: say(discardMessage) }));
      expect(screen.getByRole("alert").textContent).toBe(
        say(changedBeforeDiscardMessage),
      );
      screen.getByText("4 m in all");
      expect(screen.queryByText(say(confirmDiscardMessage))).toBeNull();
      expect(storedCart().lines).toEqual(theirs.lines);
      expect(
        record.mock.calls.filter(([event]) => event.kind === "cart_discarded"),
      ).toEqual([]);
    },
  );

  test("Discard cart asked, then the cart emptied and filled again in another tab, asks nothing", async () => {
    open();
    await ready();
    fillMove();
    tap(screen.getByRole("button", { name: say(discardCartMessage) }));
    screen.getByText(say(confirmDiscardMessage));
    const other = (lines: ReturnType<typeof freshCart>["lines"]) => {
      storeCart({ ...freshCart(), volunteerId: 1, lines, revision: "x" });
      window.dispatchEvent(new StorageEvent("storage", { key: CART_KEY }));
    };
    other([]);
    await screen.findByText(say(nothingInCartMessage));
    other([{ itemId: 101, packages: {}, loose: "4" }]);
    await screen.findByText("4 m in all");
    expect(screen.queryByText(say(confirmDiscardMessage))).toBeNull();
    screen.getByRole("button", { name: say(discardCartMessage) });
  });

  test("a move is saved, sent, and a new cart keeps the choices", async () => {
    const record = vi.spyOn(telemetry, "record");
    const { api, sent } = server();
    const outbox = open(api);
    await ready();
    pick(say(yourNameMessage), "1");
    pick(say(fromMessage), "10");
    pick(say(toMessage), "12");
    find("beam");
    tap(screen.getByRole("button", { name: "LiteBeam 5AC" }));
    fireEvent.input(screen.getByLabelText("Box (4 each)"), {
      target: { value: "1" },
    });
    expect(screen.getByText("5 each in all")).toBeDefined();
    save();

    expect((await vi.waitFor(status)).textContent).toBe(
      "Sending: Move: 1 item from Hub to Van. A new cart is ready.",
    );
    await screen.findByText("Recorded (transaction 77).");
    const body = await saves(sent)[0]?.json();
    expect(body).toMatchObject({
      kind: "move",
      volunteerId: 1,
      fromLocationId: 10,
      toLocationId: 12,
      // The package scanned stays sealed; the one added by hand is loose.
      lines: [
        { itemId: 100, quantity: "4", packageId: 1000 },
        { itemId: 100, quantity: "1" },
      ],
    });
    expect(outbox.entries.value[0]?.body.key).toBe(body.key);
    // How long it took from its first line, which the page reports.
    expect(record).toHaveBeenCalledWith({
      kind: "scan_to_save",
      seconds: expect.any(Number),
    });
    // The next cart: empty, with the same name and places.
    expect(screen.getByText(say(nothingInCartMessage))).toBeDefined();
    expect(selected(say(yourNameMessage))).toBe("1");
    expect(selected(say(toMessage))).toBe("12");
  });

  test("a scanned label adds its package; Enter adds the only match", async () => {
    open();
    await ready();
    find("K7QX2M");
    fireEvent.keyDown(screen.getByLabelText(say(findMessage)), {
      key: "Enter",
    });
    expect(screen.getByText("305 m in all")).toBeDefined();
    find("litebeam");
    fireEvent.keyDown(screen.getByLabelText(say(findMessage)), {
      key: "Enter",
    });
    expect(screen.getByText("1 each in all")).toBeDefined();
  });

  // An input method's Enter commits the text being composed. Which
  // browser sends what is in shared/composing.test.ts.
  test("an input method's Enter adds nothing and is left to it", async () => {
    open();
    await ready();
    find("K7QX2M");
    const finder = screen.getByLabelText(say(findMessage));
    const enter = { key: "Enter", isComposing: true, keyCode: 229 };
    expect(fireEvent.keyDown(finder, enter)).toBe(true);
    find("litebeam");
    expect(fireEvent.keyDown(finder, enter)).toBe(true);
    expect(screen.getByText(say(nothingInCartMessage))).toBeDefined();
    expect((finder as HTMLInputElement).value).toBe("litebeam");
  });

  test("an Android keyboard's Enter adds the only match", async () => {
    open();
    await ready();
    find("litebeam");
    const finder = screen.getByLabelText(say(findMessage));
    fireEvent.keyDown(finder, { key: "Enter", isComposing: true, keyCode: 13 });
    expect(screen.getByText("1 each in all")).toBeDefined();
  });

  test("an item is found without its accents, and shown with them", async () => {
    open(answering(() => json(withCafe, HTTP_STATUS.ok)).api);
    await ready();
    find("cafe lodz");
    screen.getByRole("button", { name: "Café Łódź patch" });
    expect(document.body.textContent).not.toContain("Cafe Lodz");
  });

  test("another key, or Enter with more than one match, adds nothing", async () => {
    open();
    await ready();
    find("a");
    expect(screen.getByRole("button", { name: "LiteBeam 5AC" })).toBeDefined();
    expect(screen.getByRole("button", { name: "Cat6 cable" })).toBeDefined();
    const finder = screen.getByLabelText(say(findMessage));
    fireEvent.keyDown(finder, { key: "a" });
    fireEvent.keyDown(finder, { key: "Enter" });
    expect(screen.getByText(say(nothingInCartMessage))).toBeDefined();
  });

  test("an item picked in the search adds nothing to loose that reads as no amount, and says so below the search", async () => {
    open();
    await ready();
    find("litebeam");
    tap(screen.getByRole("button", { name: "LiteBeam 5AC" }));
    // A pick that adds says nothing: its line shows it.
    expect(screen.queryByText("Added one: LiteBeam 5AC.")).toBeNull();
    // Its live region, just after the search's field, is there and empty
    // before it has words, so they are read out.
    const live = screen.getByLabelText(say(findMessage)).closest("div")
      ?.nextElementSibling as HTMLElement;
    expect(live.getAttribute("role")).toBe("status");
    expect(live.textContent).toBe("");
    const loose = screen.getByLabelText<HTMLInputElement>("Loose units");
    fireEvent.input(loose, { target: { value: "2,5" } });
    find("litebeam");
    tap(screen.getByRole("button", { name: "LiteBeam 5AC" }));
    expect(live.textContent).toBe(say(notAddedMessage));
    expect(loose.value).toBe("2,5");
    // The next change to the search clears it.
    find("cable");
    expect(live.textContent).toBe("");
  });

  test("a refusal below the search clears once the line it is about changes, and no other", async () => {
    open();
    await ready();
    for (const name of ["Cat6 cable", "LiteBeam 5AC"]) {
      find(name);
      tap(screen.getByRole("button", { name }));
    }
    const loose = screen.getByLabelText<HTMLInputElement>("Loose units");
    fireEvent.input(loose, { target: { value: "2,5" } });
    find("litebeam");
    tap(screen.getByRole("button", { name: "LiteBeam 5AC" }));
    const live = screen.getByText(say(notAddedMessage));
    // Another line changed: the refusal stays.
    fireEvent.input(screen.getByLabelText("Loose m"), {
      target: { value: "3" },
    });
    expect(live.textContent).toBe(say(notAddedMessage));
    // Its own line fixed: cleared, the live region still there.
    fireEvent.input(loose, { target: { value: "2" } });
    expect(live.textContent).toBe("");
    expect(live.getAttribute("role")).toBe("status");
    expect(live.isConnected).toBe(true);
  });

  test("Save says what is missing, and sends nothing", async () => {
    const { api, sent } = server();
    open(api);
    await ready();
    save();
    const problems = within(await screen.findByRole("alert")).getAllByRole(
      "listitem",
    );
    expect(problems.map((p) => p.textContent)).toEqual([
      say(pickYourNameMessage),
      say(pickFromMessage),
      say(pickToMessage),
    ]);
    expect(saves(sent)).toEqual([]);
  });

  test("a retired item says it can only be taken", async () => {
    const retired = {
      ...testCatalogue,
      items: testCatalogue.items.map((item) =>
        item.id === 101 ? { ...item, retired: true } : item,
      ),
    };
    const { api } = answering(() => json(retired, HTTP_STATUS.ok));
    open(api);
    await ready();
    find("cable");
    expect(screen.getByText(/retired: taking only/)).toBeDefined();
  });

  test("a retired package says it can only be taken", async () => {
    const retired = {
      ...testCatalogue,
      items: testCatalogue.items.map((item) =>
        item.id === 101
          ? {
              ...item,
              packages: item.packages.map((pack) => ({
                ...pack,
                retired: true,
              })),
            }
          : item,
      ),
    };
    const { api } = answering(() => json(retired, HTTP_STATUS.ok));
    open(api);
    await ready();
    find("cat6");
    tap(screen.getByRole("button", { name: "Cat6 cable" }));
    expect(
      screen.getByLabelText("Spool (305 m), retired: taking only"),
    ).toBeDefined();
  });

  test("an install asks for its number and has no To", async () => {
    open();
    await ready();
    tap(screen.getByLabelText(say(kindWords.install)));
    expect(screen.getByLabelText(/install number/)).toBeDefined();
    expect(screen.queryByLabelText(say(toMessage))).toBeNull();
    expect(screen.getByLabelText(say(fromMessage))).toBeDefined();
  });

  test("a line is changed or removed on its own, and an install number typed", async () => {
    open();
    await ready();
    find("cable");
    tap(screen.getByRole("button", { name: "Cat6 cable" }));
    find("litebeam");
    tap(screen.getByRole("button", { name: "LiteBeam 5AC" }));
    fireEvent.input(screen.getByLabelText("Loose m"), {
      target: { value: "2" },
    });
    expect(screen.getByText("2 m in all")).toBeDefined();
    expect(screen.getByText("1 each in all")).toBeDefined();
    // The LiteBeam, picked last, is the first line.
    tap(
      screen.getAllByRole("button", { name: say(removeMessage) })[0] as Element,
    );
    expect(screen.queryByText("1 each in all")).toBeNull();
    expect(screen.getByText("2 m in all")).toBeDefined();
    tap(screen.getByLabelText(say(kindWords.install)));
    const number = screen.getByLabelText(/install number/) as HTMLInputElement;
    fireEvent.input(number, { target: { value: "1234" } });
    expect(number.value).toBe("1234");
  });

  test("the cart survives a reload", async () => {
    open();
    await ready();
    find("cable");
    tap(screen.getByRole("button", { name: "Cat6 cable" }));
    document.body.innerHTML = "";
    open();
    await ready();
    expect(screen.getByText("Cat6 cable")).toBeDefined();
  });
});

test("a cart kept by an older page, which did not note its start, reports no time", async () => {
  const record = vi.spyOn(telemetry, "record");
  storeCart({
    ...freshCart(),
    volunteerId: 1,
    fromId: 10,
    toId: 12,
    lines: [{ itemId: 101, packages: {}, loose: "4" }],
  });
  const { api, sent } = server();
  open(api);
  await ready();
  save();
  await vi.waitFor(() => expect(saves(sent)).toHaveLength(1));
  expect(record).not.toHaveBeenCalledWith(
    expect.objectContaining({ kind: "scan_to_save" }),
  );
});

test("a cart kept for days reports a day, the most the backend takes", async () => {
  const record = vi.spyOn(telemetry, "record");
  storeCart({
    ...freshCart(),
    volunteerId: 1,
    fromId: 10,
    toId: 12,
    lines: [{ itemId: 101, packages: {}, loose: "4" }],
    startedAt: Date.now() - 3 * SECONDS_MAX * SECOND_MS,
  });
  const { api, sent } = server();
  open(api);
  await ready();
  save();
  await vi.waitFor(() => expect(saves(sent)).toHaveLength(1));
  expect(record).toHaveBeenCalledWith({
    kind: "scan_to_save",
    seconds: SECONDS_MAX,
  });
});
