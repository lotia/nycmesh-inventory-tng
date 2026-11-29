import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/preact";
import { describe, expect, test, vi } from "vitest";
import {
  BUILD_KEY,
  Builds,
  mustUpgradeMessage,
  mustUpgradeNotKeptMessage,
  updatedMessage,
  upgradeMessage,
} from "../shared/build";
import { HTTP_STATUS } from "../shared/http-status";
import { say } from "../shared/i18n";
import { Outbox } from "../shared/outbox";
import { answering, deferred, json, saved, tooOld } from "../testing/fetch";
import { UPGRADE_WORDS } from "../testing/said";
import {
  keep,
  moveBody,
  olderSave,
  outboxEntry,
  storeOutbox,
} from "../testing/saves";
import {
  fillMove,
  find,
  open,
  pick,
  ready,
  save,
  saveQueued,
  server,
  status,
  tap,
} from "../testing/scan-page";
import { refusingRemovals, refusingWrites } from "../testing/storage";
import {
  addedBackMessage,
  discardCartMessage,
  nothingInCartMessage,
  notKeepingMessage,
  yourNameMessage,
} from "./CartForm";
import { addOne, STORAGE_KEY as CART_KEY, freshCart, storeCart } from "./cart";
import { findMessage } from "./Finder";
import { UPGRADE_BUTTON } from "./NewerBuild";
import { addToCartMessage, discardMessage } from "./Notes";
import { checkedOutMessage } from "./OlderList";
import {
  cartsFromDeviceMessage,
  dismissMessage,
  heldMessage,
  sendingMessage,
} from "./OutboxList";
import { ScanPage } from "./ScanPage";

// The camera, faked: it sees whatever a test puts in `inView`.
vi.mock("./camera", () => ({ openCamera: vi.fn() }));

describe("a newer build", () => {
  const mine = "2026-11-12T10:00:00.000Z";
  const newer = JSON.stringify({ build: "2026-11-12T11:00:00.000Z" });

  /** The page, of the build `mine`; `reload` is what loading it again does. */
  function openMine(api = server().api) {
    const outbox = new Outbox(api, localStorage, new Builds(mine));
    const reload = vi.fn();
    render(<ScanPage api={api} outbox={outbox} reload={reload} />);
    return { outbox, reload };
  }

  /** Another tab, of a newer build, starting. */
  function newerTab() {
    localStorage.setItem(BUILD_KEY, newer);
    window.dispatchEvent(
      new StorageEvent("storage", { key: BUILD_KEY, newValue: newer }),
    );
  }

  const search = () =>
    screen.getByLabelText<HTMLInputElement>(say(findMessage));
  const reloadButton = () =>
    screen.queryByRole("button", { name: say(upgradeMessage) });
  const updated = say(updatedMessage);
  const mustUpgrade = say(mustUpgradeMessage);
  /** The banner's words, if it shows. */
  const banner = () =>
    screen
      .queryAllByRole("alert")
      .find((each) => each.textContent?.startsWith(updated))
      ?.querySelector("div")?.textContent ?? null;

  test("with nothing waiting and the cart empty, it offers the reload", async () => {
    const { reload } = openMine();
    await ready();
    expect(screen.queryByRole("alert")).toBeNull();
    newerTab();
    await vi.waitFor(() => expect(banner()).toBe(updated));
    tap(reloadButton() as HTMLElement);
    expect(reload).toHaveBeenCalledOnce();
  });

  test("with the cart filled, it says nothing until the cart is saved and sent", async () => {
    openMine();
    await ready();
    fillMove();
    newerTab();
    await vi.waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    expect(reloadButton()).toBeNull();
    save();
    await vi.waitFor(() => expect(banner()).toBe(updated));
    expect(reloadButton()).not.toBeNull();
  });

  test("with the cart filled, then emptied in another tab, it offers the reload", async () => {
    openMine();
    await ready();
    fillMove();
    newerTab();
    expect(banner()).toBeNull();
    storeCart(freshCart());
    window.dispatchEvent(new StorageEvent("storage", { key: CART_KEY }));
    await vi.waitFor(() => expect(banner()).toBe(updated));
    expect(reloadButton()).not.toBeNull();
  });

  test("with no catalogue, a cart filled in another tab still holds it back", async () => {
    const { api } = answering(() => json({}, HTTP_STATUS.internalServerError));
    const { outbox } = openMine(api);
    await screen.findByText(/Couldn't load the catalogue/);
    storeCart(addOne(freshCart(), 100));
    window.dispatchEvent(new StorageEvent("storage", { key: CART_KEY }));
    newerTab();
    await vi.waitFor(() => expect(outbox.builds.newer.value).toBe("other_tab"));
    expect(banner()).toBeNull();
    expect(reloadButton()).toBeNull();
  });

  test("offline, with saves waiting, it says nothing until they have gone", async () => {
    let online = false;
    const { api } = server(() =>
      online ? saved() : Promise.reject(new TypeError("offline")),
    );
    const { outbox } = openMine(api);
    await ready();
    fillMove();
    save();
    await vi.waitFor(() =>
      expect(outbox.entries.value[0]?.waitingFor).toBe("network"),
    );
    newerTab();
    await vi.waitFor(() => expect(outbox.builds.newer.value).toBe("other_tab"));
    expect(banner()).toBeNull();
    expect(reloadButton()).toBeNull();
    online = true;
    await outbox.send();
    await vi.waitFor(() => expect(banner()).toBe(updated));
  });

  /** The list of carts from this device. */
  const list = () =>
    screen
      .getByRole("heading", { name: say(cartsFromDeviceMessage) })
      .closest("section") as HTMLElement;

  /** That the list's `count` saves each say they are held, in the banner's
   * caution style, to stand out without reading as a failure, and not read
   * out: every entry is there as the page loads (Ali, 2026-11-16,
   * inventory-tng-odn, inventory-tng-n7yv). None says it is on its way. */
  function expectAllHeld(count: number) {
    const notes = within(list()).getAllByText(say(heldMessage));
    expect(notes).toHaveLength(count);
    for (const note of notes) {
      expect(note.classList).toContain("border-caution");
    }
    expect(within(list()).queryByText(say(sendingMessage))).toBeNull();
    expect(within(list()).queryByText(mustUpgrade)).toBeNull();
    expect(within(list()).queryByRole("alert")).toBeNull();
  }

  test("saves from a build too old are kept, not refused, each held, and the upgrade asked for", async () => {
    const first = deferred();
    let answer: () => Response | Promise<Response> = () => first.promise;
    const { api } = server(() => answer());
    const { outbox, reload } = openMine(api);
    await ready();
    fillMove();
    await saveQueued(outbox, 1);
    fillMove();
    await saveQueued(outbox, 2);
    // The first is out; the second waits its turn, said to be on its way.
    await vi.waitFor(() =>
      expect(within(list()).getAllByText(say(sendingMessage))).toHaveLength(2),
    );
    // A third filled now, as too old the item search adds nothing.
    fillMove();
    // Any send after is answered so too, each with a Response of its own.
    answer = () => json(tooOld, HTTP_STATUS.conflict);
    first.resolve(json(tooOld, HTTP_STATUS.conflict));
    await vi.waitFor(() => expect(banner()).toBe(mustUpgrade));
    expect(outbox.entries.value.map((each) => each.state)).toEqual([
      "waiting",
      "waiting",
    ]);
    expectAllHeld(2);
    // One saved after the banner shows is held too, never sent.
    await saveQueued(outbox, 3);
    await vi.waitFor(() => expectAllHeld(3));
    expect(
      screen.queryByRole("button", { name: say(dismissMessage) }),
    ).toBeNull();
    tap(reloadButton() as HTMLElement);
    expect(reload).toHaveBeenCalledOnce();
    // Loaded again, as the build now current: each is sent as the build
    // that queued it, which the server still holds back, so each is listed
    // as an older build's, the first put back in the empty cart.
    cleanup();
    const upgraded = new Outbox(
      api,
      localStorage,
      new Builds("2026-11-12T11:00:00.000Z"),
    );
    render(<ScanPage api={api} outbox={upgraded} reload={vi.fn()} />);
    await screen.findByText(say(addedBackMessage));
    expect(upgraded.builds.newer.value).toBeNull();
    await vi.waitFor(() =>
      expect(
        within(
          screen
            .getByRole("heading", { name: say(checkedOutMessage) })
            .closest("section") as HTMLElement,
        ).getAllByRole("button", { name: say(addToCartMessage) }),
      ).toHaveLength(2),
    );
    expect(screen.queryByText(say(heldMessage))).toBeNull();
  });

  test("saves held for the upgrade do not ask to register, which would not send them", async () => {
    let answer = () => json({ reason: "unregistered" }, HTTP_STATUS.forbidden);
    const { api } = server(() => answer());
    const { outbox } = openMine(api);
    await ready();
    fillMove();
    await saveQueued(outbox, 1);
    fillMove();
    await saveQueued(outbox, 2);
    await vi.waitFor(() =>
      expect(outbox.entries.value.map((each) => each.waitingFor)).toEqual([
        "registration",
        "registration",
      ]),
    );
    // Registered, the first sent again is held back as too old.
    answer = () => json(tooOld, HTTP_STATUS.conflict);
    await outbox.send();
    await vi.waitFor(() => expect(banner()).toBe(mustUpgrade));
    expectAllHeld(2);
    expect(within(list()).queryByRole("link")).toBeNull();
  });

  test("a save on its way is said in plain small text", async () => {
    const answer = deferred();
    const outbox = open(server(() => answer.promise).api);
    await ready();
    fillMove();
    await saveQueued(outbox, 1);
    const list = screen
      .getByRole("heading", { name: say(cartsFromDeviceMessage) })
      .closest("section") as HTMLElement;
    const note = within(list).getByText(say(sendingMessage));
    expect(note.tagName).toBe("SMALL");
    // No class at all is the point: plain, not in any note's style.
    expect(note.className).toBe("");
  });

  test("too old, a newer build's save waiting here is not counted, as that build sends it", async () => {
    // Saved by a build after `mine`.
    const newer = "2026-11-12T11:00:00.000Z";
    storeOutbox([outboxEntry({ build: newer })], newer);
    const { api } = server(() => Promise.reject(new TypeError("offline")));
    const { outbox } = openMine(api);
    await ready();
    await vi.waitFor(() =>
      expect(outbox.entries.value[0]?.waitingFor).toBe("network"),
    );
    outbox.builds.learn("too_old");
    await vi.waitFor(() => expect(banner()).toBe(updated));
  });

  test("once it is out, what an older build left is not put in the empty cart, which would hold the reload back", async () => {
    keep("inventory.outbox.v3", [
      olderSave(
        moveBody({
          lines: [
            { itemId: 100, quantity: "4", unit: "each", packageId: 1000 },
          ],
        }),
        { queuedAt: 1_700_000_000_000 },
      ),
    ]);
    openMine();
    newerTab();
    await ready();
    // Once the page has done what it does as the catalogue arrives.
    await act(() => new Promise((done) => setTimeout(done, 20)));
    expect(banner()).toBe(updated);
    screen.getByText(say(nothingInCartMessage));
    screen.getByRole("button", { name: say(addToCartMessage) });
    expect(localStorage.getItem("inventory.outbox.v3")).not.toBeNull();
  });

  test("too old with nothing waiting, it offers the reload alone", async () => {
    const { outbox } = openMine();
    await ready();
    outbox.builds.learn("too_old");
    await vi.waitFor(() => expect(banner()).toBe(updated));
    expect(reloadButton()).not.toBeNull();
  });

  test.each([
    [
      "a code typed",
      "b3zt9w",
      () => fireEvent.keyDown(search(), { key: "Enter" }),
    ],
    [
      "a pick from its list",
      "LiteBeam",
      () => tap(screen.getByRole("button", { name: "LiteBeam 5AC" })),
    ],
  ])(
    "too old, %s in the item search adds nothing, and its line says to upgrade",
    async (_how, typed, take) => {
      const { outbox } = openMine();
      await ready();
      act(() => outbox.builds.learn("too_old"));
      find(typed);
      take();
      screen.getByText(say(nothingInCartMessage));
      const line = status();
      expect(line.textContent).toBe(UPGRADE_WORDS);
      const link = within(line).getByRole("link", {
        name: say(upgradeMessage),
      });
      expect(link.getAttribute("href")).toBe(`#${UPGRADE_BUTTON}`);
    },
  );

  test("too old with the cart filled, it asks for the upgrade, as the cart is kept", async () => {
    const { outbox } = openMine();
    await ready();
    fillMove();
    outbox.builds.learn("too_old");
    await vi.waitFor(() => expect(banner()).toBe(mustUpgrade));
    expect(reloadButton()).not.toBeNull();
  });

  test("too old with the cart filled but not kept, it says upgrading empties it", async () => {
    const { outbox, reload } = openMine();
    await ready();
    refusingWrites(CART_KEY);
    fillMove();
    screen.getByText(say(notKeepingMessage));
    outbox.builds.learn("too_old");
    await vi.waitFor(() =>
      expect(banner()).toBe(say(mustUpgradeNotKeptMessage)),
    );
    // Still offered: the volunteer may note the cart first.
    tap(reloadButton() as HTMLElement);
    expect(reload).toHaveBeenCalledOnce();
  });

  test("too old with an empty cart the browser would not write, none being stored, nothing is lost", async () => {
    const { outbox } = openMine();
    await ready();
    refusingWrites(CART_KEY);
    pick(say(yourNameMessage), "1");
    expect(screen.queryByText(say(notKeepingMessage))).toBeNull();
    outbox.builds.learn("too_old");
    await vi.waitFor(() => expect(banner()).toBe(updated));
  });

  test("too old with the cart discarded but its lines still stored, it says upgrading empties it, as they would come back (inventory-tng-xm07)", async () => {
    const { outbox } = openMine();
    await ready();
    fillMove();
    refusingWrites(CART_KEY);
    refusingRemovals(CART_KEY);
    tap(screen.getByRole("button", { name: say(discardCartMessage) }));
    tap(screen.getByRole("button", { name: say(discardMessage) }));
    screen.getByText(say(nothingInCartMessage));
    screen.getByText(say(notKeepingMessage));
    outbox.builds.learn("too_old");
    await vi.waitFor(() =>
      expect(banner()).toBe(say(mustUpgradeNotKeptMessage)),
    );
  });

  test("too old with the cart not kept, once another tab writes the cart it is kept again, and not said otherwise (inventory-tng-xm07)", async () => {
    const { outbox } = openMine();
    await ready();
    const refused = refusingWrites(CART_KEY);
    fillMove();
    screen.getByText(say(notKeepingMessage));
    refused.mockRestore();
    storeCart(addOne(freshCart(), 100));
    window.dispatchEvent(new StorageEvent("storage", { key: CART_KEY }));
    await vi.waitFor(() =>
      expect(screen.queryByText(say(notKeepingMessage))).toBeNull(),
    );
    outbox.builds.learn("too_old");
    await vi.waitFor(() => expect(banner()).toBe(mustUpgrade));
  });
});
