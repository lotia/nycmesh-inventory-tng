import { fireEvent, screen } from "@testing-library/preact";
import { expect, test, vi } from "vitest";
import { say } from "../shared/i18n";
import { boxProblems, typedBoxes } from "../testing/boxes";
import { openSpool, testCatalogue } from "../testing/catalogue";
import { saved } from "../testing/fetch";
import { find, open, pick, ready, server, tap } from "../testing/scan-page";
import { fromMessage } from "./CartForm";
import { kindWords } from "./cart";
import { wrongLengthMessage } from "./OpenPackageCard";

// The camera, faked: it sees whatever a test puts in `inView`.
vi.mock("./camera", () => ({ openCamera: vi.fn() }));

/** Every box the page makes, in the states that show each: an item with a
 * package, so a box for its count and one for what is loose; an open
 * package, with its cut and, asked for by Shows the wrong length?, what is
 * on it now; and an install, with its number. The item search is a search
 * box, whose type picks its keyboard. */
test("no box is the browser's email box, limits its length, or leaves its keyboard unnamed", async () => {
  const { api } = server(saved, {
    ...testCatalogue,
    openPackages: [openSpool()],
  });
  open(api);
  await ready();
  tap(screen.getByLabelText(say(kindWords.install)));
  pick(say(fromMessage), "10");
  find("litebeam");
  tap(screen.getByRole("button", { name: "LiteBeam 5AC" }));
  find("cat6");
  tap(screen.getByRole("button", { name: "Cat6 cable" }));
  tap(screen.getByRole("button", { name: say(wrongLengthMessage) }));
  fireEvent.input(screen.getByLabelText(/install number/), {
    target: { value: "1" },
  });
  // The install's number; the Box's count and what is loose, of the radio
  // and of the cable; the cut from the open Spool, and what is on it now.
  expect(typedBoxes(document.body)).toHaveLength(7);
  expect(boxProblems(document.body)).toEqual([]);
});
