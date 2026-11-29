import { act, fireEvent, screen, within } from "@testing-library/preact";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { upgradeMessage } from "../shared/build";
import { HTTP_STATUS } from "../shared/http-status";
import { say } from "../shared/i18n";
import { STORAGE_KEY as OUTBOX_KEY, Outbox } from "../shared/outbox";
import { SETTLE_MS } from "../shared/settling";
import { pass } from "../testing/camera";
import { testCatalogue } from "../testing/catalogue";
import { answering, deferred, json, saved } from "../testing/fetch";
import { stubInView } from "../testing/in-view";
import { UPGRADE_WORDS } from "../testing/said";
import {
  camera,
  expectSpaceBlank,
  fillMove,
  find,
  isCatalogue,
  open,
  pick,
  ready,
  save,
  selected,
  server,
  tap,
} from "../testing/scan-page";
import { refusingRemovals, refusingWrites } from "../testing/storage";
import { backToCameraMessage } from "./BackToCamera";
import {
  cartMessage,
  fromMessage,
  notAddedMessage,
  nothingInCartMessage,
  notKeepingMessage,
  scanWithCameraMessage,
  toMessage,
  whereMessage,
  yourNameMessage,
} from "./CartForm";
import { removeMessage } from "./CartLine";
import { openCamera } from "./camera";
import {
  STORAGE_KEY as CART_KEY,
  freshCart,
  kindWords,
  storeCart,
} from "./cart";
import { findMessage } from "./Finder";
import { dismissMessage } from "./OutboxList";
import {
  cameraMessage,
  doneMessage,
  notAllowed,
  pointMessage,
  reloadPageMessage,
  typingMessage,
} from "./Scanner";
import { couldNotLoadMessage } from "./ScanPage";

// The camera, faked: it sees whatever a test puts in `inView`.
vi.mock(import("./camera"), async (actual) => ({
  ...(await actual()),
  openCamera: vi.fn(),
}));

/** The cart's lines' item names, top to bottom. */
const lineNames = () =>
  [...document.querySelectorAll("li > div > strong")].map(
    (each) => each.textContent,
  );

/** Whether `later` comes after `earlier` on the page. */
const follows = (earlier: Node, later: Node) =>
  (earlier.compareDocumentPosition(later) &
    Node.DOCUMENT_POSITION_FOLLOWING) !==
  0;

describe("scanning labels with the camera", () => {
  // The camera's clock, faked: scan lets a read's time pass (testing/setup.ts
  // makes it real again).
  beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }));
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  /** Shows the camera these labels, and lets the next read take them. */
  async function scan(...codes: string[]) {
    camera.state.inView = codes;
    await pass();
  }

  /** The volunteer opens the camera. */
  function startCamera() {
    tap(screen.getByRole("button", { name: say(scanWithCameraMessage) }));
  }

  async function opened(api = server().api) {
    const outbox = open(api);
    await ready();
    camera.state.inView = [];
    startCamera();
    await screen.findByText(say(pointMessage));
    return outbox;
  }

  /** Ada opens the van's sealed spool, by its label. */
  async function openSpoolInVan() {
    pick(say(yourNameMessage), "1");
    tap(screen.getByLabelText(say(kindWords.open)));
    pick(say(whereMessage), "12");
    await scan("K7QX2M");
    await screen.findByText("Added a Spool: Cat6 cable.");
  }

  test("an item's label adds one, and a package's label a package", async () => {
    const vibrate = vi.fn();
    Object.assign(navigator, { vibrate });
    await opened();
    await scan("B3ZT9W");
    await screen.findByText("Added one: LiteBeam 5AC.");
    expect(vibrate).toHaveBeenCalled();
    await scan("K7QX2M");
    await screen.findByText("Added a Spool: Cat6 cable.");
    expect(screen.queryByText(say(nothingInCartMessage))).toBeNull();
  });

  test("an item's label adds nothing to loose that reads as no amount, and says so", async () => {
    await opened();
    await scan("B3ZT9W");
    await screen.findByText("Added one: LiteBeam 5AC.");
    const loose = screen.getByLabelText<HTMLInputElement>("Loose units");
    fireEvent.input(loose, { target: { value: "2,5" } });
    // Out of view a while, then shown again: a new scan.
    await scan();
    await vi.advanceTimersByTimeAsync(2000);
    await scan("B3ZT9W");
    await screen.findByText(say(notAddedMessage));
    expect(loose.value).toBe("2,5");
  });

  test("a refusal under the camera clears once the line it is about changes, and no other", async () => {
    await opened();
    await scan("K7QX2M");
    await screen.findByText("Added a Spool: Cat6 cable.");
    await scan("B3ZT9W");
    await screen.findByText("Added one: LiteBeam 5AC.");
    const loose = screen.getByLabelText<HTMLInputElement>("Loose units");
    fireEvent.input(loose, { target: { value: "2,5" } });
    await scan();
    await vi.advanceTimersByTimeAsync(2000);
    await scan("B3ZT9W");
    const status = (await screen.findByText(
      say(notAddedMessage),
    )) as HTMLElement;
    // Another line changed: the refusal stays.
    fireEvent.input(screen.getByLabelText("Loose m"), {
      target: { value: "3" },
    });
    expect(status.textContent).toBe(say(notAddedMessage));
    // Its own line fixed: cleared, the live region still there.
    fireEvent.input(loose, { target: { value: "2" } });
    expect(status.textContent).toBe("");
    expect(status.getAttribute("role")).toBe("status");
    expect(status.isConnected).toBe(true);
  });

  test("a new line goes first, under the camera and the search; a repeat adds to its line where it is", async () => {
    await opened();
    await scan("B3ZT9W");
    await screen.findByText("Added one: LiteBeam 5AC.");
    await scan("K7QX2M");
    await screen.findByText("Added a Spool: Cat6 cable.");
    expect(lineNames()).toEqual(["Cat6 cable", "LiteBeam 5AC"]);
    // Out of view a while, then shown again: a new scan.
    await scan();
    await vi.advanceTimersByTimeAsync(2000);
    await scan("B3ZT9W");
    await vi.waitFor(() =>
      expect(screen.getByLabelText<HTMLInputElement>("Loose units").value).toBe(
        "2",
      ),
    );
    expect(lineNames()).toEqual(["Cat6 cable", "LiteBeam 5AC"]);
    // The camera, then the search, then the cart.
    const [camera, search, cart] = [
      screen.getByRole("region", { name: say(cameraMessage) }),
      screen.getByLabelText(say(findMessage)),
      screen.getByRole("heading", { name: say(cartMessage) }),
    ];
    expect(follows(camera, search)).toBe(true);
    expect(follows(search, cart)).toBe(true);
  });

  test("a label the camera reads leaves the item search's words and matches; a pick or a typed code empties it", async () => {
    await opened();
    const search = screen.getByLabelText<HTMLInputElement>(say(findMessage));
    find("cable");
    screen.getByRole("button", { name: "Cat6 cable" });
    await scan("B3ZT9W");
    await screen.findByText("Added one: LiteBeam 5AC.");
    expect(search.value).toBe("cable");
    screen.getByRole("button", { name: "Cat6 cable" });
    // A pick from its list.
    tap(screen.getByRole("button", { name: "Cat6 cable" }));
    expect(search.value).toBe("");
    // A code typed, as a scanner gun types one.
    find("b3zt9w");
    fireEvent.keyDown(search, { key: "Enter" });
    expect(search.value).toBe("");
  });

  test("Back to camera is offered only while the camera is open and off the screen", async () => {
    const view = stubInView();
    await opened();
    const picture = document.querySelector("video") as HTMLVideoElement;
    await vi.waitFor(() => expect(view.watched()).toBe(1));
    view.inView(picture, 0.5);
    const back = () =>
      screen.queryByRole("button", { name: say(backToCameraMessage) });
    expect(back()).not.toBeNull();
    tap(screen.getByRole("button", { name: say(doneMessage) }));
    expect(back()).toBeNull();
    expect(view.watched()).toBe(0);
  });

  test("opening, the camera is scrolled into view once, and off the screen it adds nothing until it is back", async () => {
    const view = stubInView();
    const scroll = vi.spyOn(HTMLElement.prototype, "scrollIntoView");
    await opened();
    const picture = document.querySelector("video") as HTMLVideoElement;
    expect(scroll.mock.contexts).toEqual([picture]);
    await vi.waitFor(() => expect(view.watched()).toBe(1));
    view.inView(picture, 0.5);
    await scan("B3ZT9W");
    await pass(2);
    expect(lineNames()).toEqual([]);
    view.inView(picture, 1);
    await screen.findByText("Added one: LiteBeam 5AC.");
    expect(lineNames()).toEqual(["LiteBeam 5AC"]);
    // Not scrolled again after a scan.
    expect(scroll).toHaveBeenCalledTimes(1);
  });

  test("while a text box has focus, the camera adds nothing; once focus leaves it, it reads again", async () => {
    await opened();
    const search = screen.getByLabelText<HTMLInputElement>(say(findMessage));
    search.focus();
    await scan("B3ZT9W");
    await pass(2);
    expect(lineNames()).toEqual([]);
    search.blur();
    await screen.findByText("Added one: LiteBeam 5AC.");
    expect(lineNames()).toEqual(["LiteBeam 5AC"]);
  });

  test("while a text box has focus, the camera's line says reading waits, over a refusal it says again after", async () => {
    await opened();
    await scan("B3ZT9W");
    await screen.findByText("Added one: LiteBeam 5AC.");
    const loose = screen.getByLabelText<HTMLInputElement>("Loose units");
    fireEvent.input(loose, { target: { value: "2,5" } });
    await scan();
    await vi.advanceTimersByTimeAsync(2000);
    await scan("B3ZT9W");
    const status = (await screen.findByText(
      say(notAddedMessage),
    )) as HTMLElement;
    const search = screen.getByLabelText<HTMLInputElement>(say(findMessage));
    act(() => search.focus());
    expect(status.textContent).toBe(say(typingMessage));
    act(() => search.blur());
    expect(status.textContent).toBe(say(notAddedMessage));
    // Fixed while typing in its box: cleared, so not said again.
    act(() => loose.focus());
    fireEvent.input(loose, { target: { value: "2" } });
    expect(status.textContent).toBe(say(typingMessage));
    act(() => loose.blur());
    expect(status.textContent).toBe(say(pointMessage));
  });

  test.each([
    [
      "a stray code",
      "NOT-OURS",
      "That label isn't in the inventory (NOT-OURS).",
    ],
    ["a place's question", "S4HELF", "Hub › Shelf A: from here, or to here?"],
  ])(
    "the camera's line says %s again once typing ends",
    async (_what, code, words) => {
      await opened();
      await scan(code);
      const status = (await screen.findByText(words)) as HTMLElement;
      const search = screen.getByLabelText<HTMLInputElement>(say(findMessage));
      act(() => search.focus());
      expect(status.textContent).toBe(say(typingMessage));
      act(() => search.blur());
      expect(status.textContent).toBe(words);
    },
  );

  test.each([
    ["From", fromMessage, "Hub › Shelf A: from here."],
    ["To", toMessage, "Hub › Shelf A: to here."],
  ])(
    "a place's question answered with %s says what it did, not the question",
    async (_side, side, words) => {
      await opened();
      await scan("S4HELF");
      const status = (await screen.findByText(
        "Hub › Shelf A: from here, or to here?",
      )) as HTMLElement;
      tap(screen.getByRole("button", { name: say(side) }));
      expect(status.textContent).toBe(words);
      expect(status.getAttribute("role")).toBe("status");
    },
  );

  test("a place's question put away by an item code typed in the item search says Point", async () => {
    await opened();
    await scan("S4HELF");
    const status = (await screen.findByText(
      "Hub › Shelf A: from here, or to here?",
    )) as HTMLElement;
    const search = screen.getByLabelText<HTMLInputElement>(say(findMessage));
    find("b3zt9w");
    fireEvent.keyDown(search, { key: "Enter" });
    expect(screen.queryByRole("button", { name: say(fromMessage) })).toBeNull();
    expect(status.textContent).toBe(say(pointMessage));
  });

  test("a place's question asked again by its label typed in the item search stands", async () => {
    await opened();
    await scan("S4HELF");
    const status = (await screen.findByText(
      "Hub › Shelf A: from here, or to here?",
    )) as HTMLElement;
    const search = screen.getByLabelText<HTMLInputElement>(say(findMessage));
    find("s4helf");
    fireEvent.keyDown(search, { key: "Enter" });
    tap(screen.getByRole("button", { name: say(toMessage) }));
    expect(status.textContent).toBe("Hub › Shelf A: to here.");
  });

  test("a place's question answered says Point, not the question, once typing ends", async () => {
    await opened();
    await scan("S4HELF");
    const status = (await screen.findByText(
      "Hub › Shelf A: from here, or to here?",
    )) as HTMLElement;
    tap(screen.getByRole("button", { name: say(toMessage) }));
    const search = screen.getByLabelText<HTMLInputElement>(say(findMessage));
    act(() => search.focus());
    act(() => search.blur());
    expect(status.textContent).toBe(say(pointMessage));
  });

  test("a place's question put away by a code typed while typing says Point once typing ends", async () => {
    await opened();
    await scan("S4HELF");
    const status = (await screen.findByText(
      "Hub › Shelf A: from here, or to here?",
    )) as HTMLElement;
    const search = screen.getByLabelText<HTMLInputElement>(say(findMessage));
    act(() => search.focus());
    find("b3zt9w");
    fireEvent.keyDown(search, { key: "Enter" });
    expect(screen.queryByRole("button", { name: say(fromMessage) })).toBeNull();
    act(() => search.blur());
    expect(status.textContent).toBe(say(pointMessage));
  });

  test("a tap on the camera's picture takes focus from a text box, so it reads again", async () => {
    await opened();
    const search = screen.getByLabelText<HTMLInputElement>(say(findMessage));
    act(() => search.focus());
    await screen.findByText(say(typingMessage));
    await scan("B3ZT9W");
    await pass(2);
    expect(lineNames()).toEqual([]);
    tap(document.querySelector("video") as HTMLVideoElement);
    expect(document.activeElement).not.toBe(search);
    await screen.findByText("Added one: LiteBeam 5AC.");
  });

  test("too old, the camera's line says to upgrade, over typing and what a label did", async () => {
    const outbox = await opened();
    await scan("B3ZT9W");
    const status = (await screen.findByText(
      "Added one: LiteBeam 5AC.",
    )) as HTMLElement;
    act(() => outbox.builds.learn("too_old"));
    expect(status.textContent).toBe(UPGRADE_WORDS);
    const search = screen.getByLabelText<HTMLInputElement>(say(findMessage));
    act(() => search.focus());
    expect(status.textContent).toBe(UPGRADE_WORDS);
    act(() => search.blur());
    expect(status.textContent).toBe(UPGRADE_WORDS);
    expect(status.getAttribute("role")).toBe("status");
  });

  test("too old, the camera reads no label, till an upgrade", async () => {
    const outbox = await opened();
    act(() => outbox.builds.learn("too_old"));
    await scan("B3ZT9W");
    await pass(2);
    expect(lineNames()).toEqual([]);
    const camera = screen.getByRole("region", { name: say(cameraMessage) });
    expect(within(camera).getByRole("status").textContent).toBe(UPGRADE_WORDS);
  });

  test("too old, Upgrade on the camera's line brings the alert's Upgrade button into view and focus", async () => {
    const outbox = await opened();
    act(() => outbox.builds.learn("too_old"));
    const scroll = vi.spyOn(HTMLElement.prototype, "scrollIntoView");
    const camera = screen.getByRole("region", { name: say(cameraMessage) });
    const link = within(camera).getByRole("link", {
      name: say(upgradeMessage),
    });
    const button = within(screen.getByRole("alert")).getByRole("button", {
      name: say(upgradeMessage),
    });
    expect(link.getAttribute("href")).toBe(`#${button.id}`);
    tap(link);
    expect(scroll.mock.contexts).toEqual([button]);
    expect(document.activeElement).toBe(button);
    // Everything moved under the finger: the second tap of a double tap
    // is ignored, and focus goes back to Upgrade (inventory-tng-r3jx).
    const done = screen.getByRole("button", { name: say(doneMessage) });
    done.focus();
    expect(fireEvent.click(done, { detail: 1 })).toBe(false);
    expect(document.activeElement).toBe(button);
  });

  test("Enter in the item search leaves focus there, for the next code", async () => {
    await opened();
    const search = screen.getByLabelText<HTMLInputElement>(say(findMessage));
    search.focus();
    find("b3zt9w");
    fireEvent.keyDown(search, { key: "Enter" });
    expect(lineNames()).toEqual(["LiteBeam 5AC"]);
    expect(document.activeElement).toBe(search);
    expect(screen.getByText(say(typingMessage))).toBeTruthy();
  });

  test("what a label added stays said as its line changes", async () => {
    await opened();
    await scan("B3ZT9W");
    const status = await screen.findByText("Added one: LiteBeam 5AC.");
    fireEvent.input(screen.getByLabelText("Loose units"), {
      target: { value: "3" },
    });
    expect(status.textContent).toBe("Added one: LiteBeam 5AC.");
  });

  test("opening, an item's label asks which package if none is sealed there", async () => {
    await opened();
    tap(screen.getByLabelText(say(kindWords.open)));
    // The radio's box is sealed at the hub, not the van.
    pick(say(whereMessage), "12");
    await scan("B3ZT9W");
    await screen.findByText(
      "LiteBeam 5AC: type how many of which package to open.",
    );
  });

  test("opening, the last one sealed there opened, the next fills nothing", async () => {
    // One spool sealed in the van (testing/catalogue.ts); opened, it waits in
    // the outbox, and the catalogue still says one is sealed there.
    const { api } = server(() =>
      Promise.reject(new TypeError("Failed to fetch")),
    );
    await opened(api);
    await openSpoolInVan();
    save();
    await screen.findByText(/^Sending: Opening/);
    find("cable");
    tap(screen.getByRole("button", { name: "Cat6 cable" }));
    expect(
      (screen.getByLabelText("Spool (305 m)") as HTMLInputElement).value,
    ).toBe("");
  });

  test("a batch saved, the catalogue is asked for again", async () => {
    const { api, sent } = server();
    const outbox = await opened(api);
    const asked = () => sent.filter(isCatalogue).length;
    expect(asked()).toBe(1);
    await openSpoolInVan();
    save();
    await screen.findByText("Recorded (transaction 77).");
    // Once by Record, to check the cart against (inventory-tng-h7ua), and
    // once after it is saved.
    await vi.waitFor(() => expect(asked()).toBe(3));
    // Asked whether it shows the batch saved.
    const [, , again] = sent.filter(isCatalogue);
    const [entry] = outbox.entries.value;
    expect(new URL(again?.url ?? "").searchParams.getAll("key")).toEqual([
      entry?.body.key,
    ]);
  });

  test("a save while the catalogue is asked for asks once more after", async () => {
    const later = deferred();
    const catalogues: Request[] = [];
    const { api } = answering((request) => {
      if (!isCatalogue(request)) {
        return saved();
      }
      catalogues.push(request);
      // The first after a save: Record's own check is answered at once.
      return catalogues.length === 3
        ? later.promise
        : json(testCatalogue, HTTP_STATUS.ok);
    });
    await opened(api);
    await openSpoolInVan();
    save();
    // Asked for again once saved, after Record's own check.
    await vi.waitFor(() => expect(catalogues).toHaveLength(3));
    // The radio's box, sealed at the hub.
    pick(say(whereMessage), "10");
    find("beam");
    tap(screen.getByRole("button", { name: "LiteBeam 5AC" }));
    save();
    await vi.waitFor(() =>
      expect(screen.getAllByText(/^Recorded \(/)).toHaveLength(2),
    );
    // One at a time: the second save's refresh waits for the first's
    // answer; Record's check does not.
    expect(catalogues).toHaveLength(4);
    later.resolve(json(testCatalogue, HTTP_STATUS.ok));
    await vi.waitFor(() => expect(catalogues).toHaveLength(5));
  });

  test("asked for again and not answered, the catalogue it has is kept", async () => {
    let asked = 0;
    const { api } = answering((request) => {
      if (!isCatalogue(request)) {
        return saved();
      }
      asked += 1;
      return asked === 1
        ? json(testCatalogue, HTTP_STATUS.ok)
        : json(
            { reason: "database_unavailable" },
            HTTP_STATUS.serviceUnavailable,
          );
    });
    await opened(api);
    await openSpoolInVan();
    save();
    await screen.findByText("Recorded (transaction 77).");
    // Record's check, unanswered, queued it as before (inventory-tng-h7ua).
    await vi.waitFor(() => expect(asked).toBe(3));
    await vi.advanceTimersByTimeAsync(0);
    expect(screen.queryByText(say(couldNotLoadMessage))).toBeNull();
    expect(screen.getByLabelText(say(yourNameMessage))).toBeDefined();
  });

  /** Ada's opening of the van's spool, saved and dismissed while the
   * catalogue cannot be read again; later catalogues give `answer`. */
  async function savedThenDismissed() {
    const later = {
      answer: (): Response =>
        json(
          { reason: "database_unavailable" },
          HTTP_STATUS.serviceUnavailable,
        ),
    };
    let asked = 0;
    const { api } = answering((request) => {
      if (!isCatalogue(request)) {
        return saved();
      }
      asked += 1;
      return asked === 1 ? json(testCatalogue, HTTP_STATUS.ok) : later.answer();
    });
    const outbox = await opened(api);
    await openSpoolInVan();
    save();
    await screen.findByText("Recorded (transaction 77).");
    await vi.waitFor(() => expect(asked).toBe(3));
    tap(screen.getByRole("button", { name: say(dismissMessage) }));
    expect(screen.queryByText(/^Recorded \(/)).toBeNull();
    const [batch] = outbox.entries.value;
    return { api, outbox, later, key: batch?.body.key ?? "" };
  }

  /** The van's one sealed spool is taken off: opening fills none. */
  function spoolTakenOff() {
    find("cable");
    tap(screen.getByRole("button", { name: "Cat6 cable" }));
    expect(
      (screen.getByLabelText("Spool (305 m)") as HTMLInputElement).value,
    ).toBe("");
  }

  test("a saved batch dismissed while the catalogue cannot be read still counts, until one shows it", async () => {
    const { outbox, later, key } = await savedThenDismissed();
    spoolTakenOff();
    // The next catalogue, asked for after the next save, shows it: the
    // outbox forgets it.
    later.answer = () =>
      json({ ...testCatalogue, saved: [key] }, HTTP_STATUS.ok);
    tap(screen.getByRole("button", { name: say(removeMessage) }));
    // The radio's box, sealed at the hub.
    pick(say(whereMessage), "10");
    find("beam");
    tap(screen.getByRole("button", { name: "LiteBeam 5AC" }));
    save();
    await vi.waitFor(() =>
      expect(outbox.entries.value.map((each) => each.summary)).toEqual([
        { from: "Hub", to: null },
      ]),
    );
  });

  test("a saved batch another tab's catalogue let storage forget still counts here", async () => {
    const { api, outbox, key } = await savedThenDismissed();
    new Outbox(api).forgetShown([key]);
    window.dispatchEvent(new StorageEvent("storage", { key: OUTBOX_KEY }));
    expect(JSON.parse(localStorage.getItem(OUTBOX_KEY) ?? "")).toMatchObject({
      entries: [],
    });
    expect(outbox.shown()).toEqual([]);
    spoolTakenOff();
    // This tab's own catalogue shows it: forgotten here too.
    outbox.forgetShown([key]);
    expect(outbox.entries.value).toEqual([]);
  });

  test("opening, an item of no package is not added", async () => {
    const loose = {
      ...testCatalogue,
      items: testCatalogue.items.map((item) =>
        item.id === 100 ? { ...item, packages: [] } : item,
      ),
    };
    await opened(answering(() => json(loose, HTTP_STATUS.ok)).api);
    tap(screen.getByLabelText(say(kindWords.open)));
    pick(say(whereMessage), "10");
    await scan("B3ZT9W");
    await screen.findByText("LiteBeam 5AC comes in no package to open.");
    expect(screen.getByText(say(nothingInCartMessage))).toBeDefined();
  });

  test("a place's label asks from or to, the empty side first", async () => {
    await opened();
    await scan("S4HELF");
    await screen.findByText("Hub › Shelf A: from here, or to here?");
    screen.getByRole("group", { name: "Hub › Shelf A" });
    const sides = screen
      .getAllByRole("button", { name: /^(From|To)$/ })
      .map((button) => button.textContent);
    expect(sides).toEqual([say(fromMessage), say(toMessage)]);
    tap(screen.getByRole("button", { name: say(toMessage) }));
    expect(selected(say(toMessage))).toBe("11");
    expect(screen.queryByRole("button", { name: say(fromMessage) })).toBeNull();
  });

  test("a place's question, answered, keeps its space blank a moment, and focuses the side it filled (inventory-tng-m6dc)", async () => {
    await opened();
    await scan("S4HELF");
    const question = await screen.findByRole("group", {
      name: "Hub › Shelf A",
    });
    const tall = vi
      .spyOn(HTMLElement.prototype, "getBoundingClientRect")
      .mockReturnValue({ height: 90 } as DOMRect);
    const focus = vi.spyOn(HTMLElement.prototype, "focus");
    const toList = screen.getByLabelText(say(toMessage), {
      selector: "select",
    });
    fireEvent.click(screen.getByRole("button", { name: say(toMessage) }), {
      detail: 1,
    });
    expect(selected(say(toMessage))).toBe("11");
    expect(document.contains(question)).toBe(false);
    expect(document.activeElement).toBe(toList);
    // Once, without scrolling.
    expect(focus.mock.calls).toEqual([[{ preventScroll: true }]]);
    // Where the question was, before the item search.
    const space = screen.getByLabelText(say(findMessage)).closest("form > *")
      ?.previousElementSibling as HTMLElement;
    await expectSpaceBlank(space, 90, () => toList);
    tall.mockRestore();
    focus.mockRestore();
  });

  test("a place's label sets the only side a kind has, at once", async () => {
    storeCart({ ...freshCart(), kind: "receipt" });
    await opened();
    await scan("S4HELF");
    await screen.findByText("Hub › Shelf A: to here.");
    expect(selected(say(toMessage))).toBe("11");
    expect(screen.queryByRole("button", { name: say(fromMessage) })).toBeNull();
  });

  test("for an install, a place's label is where it comes from", async () => {
    storeCart({ ...freshCart(), kind: "install" });
    await opened();
    await scan("S4HELF");
    await screen.findByText("Hub › Shelf A: from here.");
    expect(selected(say(fromMessage))).toBe("11");
  });

  test("opening, a place's label is where", async () => {
    storeCart({ ...freshCart(), kind: "open" });
    await opened();
    await scan("S4HELF");
    await screen.findByText("Hub › Shelf A: here.");
    expect(selected(say(whereMessage))).toBe("11");
  });

  test("an item read next puts a place's question away", async () => {
    await opened();
    await scan("S4HELF");
    await screen.findByRole("button", { name: say(fromMessage) });
    await scan("B3ZT9W");
    await screen.findByText("Added one: LiteBeam 5AC.");
    expect(screen.queryByRole("button", { name: say(fromMessage) })).toBeNull();
  });

  test("a stray code leaves a place's question to answer", async () => {
    await opened();
    await scan("S4HELF");
    await screen.findByRole("button", { name: say(fromMessage) });
    await scan("NOT-OURS");
    await screen.findByText("That label isn't in the inventory (NOT-OURS).");
    screen.getByRole("button", { name: say(fromMessage) });
  });

  test("a scanner gun's place label asks too", async () => {
    open();
    await ready();
    find("s4helf");
    fireEvent.keyDown(screen.getByLabelText(say(findMessage)), {
      key: "Enter",
    });
    tap(await screen.findByRole("button", { name: say(toMessage) }));
    expect(selected(say(toMessage))).toBe("11");
  });

  test("an unknown label says so, and Done closes the camera", async () => {
    await opened();
    await scan("OLD-FORM");
    await screen.findByText("That label isn't in the inventory (OLD-FORM).");
    tap(screen.getByRole("button", { name: say(doneMessage) }));
    screen.getByRole("button", { name: say(scanWithCameraMessage) });
  });

  test("Done: the camera goes, taps wait a moment, and Scan with the camera has focus, without scrolling (Ali, 2026-11-27, inventory-tng-r3jx)", async () => {
    await opened();
    await scan("B3ZT9W");
    await screen.findByText("Added one: LiteBeam 5AC.");
    await vi.advanceTimersByTimeAsync(SETTLE_MS);
    const focus = vi.spyOn(HTMLElement.prototype, "focus");
    tap(screen.getByRole("button", { name: say(doneMessage) }));
    const scanButton = screen.getByRole("button", {
      name: say(scanWithCameraMessage),
    });
    await vi.waitFor(() => expect(document.activeElement).toBe(scanButton));
    expect(focus.mock.calls).toEqual([[{ preventScroll: true }]]);
    // The second tap of a double tap, on the line's Remove moved up under
    // the finger: ignored, focus back on Scan with the camera.
    const remove = () =>
      screen.getByRole("button", { name: say(removeMessage) });
    remove().focus();
    fireEvent.click(remove(), { detail: 1 });
    expect(document.activeElement).toBe(scanButton);
    await vi.advanceTimersByTimeAsync(SETTLE_MS);
    fireEvent.click(remove(), { detail: 1 });
    expect(
      screen.queryByRole("button", { name: say(removeMessage) }),
    ).toBeNull();
  });

  test("a camera not allowed offers to reload the page", async () => {
    vi.mocked(openCamera).mockRejectedValueOnce(
      new DOMException("no", "NotAllowedError"),
    );
    const reload = vi.fn();
    open(server().api, reload);
    await ready();
    startCamera();
    await screen.findByText(say(notAllowed.bold));
    tap(screen.getByRole("button", { name: say(reloadPageMessage) }));
    expect(reload).toHaveBeenCalledOnce();
  });

  test("a camera not allowed, while the cart is not kept, says to record it before a reload", async () => {
    vi.mocked(openCamera).mockRejectedValueOnce(
      new DOMException("no", "NotAllowedError"),
    );
    const reload = vi.fn();
    open(server().api, reload);
    await ready();
    const setItem = refusingWrites(CART_KEY);
    fillMove();
    screen.getByText(say(notKeepingMessage));
    startCamera();
    await screen.findByText(say(notAllowed.notKept));
    // Still offered: the volunteer may record the cart first.
    screen.getByRole("button", { name: say(reloadPageMessage) });
    // Kept again, the usual hint.
    setItem.mockRestore();
    pick(say(yourNameMessage), "2");
    await screen.findByText(say(notAllowed.plain));
    expect(screen.queryByText(say(notKeepingMessage))).toBeNull();
  });

  test("a camera not allowed, with an empty cart the browser would not write but holds none of, gives the usual hint", async () => {
    vi.mocked(openCamera).mockRejectedValueOnce(
      new DOMException("no", "NotAllowedError"),
    );
    open();
    await ready();
    refusingWrites(CART_KEY);
    pick(say(yourNameMessage), "1");
    // None stored, a reload brings an empty cart: nothing to record first.
    expect(screen.queryByText(say(notKeepingMessage))).toBeNull();
    startCamera();
    await screen.findByText(say(notAllowed.plain));
  });

  test("a camera not allowed, with the cart emptied but its lines still stored, says to record it before a reload (inventory-tng-xm07)", async () => {
    vi.mocked(openCamera).mockRejectedValueOnce(
      new DOMException("no", "NotAllowedError"),
    );
    open();
    await ready();
    fillMove();
    refusingWrites(CART_KEY);
    refusingRemovals(CART_KEY);
    tap(screen.getByRole("button", { name: say(removeMessage) }));
    screen.getByText(say(nothingInCartMessage));
    screen.getByText(say(notKeepingMessage));
    startCamera();
    await screen.findByText(say(notAllowed.notKept));
  });
});
