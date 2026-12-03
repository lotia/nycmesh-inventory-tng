# 0024 — How long a name may be, held in NAME_MAX

**Status:** accepted · 2026-11-30 · amended 2026-12-02, New York time
(the limit's copies held by review)

## Context

Every named thing (an item, an alias, a package, a category, a place, a
volunteer, a reason, a code's label) is refused past 200 characters. An
agent picked 200 on 2026-11-02 while building categories
(inventory-tng-8i4.14.1), with no reason recorded. Later work reused it,
and some tests and docs copied the number (inventory-tng-4eep).

## Decision

- **Keep 200** (Ali, 2026-11-30, New York time). It is well above any
  real name: it bounds abuse and runaway input.
- **One constant holds it:** `NAME_MAX` in
  `backend/src/inventory_tng/models/names.py`. The forms' checks and each
  box's `data-most-characters` (`web/text_limits.py`), `SEARCH_MAX` and
  `OVER_RECORDED_WORDS_MAX` read it. Python tests import it; browser
  tests read it from the box on the page.
- **What it bounds:** what a form may post, how long a printed label can
  get (the print layout is tested at the limit), and the work a search
  does.
- **The database does not enforce it for names:** name columns are `text`
  with no length CHECK. Only the over-recorded words have one, written
  out as a number by its migration.
- **A respelt name may be stored a little over the limit,** as item,
  alias and package names are counted before reading rules respell them
  (Ali, 2026-11-30, New York time, inventory-tng-k3ku). The text column
  holds it, and its item or package is saved again with it as it is.

## Consequences

- Changing the limit is one edit to `NAME_MAX`, plus a migration for the
  over-recorded words' CHECK.
- `backend/tests/codebase/test_limits_not_copied.py` keeps the value from
  being copied.

## Amendment: the limit's copies held by review (2026-12-02)

Decided by Ali on 2026-12-02, New York time (inventory-tng-mg0t):
`test_limits_not_copied.py` is removed, as it held how the code is
written, not what it does. Browser tests still read the limit from the
box (`frontend/browser-tests/most-characters.ts`), and review keeps the
value from being copied.
