import { screen, within } from "@testing-library/preact";
import { expect, test, vi } from "vitest";
import { say } from "../shared/i18n";
import type { Problem } from "../shared/outbox";
import { problemWords } from "../shared/outbox-notes";
import { telemetry } from "../shared/telemetry";
import { saved } from "../testing/fetch";
import { KEY, moveBody, outboxEntry, storeOutbox } from "../testing/saves";
import {
  expectBold,
  fillMove,
  open,
  ready,
  save,
  saves,
  server,
  storedCart,
  tap,
  UUID,
} from "../testing/scan-page";
import {
  restInCartMessage,
  restWithoutRefusedMessage,
  takenOffMessage,
} from "./add-the-rest";
import { addedBackMessage } from "./CartForm";
import { addToCartMessage } from "./Notes";
import { cartNotEmptyMessage } from "./OlderList";
import { dismissMessage } from "./OutboxList";

// The camera, faked, as the page imports it.
vi.mock("./camera", () => ({ openCamera: vi.fn() }));

const SUMMARY = "Move: 2 items from Hub to Van";
const retiredNoneLeft: Problem = {
  names: { of: "line", n: 1 },
  kind: "retired_package_none_left",
};

/** A move of a box of radios (line 1) and 2 m of cable (line 2), refused
 * with `problems`, kept in the outbox; the page open on it. */
async function refusedWith(...problems: Problem[]) {
  storeOutbox([
    outboxEntry({
      body: moveBody({
        lines: [
          {
            itemId: 100,
            quantity: "4",
            unit: "each",
            packageId: 1000,
            packageSize: "4",
          },
          { itemId: 101, quantity: "2", unit: "m", packageId: null },
        ],
      }),
      state: "refused",
      reason: { code: "refused", problems },
    }),
  ]);
  const { api, sent } = server(() => saved(78));
  const outbox = open(api);
  await ready();
  const entry = screen.getByText(SUMMARY).closest("li") as HTMLElement;
  return { entry, outbox, sent };
}

const addTheRest = (entry: HTMLElement) =>
  within(entry).queryByRole("button", { name: say(addToCartMessage) });

test("Add to cart, under a refused batch, puts the other lines in the cart, says each taken off and why, and Record sends them under a key of their own (Ali, 2026-11-20, inventory-tng-clvh)", async () => {
  const record = vi.spyOn(telemetry, "record");
  record.mockClear();
  const { entry, outbox, sent } = await refusedWith(retiredNoneLeft);
  // Just above the button, plain, what it does (Ali, 2026-11-20,
  // inventory-tng-3ukw).
  const hint = within(entry).getByText(say(restWithoutRefusedMessage));
  expect(hint.closest("strong, .alert, [role=alert]")).toBeNull();
  expect(hint.nextElementSibling).toBe(addTheRest(entry));
  tap(addTheRest(entry) as HTMLElement);
  const cart = storedCart();
  expect(cart.lines.map((line: { itemId: number }) => line.itemId)).toEqual([
    101,
  ]);
  expect(cart.batchKey).toMatch(UUID);
  expect(cart.batchKey).not.toBe(KEY);
  const status = screen
    .getByText(say(addedBackMessage))
    .closest("[role=status]");
  within(status as HTMLElement).getByText(
    say(takenOffMessage, {
      name: "LiteBeam 5AC",
      why: problemWords("retired_package_none_left"),
    }),
  );
  // Offered no more, nor what it does, and said to be in the cart; the
  // refusal stays listed.
  expect(addTheRest(entry)).toBeNull();
  expect(within(entry).queryByText(say(restWithoutRefusedMessage))).toBeNull();
  const inCart = within(entry).getByText(say(restInCartMessage));
  // The button keeps its room, unseen, so Dismiss does not rise to where it
  // was for a second tap to land on.
  const room = inCart.nextElementSibling as HTMLElement;
  expect(room.tagName).toBe("BUTTON");
  expect(room.getAttribute("aria-hidden")).toBe("true");
  expect(room.classList.contains("invisible")).toBe(true);
  within(entry).getByRole("button", { name: say(dismissMessage) });
  expect(outbox.entries.value[0]?.reason).toMatchObject({ added: true });
  expect(
    record.mock.calls.filter(([event]) => event.kind === "rest_put_back"),
  ).toEqual([[{ kind: "rest_put_back" }]]);

  save();
  await vi.waitFor(() => expect(saves(sent)).toHaveLength(1));
  const body = await (saves(sent)[0] as Request).clone().json();
  expect(body.key).toBe(cart.batchKey);
  expect(body.lines).toEqual([
    expect.objectContaining({ itemId: 101, quantity: "2", unit: "m" }),
  ]);
  // Recorded, the words keep their room, unseen.
  await vi.waitFor(() =>
    expect(
      within(entry)
        .getByText(say(restInCartMessage))
        .getAttribute("aria-hidden"),
    ).toBe("true"),
  );
});

test("Add to cart, under a refused batch, takes only an empty cart, saying so, and is offered still", async () => {
  const { entry } = await refusedWith(retiredNoneLeft);
  fillMove();
  tap(addTheRest(entry) as HTMLElement);
  expectBold(within(entry).getByRole("alert"), say(cartNotEmptyMessage));
  expect(
    storedCart().lines.map((line: { itemId: number }) => line.itemId),
  ).toEqual([101]);
  expect(screen.queryByText(say(addedBackMessage))).toBeNull();
  expect(addTheRest(entry)).not.toBeNull();
  expect(within(entry).queryByText(say(restInCartMessage))).toBeNull();
});

test("each refused batch's Add to cart is described by its batch's words (inventory-tng-zwnj)", async () => {
  // Two batches under one key, told apart by their cable's length.
  const refused = (to: string, cable: string) =>
    outboxEntry({
      body: moveBody({
        lines: [
          {
            itemId: 100,
            quantity: "4",
            unit: "each",
            packageId: 1000,
            packageSize: "4",
          },
          { itemId: 101, quantity: cable, unit: "m", packageId: null },
        ],
      }),
      summary: { from: "Hub", to },
      state: "refused",
      reason: { code: "refused", problems: [retiredNoneLeft] },
    });
  storeOutbox([refused("Van", "2"), refused("Shelf", "3")]);
  open(server(() => saved(78)).api);
  await ready();
  for (const to of ["Van", "Shelf"]) {
    const words = `Move: 2 items from Hub to ${to}`;
    const entry = screen.getByText(words).closest("li") as HTMLElement;
    const add = screen.getByRole("button", {
      name: say(addToCartMessage),
      description: words,
    });
    expect(entry.contains(add)).toBe(true);
  }
});

// Which refusals have no rest is restOf's (add-the-rest.test.ts).
test("a refusal with no rest offers no Add to cart", async () => {
  const { entry } = await refusedWith({ names: null, kind: "not_found" });
  expect(addTheRest(entry)).toBeNull();
  expect(within(entry).queryByText(say(restWithoutRefusedMessage))).toBeNull();
});
