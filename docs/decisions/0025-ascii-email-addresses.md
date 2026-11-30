# 0025 — Email addresses are plain ASCII, for now

**Status:** accepted · 2026-11-30

## Context

The browser's own email box (`type="email"`) refused `jürgen@example.com`
in its own words, though the server would store it, and sent
`user@bücher.example` in Punycode, so what was stored was not what was
typed (inventory-tng-0nz2).

An address with letters outside ASCII (RFC 6531) reaches its mailbox only
if every server on the route speaks SMTPUTF8: our outbound provider, the
recipient's, and any relay between. We cannot check that, so mail to such
an address may silently never arrive. Administrators' addresses carry
password resets and notices.

## Decision

- **No address outside ASCII is taken, before or after the @,** for
  administrators and volunteers alike (Ali, 2026-11-30, New York time).
  The refusal says, in the app's own translated words, that only
  letters a to z without accents, digits 0 to 9 and symbols such as
  . + - _ are taken.
- **The server checks with email-validator,** the library Pydantic's
  `EmailStr` wraps, called directly so its options and our words are in
  our hands: syntax only, never DNS. It still takes an internationalized
  domain, so the app refuses any non-ASCII character itself first. The
  address is stored as email-validator spells it in ASCII.
- **The database holds it too:** a CHECK on `admin` and `volunteer` refuses
  an address outside ASCII.
- **The browser checks with valibot's `rfcEmail`,** which is ASCII only,
  as the address is typed, and holds Save back with the server's words,
  but for one over the length limit, which the page calls too long. It
  is laxer than email-validator, never stricter.
- **Email boxes are text boxes** with `inputmode="email"`, not
  `type="email"`, so the app's words are the ones shown, with scripts or
  without, and what was typed is what is sent. Phones still show the
  email keyboard.

## Consequences

- Someone whose only address has accented letters cannot be given one.
- To take such addresses later: confirm that the outbound mail provider
  sends SMTPUTF8, set `allow_smtputf8=True` and drop the ASCII refusal on
  the server, in the browser check and in the CHECK constraints, and decide
  how a refused delivery is told to an administrator.
