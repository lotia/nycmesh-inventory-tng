/**
 * An email box takes plain ASCII only, as the server does
 * (docs/decisions/0025, inventory-tng-0nz2): an accented address, before
 * or after the @, says so under the box in the app's words, not the
 * browser's, and holds Add back (frontend/src/admin/email-address.ts);
 * an ASCII address as long as the server takes is saved.
 */
import { expect, type Locator, type Page } from "@playwright/test";
import shared from "../src/admin/email-cases.json" with { type: "json" };
import { heldBackUntilPutRight } from "./held-back";
import { mostOf } from "./most-characters";
import { named, test, unique } from "./own-rows";

/** The longest label of a domain name (RFC 1035). */
const LABEL_MOST = 63;

/** An address of `most` characters, starting with `start`: three labels
 * as long as a domain takes, and `start` made up to the rest with a's. */
function longest(start: string, most: number): string {
  const domain = `${Array(3).fill("b".repeat(LABEL_MOST)).join(".")}.org`;
  return `${start.padEnd(most - domain.length - 1, "a")}@${domain}`;
}

/** The volunteers page's Add form, a name filled in: the name, its email
 * box, and Add. */
async function addForm(
  page: Page,
): Promise<{ name: string; email: Locator; add: Locator }> {
  return {
    name: await named(page, "/admin/volunteers", "Volunteer"),
    email: page.getByLabel(/^Email/),
    add: page.getByRole("button", { name: "Add", exact: true }),
  };
}

test("an accented address says only plain letters are taken, and holds Add back", async ({
  page,
}) => {
  const { email, add } = await addForm(page);
  for (const accented of ["jürgen@example.com", "user@bücher.example"]) {
    await heldBackUntilPutRight(
      email,
      add,
      page.getByText(shared.words.plain),
      {
        refused: accented,
        right: "jurgen@example.com",
      },
    );
  }
});

test("an ASCII address as long as the server takes is saved", async ({
  page,
}) => {
  const { name, email, add } = await addForm(page);
  const most = await mostOf(email);
  const address = longest(unique("v").replace(" ", "."), most);
  expect(address).toHaveLength(most);
  await email.fill(address);
  await add.tap();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(name);
  await expect(page.getByLabel(/^Email/)).toHaveValue(address);
});
