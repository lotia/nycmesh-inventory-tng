import { fireEvent, render, screen, within } from "@testing-library/preact";
import { describe, expect, test, vi } from "vitest";
import { MINUTE_MS } from "../shared/durations";
import { HTTP_STATUS } from "../shared/http-status";
import { say } from "../shared/i18n";
import { Outbox } from "../shared/outbox";
import { testCatalogue } from "../testing/catalogue";
import { answering, deferred, json, saved } from "../testing/fetch";
import { expectBold, open, ready, server } from "../testing/scan-page";
import {
  fromMessage,
  noNamePickedMessage,
  pickPlaceMessage,
  yourNameMessage,
} from "./CartForm";
import { couldNotLoadMessage, ScanPage, tryAgainMessage } from "./ScanPage";

// The camera, faked: it sees whatever a test puts in `inView`.
vi.mock("./camera", () => ({ openCamera: vi.fn() }));

describe("loading", () => {
  test("the catalogue fills the choices", async () => {
    open();
    await ready();
    const names = within(
      screen.getByLabelText(say(yourNameMessage)),
    ).getAllByRole("option");
    expect(names.map((option) => option.textContent)).toEqual([
      say(noNamePickedMessage),
      "Ada",
      "Grace",
    ]);
    const places = within(screen.getByLabelText(say(fromMessage))).getAllByRole(
      "option",
    );
    expect(places.map((option) => option.textContent)).toEqual([
      say(pickPlaceMessage),
      "Hub",
      "Hub › Shelf A",
      "Van",
    ]);
  });

  test("an older load answering after a newer one is not shown", async () => {
    const older = deferred();
    const first = answering(() => older.promise).api;
    const outbox = new Outbox(first);
    const { rerender } = render(
      <ScanPage api={first} outbox={outbox} reload={vi.fn()} />,
    );
    const newer = {
      ...testCatalogue,
      volunteers: [{ id: 3, name: "Hedy" }],
    };
    const second = server(saved, newer).api;
    rerender(<ScanPage api={second} outbox={outbox} reload={vi.fn()} />);
    await screen.findByRole("option", { name: "Hedy" });
    older.resolve(json(testCatalogue, HTTP_STATUS.ok));
    await new Promise((done) => setTimeout(done, 0));
    expect(screen.queryByRole("option", { name: "Ada" })).toBeNull();
  });

  test("an unregistered browser is sent to register", async () => {
    const { api } = answering(() =>
      json({ reason: "unregistered" }, HTTP_STATUS.forbidden),
    );
    open(api);
    const alert = await screen.findByRole("alert");
    // A failure: in bold, the link too (Ali, inventory-tng-93z).
    expectBold(
      alert,
      "This browser isn't registered yet. Register it, then come back.",
    );
    expect(within(alert).getByRole("link").getAttribute("href")).toBe(
      "/register",
    );
  });

  test("a withdrawn registration says so", async () => {
    const { api } = answering(() =>
      json({ reason: "revoked" }, HTTP_STATUS.forbidden),
    );
    open(api);
    expect((await screen.findByRole("alert")).textContent).toContain(
      "registration was withdrawn",
    );
  });

  test("a failed load can be tried again", async () => {
    let first = true;
    const { api } = answering(() => {
      if (first) {
        first = false;
        return json(
          { reason: "database_unavailable" },
          HTTP_STATUS.serviceUnavailable,
        );
      }
      return json(testCatalogue, HTTP_STATUS.ok);
    });
    open(api);
    expect((await screen.findByText(say(couldNotLoadMessage))).tagName).toBe(
      "STRONG",
    );
    fireEvent.click(screen.getByRole("button", { name: say(tryAgainMessage) }));
    await ready();
  });

  test("a page left open fetches a stale catalogue again", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let catalogue = testCatalogue;
    const { api } = answering(() => json(catalogue, HTTP_STATUS.ok));
    open(api);
    await ready();
    catalogue = {
      ...testCatalogue,
      volunteers: [...testCatalogue.volunteers, { id: 3, name: "Hedy" }],
    };
    await vi.advanceTimersByTimeAsync(11 * MINUTE_MS);
    expect(await screen.findByRole("option", { name: "Hedy" })).toBeDefined();
  });
});
