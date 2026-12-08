# 0023 — Code laid out by feature

**Status:** accepted · 2026-11-17 · amended 2026-11-18 (how files and
tests are named), 2026-11-20 (a module's tests split by aspect),
2026-11-24 (each package's tests in a folder of its own), 2026-11-27
(sub-feature packages), 2026-12-02, New York time (layout held by
review) and 2026-12-04 (tooling tests)

## Context

In `backend/src/inventory_tng`, routes, page rendering, queries and rules
were mixed in the same files, and the top folder held rules, JSON
endpoints, sign-in routes, plumbing and commands side by side, so it was
hard to find where something happens (inventory-tng-x8bp). `frontend/src`
held every module of every page in one folder (inventory-tng-x5jz). Ali
decided the structure below on 2026-11-17.

## Decision

- **Package by feature**, such as `catalogue/`, `stock/` or `devices/`.
  Every feature names its files by the same roles: `<thing>.py` for a
  table's rules and writes (its owner, 0016); one each of `queries.py`,
  `forms.py`, `paths.py` and `guards.py`, the last for what every route
  needing a sign-in or a device depends on, and the reply it refuses
  with; and, named for the page, endpoint or command each serves,
  `<page>_routes.py` for HTML pages, `<thing>_api.py` for JSON,
  `<thing>_schemas.py` and `<command>_command.py`, as
  `admins/sign_in_routes.py`, `scan/batch_api.py` or
  `admins/sealed_totp_keys_command.py` (Amendment, 2026-11-18, replacing
  `routes.py`, `api.py`, `schemas.py` and `command.py` while a feature
  had only one). URLs do not change. A feature may hold sub-feature
  packages (Amendment, 2026-11-27).
- **The top of `inventory_tng`** holds only the entry points (`app.py`,
  `server.py`, `__main__.py` and `manage.py`), `models/` and
  `templates/`, beside folders of data such as `locales/`.
- **`models/`** holds the mapped classes, a module per feature named for
  it, with what they share in `base.py`, `names.py` and `search_text.py`.
  Its `__init__.py` imports every module, so `Base.metadata`, Alembic and
  the guards see every table (Ali, 2026-11-18, inventory-tng-h657.1). It
  re-exports nothing: callers import a model's names from the module it is
  in, never the module itself (Amendment, 2026-11-18).
- **`templates/`** has a folder per feature, named as its package, with
  the pages its routes render and the partials only its pages include.
  Layouts and partials more than one feature uses, and the pages `web/`
  renders, stay at the top (Ali, 2026-11-18, inventory-tng-h657.2). A
  test in `backend/tests/codebase/test_import_directions.py` checks that
  only its feature uses a feature's folder, and that what sits at the top
  is shared.
- **`web/`** holds what every server-rendered page shares; **`core/`**
  holds plumbing, such as settings, db, history, logs, telemetry and mail.
  Core means plumbing, not business rules.
- **The administrators' navigation** is `web/navigation.py`: every
  section, in order, and its badge, listed by name, set by nothing at
  import (inventory-tng-atmx.10).
  It imports features' `paths.py` and what a badge counts with, never
  their routes, which import `web/pages.py`, which imports it.
- **No service layer and no repositories.** A route file does routing
  only: decorated handlers (`@router.get`, `@router.post`), one router per
  module, included by name in `app.py`, never discovered. A handler reads
  the request, calls `forms.py`, `queries.py` and the rules, then renders,
  returns or redirects. Queries are plain functions taking a `Session`; a
  trivial `session.get` may stay in a handler. Forms are plain functions
  given the form's fields, never the request. Plumbing with an endpoint of
  its own keeps it beside it, as `core/health.py` does.
- **One entry point for operator commands**, `python -m
  inventory_tng.manage <command>`, built with argparse (Ali, 2026-11-17,
  inventory-tng-icnp): a fixed table of each command's name, its module
  and a line on what it does, never discovered. It imports only the
  command chosen; with no command it lists them all. Each command sets up
  its own process (0007).
- **Developer tools** live in `backend/devtools/`, beside `tests/` and
  outside `src/`, so no image ships them (Ali, 2026-11-18,
  inventory-tng-wzlr). A tool that writes a file the app or the frontend
  reads belongs there; one that writes a reference file only tests read
  stays in `tests/helpers/`. They have one entry point, `python -m
  devtools <command>`, run from `backend/`: its commands, in `COMMANDS` in
  its `__main__.py`, are listed and dispatched as the operator's are, by
  the same code (`core/entry_point.py`), so the two cannot drift. Modules
  in `src/` that a tool uses, such as `core/local_env.py` and
  `catalogue/units/units.py`, have no `python -m` path of their own.
- **Imports go one way**, held by
  `backend/tests/codebase/test_import_directions.py`:
  - rules, queries and forms import neither FastAPI nor `web/`, but for
    `web/formatting.py`, `web/forms.py`, `web/form_problems.py` and
    `web/typed_emails.py`, which import neither themselves
    (inventory-tng-atmx.2, inventory-tng-atmx.7, inventory-tng-v8sq,
    inventory-tng-0nz2);
  - route files run no queries (`select`, `execute`, `scalar`, `scalars`);
  - core imports nothing of the app but core and `models/`;
  - no feature's routes import another feature's routes; they link
    through its `paths.py`. A sub-feature is part of its feature here
    (Amendment, 2026-11-27);
  - nothing of the app imports `backend/devtools/` (inventory-tng-wzlr);
  - nothing in `stock/` imports `scan/`: a volunteer's batch
    (`scan/batch.py`) writes through the ledger, so imports run from scan
    to stock (Ali, 2026-11-18, inventory-tng-h657.4).

  The app breaks none of them: the breaks found when the test was written,
  all in `web/once.py`, went when it was split (inventory-tng-h657.3). On
  2026-11-17 Ali dropped two rules that caught no real harm, package
  `__init__.py` files staying empty and only the entry point importing a
  command; the same change dropped a third, that a `paths.py` imports only
  core and other `paths.py`, as a cycle through one fails at import anyway
  (inventory-tng-atmx.16).

- **The frontend**, `frontend/src/`, is grouped by page (Ali, 2026-11-17,
  inventory-tng-x5jz): `scan/`, `register/` and `admin/` hold what one
  page uses, `shared/` what more than one does, and `testing/` the
  helpers only tests import. The entries, `styles.css`, `api/`,
  `locales/` and the unit tables stay at the top. No barrel files. Tests
  sit beside their modules. Imports go one way, held by Biome's
  `noRestrictedImports` in `frontend/biome.json`: `shared/` imports no
  page's folder, a page's folder imports no other page's, neither imports
  an entry, and only tests import `testing/`. The patterns match a
  folder's name anywhere in a relative path, never in a package's. Tests
  may import any folder, as some check every page's words together
  (inventory-tng-atmx.14).

We rejected a central routes file wired with `add_api_route`, which is not
how FastAPI apps are usually read, and import-linter, as the rules fit a
short test. `core/` is the name FastAPI's full-stack template uses;
`platform` clashes with Python's own module.

## Consequences

- On 2026-11-18, as Ali decided (inventory-tng-5q07), `models.py` was
  split into `models/` (inventory-tng-h657.1) and the templates into a
  folder per feature (inventory-tng-h657.2).
- On 2026-11-18 the developer tools left `src/` for `backend/devtools/`
  (inventory-tng-wzlr), each in the tables below. `dev/suite_report.py`
  kept its name; the commands of `core/local_env.py` and
  `catalogue/units.py` became `setting.py` and `write_unit_table.py`,
  with `units.TABLE` as `write_unit_table.TABLE`.
- On 2026-11-18, as Ali decided (inventory-tng-h657.4), `stock/ledger.py`
  was split into its core, the one writer, and three parts that call it:
  its reads (`stock/moments.py`), counts and adjustments
  (`stock/counts.py`) and a volunteer's batch (`scan/batch.py`). The
  ledger no longer imports `scan/batch_schemas.py` (inventory-tng-4jxw)
  or `stock/open_packages.py`. The `ledger.py` row below gives each
  name's home.
- On 2026-11-18 the files serving one page, endpoint or command took the
  names the amendment below gives them (inventory-tng-u3fp.2), each in the
  tables below. The two replies other endpoints declare left
  `devices/schemas.py`: a refused device's for `devices/guards.py`, which
  refuses it, and a rate limit's for `core/rate_limits.py`.
- On 2026-11-18 the other files and names the amendment's decision named
  were renamed or moved (inventory-tng-u3fp.3), each in the tables below,
  and callers stopped importing modules under an alias.
- On 2026-11-18 `web/once.py` was split in two (inventory-tng-h657.3):
  `core/sent_forms.py`, the `sent_form` table's owner, which imports
  neither FastAPI nor `web/`, and `web/single_use_forms.py`, the form
  field, the template global and the page saying a form was sent again.
  "Once" became "single-use" in their names and in the form field's,
  which is `single_use`.
- On 2026-11-18 `models/names.py` was split in two (inventory-tng-u3fp.6):
  `models/names.py` keeps how a name is stored and keyed, and
  `models/search_text.py` holds how text is folded, kept and matched for
  search. The test of the fold reference took the new module's name.
- On 2026-11-18 `core/db.py` was split in four, each named `db_` and its
  job (inventory-tng-u3fp.7): `core/db_sessions.py`, `core/db_locking.py`,
  `core/db_protection.py` and `core/db_errors.py`. No `core/db.py` is left.
  The test of the pools and sessions took the first one's name.
- On 2026-11-18 `core/mail.py` was split in two (inventory-tng-u3fp.8):
  `core/mail.py` keeps how mail is sent, and `admins/mail_messages.py`
  holds what each mail says, as every mail is to administrators. Its
  test was split alike: the tests of reset links went to
  `admins/test_reset_routes.py`, and those of which action sends a notice
  to the tests of that action's routes.
- On 2026-11-18 an authenticator's TOTP key and the checking of its
  codes left `admins/accounts.py` for `admins/totp_codes.py`
  (inventory-tng-u3fp.9), apart from `admins/totp_keys.py`, which seals
  those keys at rest. Its test of a code's time window moved alike. The
  username, email and password checks stayed in `admins/accounts.py`.
  Moved to `admins/forms.py`, which imports `admins/accounts.py`, they
  would make a cycle: `admins/accounts.py`'s operator invitation checks
  the username and email too.
- Later on 2026-11-18 Ali renamed both TOTP modules for their jobs
  (inventory-tng-u3fp.9), as a reader looking for TOTP keys opened the
  one that seals them: `admins/totp_codes.py`, named above, became
  `admins/authenticator_totp.py`, an authenticator's key, setup link and
  code checks; `admins/totp_keys.py` became `admins/sealed_totp_keys.py`,
  the keys sealed at rest, and its command
  `admins/sealed_totp_keys_command.py`. The operator's command
  `totp-keys` became `sealed-totp-keys`. Their tests were renamed alike,
  with the command's tests in a file of their own.
- On 2026-11-18 `stock/over_recorded.py` was split in two
  (inventory-tng-u3fp.10): it keeps what changes a check, raising,
  settling and counting one, and `stock/over_recorded_queries.py` holds
  what the administrators' pages read and show of them. The queries
  import the few names they share from `stock/over_recorded.py`, never
  the other way. The tests kept their names: each drives the pages, and
  so both modules.
- On 2026-11-18 three frontend modules were split (inventory-tng-u3fp.11),
  each in the tables below: `scan/older.ts` into `scan/older-builds.ts`,
  reading, tidying, comparing and removing what older builds left, and
  `scan/older-to-cart.ts`, putting one back in the cart; `shared/outbox.ts`
  into the queue and `shared/outbox-notes.ts`, what the page says of a
  batch; `scan/offered.ts` into the open packages offered and
  `scan/unseen-batches.ts`, the batches a catalogue has not seen. In each
  pair one module imports the other, never back, but for types:
  `nextWhole` and `linesSaid` stayed in `scan/older-builds.ts` for that.
  Their tests were split by the function each checks; those that drive
  the outbox, its notes included, stayed in `shared/outbox.test.ts`, and
  `scan/ScanPage.older-build.test.tsx` drives the page, so stayed whole.
  `placeSides` and `Repeats` left `scan/label-codes.ts`, and
  `browser-tests/labels.ts` became `print-labels.ts`
  (inventory-tng-u3fp.12).
- On 2026-11-20 three oversized frontend test files were split by aspect
  (inventory-tng-vtda.13): `shared/outbox.test.ts` into a
  `shared/outbox.<aspect>.test.ts` per describe group,
  `scan/ScanPage.older-build.test.tsx` into
  `ScanPage.older-build-list.test.tsx` and
  `ScanPage.older-build-recorded.test.tsx`, and from
  `scan/ScanPage.cart.test.tsx` its open packages and its outbox went to
  `ScanPage.open-packages.test.tsx` and `ScanPage.outbox.test.tsx`. What
  the parts share is in `testing/outbox.ts` and `testing/older-list.ts`.
- On 2026-11-23 `stock/open_packages.py` was split in two
  (inventory-tng-9gwp): it keeps the open packages' rows, making,
  reporting, checking and closing them, and `stock/package_forms.py`
  holds an item's stock split by form and the orders each form is listed
  in. Their tests kept their names: `test_package_forms_*.py` test sealed
  and open packages as one feature, through the ledger, the open
  packages' rows and counts, and `test_package_forms_stock.py` tests the
  split by form.
- On 2026-11-23, as Ali decided (inventory-tng-9gwp), opening and
  resealing authenticators' keys left `admins/accounts.py` for
  `admins/sealed_totp_keys.py`, named for that job: `_opened`, as
  `open_key`, `unreadable_authenticators` and `reseal_authenticators`.
  `admins/accounts.py` imports `open_key` for sign-in, never the other
  way. `retire_authenticators` stayed, as it is account work (sessions,
  sign-in and mail) using the accounts' own helpers. `CURRENT_TOTP` went
  to `models/admins.py`, beside `Authenticator`, as both modules filter
  on it.
- On 2026-11-23, as Ali decided (inventory-tng-9gwp), `Base` and its
  constraints' naming convention left `core/db_sessions.py`, which is
  about pools and sessions, for `core/db_base.py`, beside the other `db_`
  modules. `models/base.py` would make a cycle: it imports
  `core/history.py`, which imports `Base`.
- Older decision records keep the paths of their time. The tables below
  give each old path's new home; a later move adds its rows.

In `backend/src/inventory_tng/`, these files moved whole into a feature
and kept their names:

| Folder | Old paths |
| --- | --- |
| `admins/` | `accounts.py`, `activity.py` |
| `catalogue/` | `categories.py`, `items.py`, `names.py`, `reading_rules.py`, `units.py` |
| `core/` | `command.py`, `cross_site.py`, `database_role.py`, `db.py`, `history.py`, `local_env.py`, `local_time.py`, `logs.py`, `mail.py`, `masking.py`, `phrases.py`, `rate_limits.py`, `request_logging.py`, `settings.py`, `telemetry.py`, `time_zones.py` |
| `labels/` | `labels.py` |
| `places/` | `locations.py` |
| `scan/` | `bundle.py`, `page_builds.py` |
| `stock/` | `adjustment_reasons.py`, `over_recorded.py`, `admin/needs_action.py` |
| `volunteers/` | `volunteers.py` |
| `web/` | `once.py`, `security_headers.py`, `admin/listing.py` |

The rest were renamed or split, sorted by old path. Unless a row says
otherwise, a page's paths went to its feature's `paths.py`, how its forms
are read, with their problems in words, to its `forms.py`, and its
queries to its `queries.py`.

| Old path | New paths |
| --- | --- |
| `account.py` | `admins/account_routes.py` |
| `admin/__init__.py` | its docstring: `web/admin.py`; the navigation's sections and badges: `web/navigation.py`; the pages' routers, included in order: `app.py` |
| `admin/admins.py` | `admins/admins_routes.py` |
| `admin/categories.py` | `catalogue/categories_routes.py`; `TAKEN`: `catalogue/forms.py`, as `CATEGORY_TAKEN` |
| `admin/common.py` | `web/admin.py`; how a form is checked, and `RULES`: `web/forms.py`; `ADMIN`: `web/paths.py`; `ADMINS`: `admins/paths.py`; `LABELS`: `labels/paths.py`; the sections' names (`SECTION_ITEMS` and the others): `web/navigation.py` |
| `admin/counts.py` | `stock/counts_routes.py`; `badge`: `web/navigation.py`, as `counts_badge` |
| `admin/devices.py` | `devices/routes.py` |
| `admin/home.py` | `admins/home_routes.py`; its query: `catalogue/queries.py`, as `current_count` |
| `admin/items.py` | `catalogue/items_routes.py`; `SORTING`, `SEARCHED`: `catalogue/items_listing.py`; `_in_stock`: `stock/queries.py`, as `item_total` |
| `admin/labels.py` | `labels/routes.py` |
| `admin/length_checks.py` | `stock/length_checks_routes.py` |
| `admin/locations.py` | `places/routes.py`; its volunteers' names: `volunteers/queries.py`, as `volunteer_names` |
| `admin/over_recorded.py` | `stock/over_recorded_routes.py` |
| `admin/reading_rules.py` | `catalogue/reading_rules_routes.py` |
| `admin/settings.py` | `site_settings/routes.py` |
| `admin/stock.py` | `stock/stock_routes.py` |
| `admin/used_up.py` | `stock/used_up_routes.py` |
| `admin/volunteers.py` | `volunteers/routes.py` |
| `admins.py` | `admins/admins_command.py` |
| `admins/accounts.py` | itself, but for `qr_svg`: `web/qr_codes.py`; `name_up_to`: `web/forms.py`; `new_totp_key`, `is_totp_key`, `totp_link`, `grouped`, `key_for_typing`, `accepted_step`, `ISSUER`, `TOTP_CODE`, `TOTP_INTERVAL`, with `_totp_code` as `totp_code`: `admins/authenticator_totp.py`; `_opened` as `open_key`, `unreadable_authenticators`, `reseal_authenticators`: `admins/sealed_totp_keys.py`; `CURRENT_TOTP`: `models/admins.py` |
| `admins/totp_keys.py` | `admins/sealed_totp_keys.py` |
| `admins/totp_keys_command.py` | `admins/sealed_totp_keys_command.py` |
| `catalogue.py` | `scan/catalogue_api.py`; the reply schemas: `scan/catalogue_schemas.py`; its queries: `scan/queries.py` |
| `catalogue/command.py` | `catalogue/unit_readings_command.py` |
| `catalogue/names.py` | `catalogue/name_keys.py` |
| `core/command.py` | `core/operator_commands.py` |
| `core/db.py` | `Base`, the pools, `Database`, sessions, the actor, `ping`, `exists_where`, `by_name`, `hold_until_commit`, `release_hold`, `run_outside_transaction`, `record_last_seen`: `core/db_sessions.py`; `locked`, `get_locked`, `settings_row`, `Seen`, `unchanged`, `lock_catalogue`, the lock guard, `_next_version`, `require_current`, `locked_row`, `relock`: `core/db_locking.py`; `protection`, `Lock`, `Flag`, `Action`, `flagged`, `Write`, `changed_columns`, `flushed_id`, `flush_writes`, with `_table` as `table_of`: `core/db_protection.py`; `PoolTimeout`, `NoSession`, `RuleBroken`, `Gone`, `enforce`, `attempt`, `refusal`, `unique`, `describe_error`, the SQLSTATEs, `UNAVAILABLE`, `install`: `core/db_errors.py` |
| `core/db_sessions.py` | itself, but for `Base` and its naming convention: `core/db_base.py` |
| `core/mail.py` | itself, with `Message`, `Kind`, `Told`, `Mailer`, `SmtpMailer`, `get_mailer`, `Notifier`, `Notify`, `deliver`, `sent`, `TIMEOUT_SECONDS`; what each mail says (`branded`, the shared paragraphs, `TOTP_POLICY_WORDS`, the counts' plurals and a function per mail): `admins/mail_messages.py` |
| `dev_database.py` | `backend/devtools/database.py`; `seed` is one of its subcommands |
| `devices.py` | `devices/devices.py`; `register_device`: `devices/api.py`; the request and reply schemas: `devices/schemas.py`; what every route needing a device depends on: `devices/guards.py`; `REGISTER_PATH`: `devices/paths.py` |
| `devices/api.py` | `devices/registration_api.py` |
| `devices/command.py` | `devices/registration_codes_command.py` |
| `devices/routes.py` | `devices/devices_routes.py` |
| `devices/schemas.py` | `devices/registration_schemas.py`; `DeviceRefusedReply`: `devices/guards.py`; `RateLimitedReply`: `core/rate_limits.py` |
| `health.py` | `core/health.py`; its query: `core/db_sessions.py`, as `ping` |
| `labels/routes.py` | `labels/labels_routes.py` |
| `ledger.py` | `stock/ledger.py`, with `_each_once`, `_hold_forms` as `each_once`, `hold_forms`; `record`, with openings into open packages, the problems of a batch by line, the replay of a batch sent again, `BatchRefused`, `KeyReused`, `Recorded`, `retired_sides` and their metrics: `scan/batch.py`; `moment`, `expected`, `expected_forms`, `left_at`, `corrected_since`: `stock/moments.py`, with `_flows`, `_form_flows`, `_at_place` as `flows`, `form_flows`, `at_place`; `record_count`, `count_open_package`, `record_adjustment`, the rest of counts and adjustments and their metrics: `stock/counts.py`; the balance queries: `stock/balance.py`; `save_batch`: `scan/batch_api.py`; the batch request and reply schemas: `scan/batch_schemas.py`, but for `Line.entry`: `scan/batch.py`, as `entry_of` |
| `models.py` | `models/`: each table in its feature's module; the column types, `whole`, the columns and constraints most tables have, and `Versioned`: `models/base.py`; canonical names, name keys and search folding (`CanonicalName`, `KeyedName`, `Searchable`, `fold` and the rest): `models/names.py`; `_refold`: `models/catalogue.py`; `_reference`, `_one_of`, `_between`, `_unique_name`, `_unique_current_name`, `_name_key_check`: each without its `_` |
| `models/catalogue.py` | itself, with `reading_rules` as `reading_rules_held` |
| `models/names.py` | itself, with `canonical`, `CANONICAL_SIGNS`, `CanonicalName`, `KeyedName`, `unit_key`, `name_key_check`; `fold`, `folds`, `held`, `holds`, `in_ascii`, `in_ascii_once`, `fuzzy`, `Searchable`, `FOLDED_WITH`: `models/search_text.py` |
| `models/web.py` | `models/core.py` |
| `open_packages.py` | `stock/open_packages.py`; `tracks_opened`: `stock/ledger.py` |
| `openapi.py` | `backend/devtools/write_api_schema.py` |
| `page_telemetry.py` | `scan/page_telemetry.py`; `over_limit`: `web/browser.py` |
| `pages.py` | `web/pages.py`; `amount`, `printed_length`: `web/formatting.py`; `Badge`, `retired_holding`, `sections`: `web/navigation.py` |
| `places/routes.py` | `places/locations_routes.py` |
| `registration_codes.py` | `devices/command.py` |
| `resets.py` | `admins/password_link_routes.py` |
| `scan/bundle.py` | `web/frontend_bundle.py` |
| `scan/page_telemetry.py` | `scan/page_telemetry_api.py` |
| `scan_settings.py` | `site_settings/scan_settings.py`; its command: `site_settings/command.py` |
| `seed.py` | `backend/devtools/seed.py` |
| `sign_in.py` | the sign-in pages: `admins/sign_in_routes.py`; what every administrator page depends on: `admins/guards.py`; `reset_url`, as `password_url`: `admins/paths.py` |
| `site_settings/command.py` | `site_settings/scan_settings_command.py` |
| `site_settings/routes.py` | `site_settings/site_settings_routes.py` |
| `stacks.py` | `backend/devtools/stack.py`; its `stale` is `list-stale` |
| `stock/open_packages.py` | itself, the open packages' rows; `Forms`, `is_short_end`, `fewest_left_first`, `largest_first`, `PackageSize`, `split`, `forms_of`: `stock/package_forms.py` |
| `stock/over_recorded.py` | itself, with what changes a check: `raise_checks`, `seen`, `waiting`, `ends`, `places_of`, `mark_checked`, `close`, `correct`, `confirm_count`, `openings_waiting`, `counted`, `open_package_closed`, the metrics, `REASON`, `Settled`, `CHECKED_REASONS`, `WAITING`, `OPENED_INTO`, with `_correction_key` as `correction_key`; what the pages read and show: `Shown`, `OneCounted`, `BothRight`, `MovedWhole`, `Spot`, `WasSettled`, `within`, `times`, `amount_words` and the other words, `shown`, `how_many`, `settled`, `SETTLED`, `SETTLED_HOW`, `SETTLED_ORDER`, `TWO_ADJUSTMENTS`, `NO_ADJUSTMENT`, `FROM`, `TO`, `LEFT_COUNT`, `ARRIVED_COUNT`: `stock/over_recorded_queries.py` |
| `stock/over_recorded_queries.py` | itself, but for `times`: `web/formatting.py`, as "Needs your action" says it too |
| `stock/paths.py` | itself, with `RECORDED_MORE` and `RECORDED_MORE_SETTLED` as `OVER_RECORDED` and `OVER_RECORDED_SETTLED` |
| `templates/scan/page.html` | `templates/frontend_page.html` |
| `totp_keys.py` | `admins/sealed_totp_keys.py`; its command: `admins/sealed_totp_keys_command.py` |
| `unit_readings.py` | `catalogue/unit_readings.py`; its command: `catalogue/command.py` |
| `volunteers/routes.py` | `volunteers/volunteers_routes.py` |
| `web.py` | `web/browser.py` |
| `web/admin.py` | `web/admin_pages.py`; `SETTLED_VIEW`: `stock/over_recorded_routes.py`; `TICK_OPEN_PACKAGES`: `stock/forms.py` |
| `web/once.py` | `web/single_use_forms.py`, with `OnceKey` and `once_field` as `SingleUseKey` and `single_use_field`; `form_key`, `spent` as `is_spent`, and spending a key, as `spend`: `core/sent_forms.py` |

In `backend/src/inventory_tng/templates/`, these templates moved whole
into their feature's folder and kept their names:

| Folder | Old paths |
| --- | --- |
| `admins/` | `account.html`, `_activity.html`, `admin.html`, `admin_home.html`, `admin_reset.html`, `admins.html`, `authenticator_new.html`, `_code_field.html`, `confirm.html`, `forgot.html`, `link_made.html`, `_password_hint.html`, `recover.html`, `recovery_codes.html`, `reset.html`, `setup.html`, `sign_in.html`, `_totp_fields.html` |
| `catalogue/` | `categories.html`, `category.html`, `item.html`, `_item_name.html`, `items.html`, `reading_rule.html`, `reading_rules.html`, `reading_seed.html`, `_units_read.html` |
| `devices/` | `code.html`, `code_made.html`, `code_revoke.html`, `device.html`, `device_list.html`, `device_revoke.html`, `device_revoke_one.html`, `devices.html` |
| `labels/` | `label_revoke.html`, `labels.html`, `labels_print.html` |
| `places/` | `location.html`, `locations.html` |
| `scan/` | `page.html` |
| `site_settings/` | `settings.html` |
| `stock/` | `count.html`, `counts.html`, `_forms.html`, `length_checks.html`, `needs_counting.html`, `open_package_close.html`, `over_recorded.html`, `over_recorded_settled.html`, `reorder.html`, `_retired.html`, `stock.html`, `used_up.html`, `_views.html` |
| `volunteers/` | `volunteer.html`, `volunteer_merge.html`, `volunteers.html` |

On 2026-11-29, New York time, `admins/reset.html` became
`admins/password.html`, the page every password link opens
(inventory-tng-6i06).

In `frontend/src/`, these files moved whole, with their tests, and kept
their names:

| Folder | Old paths |
| --- | --- |
| `admin/` | `buttons.ts`, `combobox.ts`, `hints.ts`, `once.ts`, `retire.ts` |
| `register/` | `RegisterPage.tsx` |
| `scan/` | `camera.ts`, `cart.ts`, `decoder.ts`, `labels.ts`, `older.ts`, `OpenPackageCard.tsx`, `recorded.ts`, `Scanner.tsx`, `ScanPage.tsx` |
| `shared/` | `build.ts`, `Field.tsx`, `i18n.ts`, `mount.tsx`, `outbox.ts`, `quantity.ts`, `registration.ts`, `stored.ts`, `telemetry.ts` |
| `testing/` | `test-camera.ts`, `test-catalogue.ts`, `test-fetch.ts`, `test-saves.ts`, `test-scan-page.tsx`, `test-setup.ts`, `test-storage.ts`, each without its `test-` |

Parts of `cart.ts` and `ScanPage.tsx` were split out first:

| Old path | New path |
| --- | --- |
| `cart.test.ts`: its tests of search (`finding`) | `scan/search.test.ts` |
| `cart.ts`: `toBatch`, with `Batch`, the server's limits (`MAX_ID`, `MAX_AMOUNT`, `MAX_LINES`), `openings`, `packageLine`, `withOffered` and the problems it says (`AN_ITEM` to `TOO_MUCH_FOR_ONE`); `batchWords`, with its words (`ITEMS` to `SAID_LENGTHS`) | `scan/batch.ts` |
| `cart.ts`: `offered` and `offeredAt`, the cuts of open packages (`afterCut`, `cutOf`, `usedUpOf`), the batches not yet seen (`unseen`, `keysToAsk`, `MAX_KEYS_ASKED`) and the packages sealed (`sealedCounts`, `sealedKey`) | `scan/offered.ts` |
| `cart.ts`: `search` and `bares`, with the lookups worked out once per catalogue that search reads (`indexOf`, `Named`) | `scan/search.ts` |
| `ScanPage.tsx`: `CartForm`, with `Place`, `PlaceSides` and `CHECK_EVERY_MS` | `scan/CartForm.tsx` |
| `ScanPage.tsx`: `CartLine` | `scan/CartLine.tsx` |
| `ScanPage.tsx`: `Finder` | `scan/Finder.tsx` |
| `ScanPage.tsx`: `KIND_WORDS` | `scan/cart.ts` |
| `ScanPage.tsx`: `loadCatalogue` | `scan/catalogue.ts` |
| `ScanPage.tsx`: `NoteSaid`, `AlertWords`, `Counted`, `ConfirmDiscard`, `keyedByWords`, `RULED_LIST`, `CAUTION_BOX` | `scan/Notes.tsx` |
| `ScanPage.tsx`: `OlderList`, with the words it says of each (`olderSaid`, `olderKind`, `olderWhere`, `olderWhen`) and its telemetry (`heldIn`, `recordOlder`) | `scan/OlderList.tsx` |
| `ScanPage.tsx`: `OutboxList`, with `RecordedElsewhere`, `useOnline` and `AddDifference` | `scan/OutboxList.tsx` |

Later renamed or split:

| Old path | New path |
| --- | --- |
| `admin/once.ts` | `admin/single-use-forms.ts`, with `ONCE_FIELD` as `SINGLE_USE_FIELD` |
| `scan/label-codes.ts` | itself, with `readLabel` and `Scanned`; `placeSides`: `scan/cart.ts`; `Repeats`: `scan/repeated-reads.ts` |
| `scan/labels.ts` | `scan/label-codes.ts` |
| `scan/offered.ts` | itself, with `offered`, `offeredAt`, `isShortEnd`, `OpenPackage`, `Offered` and the cuts (`afterCut`, `cutOf`, `usedUpOf`, `Ending`, `Taken`); `keysToAsk`, `MAX_KEYS_ASKED`, `unseen`, `sealedCounts`, `sealedKey`, `Pending`, `refusedAsCounted`: `scan/unseen-batches.ts` |
| `scan/older.ts` | `Older`, `Refused`, `readOlder`, `asSave`, `linesSaid`, `tidyOlder`, `compared`, `Now`, `Outcome`, `removeOlder`, `dropPart`, `Cut`, `nextWhole`, `olderId`, `OlderStore`, `NUMBERED`: `scan/older-builds.ts`; `toCart`, `Gaps`, `goesBackWhole`, `lineWords`, `withRetired`, `nameOf`, `inUnit`, `saidOfOpen` and their words (`LINES_LOST` to `NO_LONGER_IN_CATALOGUE`): `scan/older-to-cart.ts` |
| `scan/recorded.ts` | `scan/recorded-elsewhere.ts` |
| `shared/outbox.ts` | itself, the queue; `Said`, `Note`, `wordsOf`, `noteOf`, `recordedHeading`, `PROBLEMS`, `ProblemKind` and each note's words (`KEY_REUSED` to `ON_LINE`): `shared/outbox-notes.ts` |
| `shared/stored.ts` | `shared/local-storage.ts` |

In `frontend/browser-tests/`, these were renamed:

| Old path | New path |
| --- | --- |
| `codes.ts` | `registration-codes.ts` |
| `labels.ts` | `print-labels.ts` |
| `links.spec.ts` | `reset-links.spec.ts` |
| `older.spec.ts` | `older-builds.spec.ts` |
| `once.spec.ts` | `single-use-forms.spec.ts` |
| `own.ts` | `own-rows.ts` |
| `policy.spec.ts` | `content-security-policy.spec.ts` |
| `policy.ts` | `csp-violations.ts` |

In `backend/tests/`, these tests moved whole into the folders the
Amendment: names, below, gives them, and kept their names:

| Folder | Old paths |
| --- | --- |
| `across/` | `test_edit_forms.py`, `test_locking.py`, `test_names_shown.py`, `test_notices.py`, `test_query_counts.py`, `test_requests_at_once.py`, `test_retired_records.py`, `test_write_owners.py` |
| `admins/` | `test_break_glass.py`, `test_recover.py` |
| `catalogue/` | `test_accent_search.py`, `test_reading_rules.py`, `test_unit_readings.py`, `test_units.py` |
| `codebase/` | `test_artifact_links.py`, `test_compose_app.py`, `test_compose_task.py`, `test_contributing.py`, `test_dependencies.py`, `test_import_directions.py`, `test_podman_exec_oom.py`, `test_test_imports.py`, `test_webkit_container.py` |
| `core/` | `test_connections.py`, `test_database_role.py`, `test_health.py`, `test_history.py`, `test_local_env.py`, `test_local_time.py`, `test_log_redaction.py`, `test_logs.py`, `test_mail.py`, `test_masking.py`, `test_phrases.py`, `test_rate_limits.py`, `test_request_logging.py`, `test_settings.py`, `test_telemetry.py`, `test_trace_redaction.py` |
| `devices/` | `test_devices.py` |
| `devtools/` | `test_seed.py`, `test_suite_report.py` |
| `models/` | `test_fold_reference.py`, `test_migrations.py`, `test_models.py` |
| `scan/` | `test_batch_schema.py`, `test_page_builds.py` |
| `site_settings/` | `test_scan_settings.py` |
| `stock/` | `test_ledger.py`, `test_length_checks.py`, `test_over_recorded_closed.py`, `test_over_recorded_counted_ends.py`, `test_over_recorded_mark_checked.py`, `test_over_recorded_moved_whole.py`, `test_over_recorded_refused.py`, `test_over_recorded_reply.py`, `test_over_recorded_sealed_end.py`, `test_over_recorded_settled.py`, `test_package_forms_batches.py`, `test_package_forms_counts.py`, `test_package_forms_openings.py`, `test_package_forms_rules.py`, `test_package_forms_stock.py`, `test_package_forms_used_up.py` |
| `web/` | `test_error_pages.py`, `test_security_headers.py`, `test_single_use_forms.py` |

These were renamed, or split, as they moved:

| Old path | New path |
| --- | --- |
| `helpers/categories.py` | `helpers/suite_categories.py` |
| `helpers/pages.py` | `helpers/swept_pages.py` |
| `helpers/queries.py` | `helpers/query_counts.py` |
| `test_account.py` | `admins/test_account_routes.py` |
| `test_admin_admins.py` | `admins/test_admins_routes.py` |
| `test_admin_categories.py` | `catalogue/test_categories_routes.py` |
| `test_admin_counts.py` | `stock/test_counts_routes.py` |
| `test_admin_devices.py` | `devices/test_devices_routes.py` |
| `test_admin_home.py` | `admins/test_home_routes.py` |
| `test_admin_items_aliases.py` | `catalogue/test_items_routes_aliases.py` |
| `test_admin_items_editing.py` | `catalogue/test_items_routes_editing.py` |
| `test_admin_items_list.py` | `catalogue/test_items_routes_list.py` |
| `test_admin_items_packages.py` | `catalogue/test_items_routes_packages.py` |
| `test_admin_items_units.py` | `catalogue/test_items_routes_units.py` |
| `test_admin_labels.py` | `labels/test_labels_routes.py` |
| `test_admin_locations.py` | `places/test_locations_routes.py` |
| `test_admin_settings.py` | `site_settings/test_site_settings_routes.py` |
| `test_admin_stock.py` | `stock/test_stock_routes.py` |
| `test_admin_volunteers.py` | `volunteers/test_volunteers_routes.py` |
| `test_bundle.py` | `web/test_frontend_bundle.py` |
| `test_catalogue.py` | `scan/test_catalogue_api.py` |
| `test_catalogue_contexts.py` | `codebase/test_phrase_contexts.py` |
| `test_catalogue_rules.py` | `places/test_locations.py`, its locations' rules; `volunteers/test_volunteers.py`, its volunteer's |
| `test_categories.py` | `test_suite_categories.py` |
| `test_dev_database.py` | `devtools/test_database.py` |
| `test_devtools.py` | `devtools/test_main.py` |
| `test_list_control.py` | `web/test_listing.py` |
| `test_openapi.py` | `devtools/test_write_api_schema.py` |
| `test_page_telemetry.py` | `scan/test_page_telemetry_api.py` |
| `test_sign_in.py` | `admins/test_sign_in_routes.py` |
| `test_sign_in_models.py` | `models/test_admins.py` |
| `test_stacks.py` | `devtools/test_stack.py` |
| `test_totp_keys.py` | `admins/test_sealed_totp_keys.py`; the command's tests: `admins/test_sealed_totp_keys_command.py` |

Later renamed:

| Old path | New path |
| --- | --- |
| `admins/test_sign_in_routes.py` | itself; the test of a code's time window: `admins/test_authenticator_totp.py` |
| `core/test_connections.py` | `core/test_db_sessions.py` |
| `core/test_mail.py` | itself, its settings and sending; the words of the mails: `admins/test_mail_messages.py`; the password links: `admins/test_password_link_routes.py`; a notice of a recovery code used: `admins/test_sign_in_routes.py`; the notices of a password changed: `admins/test_account_routes.py` |
| `models/test_fold_reference.py` | `models/test_search_text_fold_reference.py` |

On 2026-11-24 (inventory-tng-da0t, the amendment below) the tests of the
app's package moved whole, keeping their names, into `inventory_tng/`:
each feature's folder, as `admins/` or `stock/`, and `test_main.py` and
`test_server.py`. The rest of the top of `backend/tests/` went to a home
named for what it is, and the helper that decides which tests need the
database was named for that:

| Old path | New path |
| --- | --- |
| `batch_schema.json` | `references/batch_schema.json` |
| `browser_database.py` | `helpers/browser_database.py`, run as `python -m helpers.browser_database` with pytest's `pythonpath` |
| `databases.py` | `helpers/databases.py`, imported as `helpers.databases` |
| `fold_reference.tsv` | `references/fold_reference.tsv` |
| `helpers/suite_categories.py` | `helpers/database_needs.py` |
| `measure_catalogue.py` | `measures/measure_catalogue.py` |
| `measure_labels.py` | `measures/measure_labels.py` |
| `test_markup.py` | `harness/test_markup.py` |
| `test_suite_categories.py` | `harness/test_database_needs.py` |
| `test_test_databases.py` | `harness/test_databases.py` |
| `ucum_codes.tsv` | `references/ucum_codes.tsv` |

On 2026-11-28 modules and their tests moved into the five sub-feature
packages the amendment below names. Paths are in
`backend/src/inventory_tng/`, or `backend/tests/inventory_tng/` for a
`test_` file. These kept their names:

| Folder | Old paths |
| --- | --- |
| `catalogue/units/` | `amount_rules.py`, `reading_rules.py`, `reading_rules_routes.py`, `units.py`, `test_amount_rules.py`, `test_reading_rules.py`, `test_units.py` |
| `core/db/` | `rule_names.py` |
| `stock/counts/` | `adjustment_reasons.py`, `counts.py`, `store_counts.py` |
| `stock/open_packages/` | `length_checks_routes.py`, `open_packages.py`, `over_recorded.py`, `over_recorded_queries.py`, `over_recorded_routes.py`, `used_up_routes.py`, `test_open_packages_unfollowing.py`, `test_over_recorded_closed.py`, `test_over_recorded_counted_ends.py`, `test_over_recorded_made_loose.py`, `test_over_recorded_mark_checked.py`, `test_over_recorded_moved_whole.py`, `test_over_recorded_refused.py`, `test_over_recorded_reply.py`, `test_over_recorded_sealed_end.py`, `test_over_recorded_settled.py`, `test_over_recorded_unit_changed.py`, `test_over_recorded_unit_recounted.py` |

These dropped the prefix the folder repeats, and kept the rest of their
names:

| Folder | Old paths |
| --- | --- |
| `catalogue/units/` | `unit_change_forms.py`, `unit_changes.py`, `unit_conversion.py`, `unit_readings.py`, `unit_readings_command.py`, `unit_recount_routes.py`, `unit_recounts.py`, `test_unit_conversion.py`, `test_unit_readings.py`, `test_unit_recount_routes.py`, `test_unit_recounts.py`, each without its `unit_` |
| `core/db/` | `db_base.py`, `db_errors.py`, `db_locking.py`, `db_lookups.py`, `db_once_committed.py`, `db_protection.py`, `db_savepoints.py`, `db_sessions.py`, `test_db_errors.py`, `test_db_once_committed.py`, `test_db_sessions.py`, each without its `db_` |
| `core/metrics/` | `metrics_at_once.py`, without its `metrics_` |
| `stock/counts/` | `count_areas_leaving.py`, `count_arrivals.py`, `count_asked_for.py`, `count_forms.py`, `count_gone_areas.py`, `count_groups.py`, `count_refusals.py`, `count_units_shown.py`, `test_count_areas_leaving.py`, `test_count_arrivals.py`, `test_count_forms.py`, each without its `count_` |
| `stock/open_packages/` | `package_forms.py`, `test_package_forms_batches.py`, `test_package_forms_counts.py`, `test_package_forms_openings.py`, `test_package_forms_rules.py`, `test_package_forms_stock.py`, `test_package_forms_used_up.py`, each without its `package_`; `open_packages_listing.py`, without its `open_packages_` |

These were renamed:

| Old path | New path |
| --- | --- |
| `core/database_role.py` | `core/db/role.py` |
| `core/test_database_role.py` | `core/db/test_role.py` |
| `core/test_write_metrics.py` | `core/metrics/test_writes.py` |
| `core/write_metrics.py` | `core/metrics/writes.py` |
| `stock/count_routes.py` | `stock/counts/place_routes.py` |
| `stock/counts_routes.py` | `stock/counts/adjustments_routes.py` |
| `stock/test_count_routes.py`, and its aspects (`_areas`, `_box_units`, `_decimal_separator`, `_moved_to`, `_moved_to_held`, `_retired_areas`, `_sent_again`) | `stock/counts/test_place_routes.py`, with the same aspects |
| `stock/test_counts_routes.py` | `stock/counts/test_adjustments_routes.py` |
| `stock/test_length_checks.py` | `stock/open_packages/test_length_checks_routes.py` |

On 2026-12-04, New York time, the item page's drawing left
`catalogue/items_routes.py` for `catalogue/item_page.py`, the name field
the item page and the items list share for `catalogue/item_name_field.py`,
and the notice of open packages made loose for `catalogue/loose_notice.py`
(inventory-tng-9z7t). Two tests that only draw the page were renamed:

| Old path | New path |
| --- | --- |
| `catalogue/test_items_routes_labels_revoked.py` | `catalogue/test_item_page_labels_revoked.py` |
| `catalogue/test_items_routes_open_packages.py` | `catalogue/test_item_page_open_packages.py` |

Later on 2026-12-04 more of what was not routing left
`catalogue/items_routes.py` (inventory-tng-dxpg):

- the items list's drawing (`_listed`, `Listed`, and `_list_page` as
  `list_page`) for `catalogue/items_list_page.py`;
- `deciding` and `decided`, which keep a form's answers as reading rules,
  for `catalogue/answered_reading_rules.py`, not `catalogue/forms.py`:
  they write, log and take `admins/guards.py`'s `SignedIn`, which forms
  may not;
- `short_end_to_set`, which both routes modules call, for
  `catalogue/item_page.py`, and `package_of_item`, which it and
  `catalogue/package_routes.py` call, for `catalogue/queries.py`.

`catalogue/package_routes.py` still imports `TRACKING` and
`item_changed` from it.

On 2026-12-08 the other lists' drawing left their routes modules the same
way, each `_list_page`, `_counts_page`, `_checks_page` or `_page` as
`list_page`, with the definitions it reads; the routes modules import back
those they use too (inventory-tng-tgky):

| Routes module | Its list's page |
| --- | --- |
| `catalogue/categories_routes.py` | `catalogue/categories_list_page.py`, with `SORTING` |
| `devices/devices_routes.py` | `devices/codes_list_page.py`, with `CODE_SORTING`, `CODE_STATES` and `STATE_WORDS`; a code's page uses `STATE_WORDS` too. `State` and `state`, a code's state, went to `devices/devices.py` beside `has_left` |
| `volunteers/volunteers_routes.py` | `volunteers/volunteers_list_page.py`, with `BRING_THEM_BACK`, `HOLDS`, `SORTING`, `HOLDING`, `SEARCHED`, `_listed` and `Listed` |
| `places/locations_routes.py` | `places/locations_list_page.py`, with `Place`, `_tree`, and `_parents` as `parents`, which a location's page uses too |
| `admins/admins_routes.py` | `admins/admins_list_page.py`, with `SORTING` |
| `stock/counts/adjustments_routes.py` | `stock/counts/counts_list_page.py`, with `TITLE` (was `COUNTS_TITLE`), `_places`, `COUNT_KIND`, `SORTING`, `_recent`, and `_view` behind a new `Viewed` |
| `stock/open_packages/length_checks_routes.py` | `stock/open_packages/length_checks_list_page.py`, with `RECENT`, `CUT_KINDS`, `Cut`, `Checked`, `recent_cuts` and `SORTING` |
| `stock/open_packages/over_recorded_routes.py` | `stock/open_packages/over_recorded_list_page.py`, with `TITLE`, `SETTLED_VIEW`, `waiting_view`, and `_views` as `views`, which the settled list uses too |

## Amendment: names (2026-11-18)

> Its examples give the paths of 2026-11-18. The
> [sub-feature amendment](#amendment-sub-feature-packages-2026-11-27)
> (2026-11-27) moved several of those files, and the 2026-11-28 tables at
> the end of [Consequences](#consequences) give each one's new home.

Ali decided on 2026-11-18 how files, modules and tests are named
(inventory-tng-u3fp), so that a name says what its file holds and can be
searched for (AGENTS.md rule 12).

- **A file serving one page, endpoint or command is named for it**, even
  when it is its feature's only one: `<page>_routes.py`, `<thing>_api.py`,
  `<thing>_schemas.py` and `<command>_command.py`, the last for its
  command's name (`registration-codes` is `registration_codes_command.py`).
  A name may repeat its folder, as `devices/devices_routes.py`. The name
  can then be searched for, stays the same when a second file of its role
  arrives, and needs no alias where `app.py` or `manage.py` imports it.
- **A feature's role files keep their names**: `queries.py`, `forms.py`,
  `paths.py` and `guards.py`, one of each per feature. Callers import
  names from them (`from inventory_tng.stock.queries import item_total`),
  never the module under an alias such as `stock_queries`. Queries about
  one thing that need a file of their own are named for it,
  `<thing>_queries.py`, beside the feature's `queries.py` and held to its
  import rules, as `stock/over_recorded_queries.py`
  (inventory-tng-u3fp.10). So too a form's reading, `<thing>_forms.py`,
  beside `forms.py`, as `stock/count_forms.py` (inventory-tng-umob).
- **`models/<feature>.py` keeps its name.** Callers import a model's
  names, never the module, so it never meets its feature's package of the
  same name under aliases. A function in it is named so it cannot be read
  as one of the feature's modules.
- **Backend tests mirror the source tree**: a test of one module is
  `test_<module>.py`, or `test_<module>_<aspect>.py`, in the folder of
  the module's package, and a test about one feature sits in that
  feature's folder. pytest runs in its importlib import mode. Helpers stay
  importable as `helpers` through `pythonpath`, and are never named
  `test_*`, which pytest would collect. Two folders hold tests no package
  owns: `tests/across/`, properties of the whole running app, such as
  requests at once, locking and the page sweeps; and `tests/codebase/`,
  rules about the code, read from its files without running the app, such
  as the import directions. Every folder under `backend/tests/` that names
  no source package, such as these two and `helpers/`, holds a short
  `README.md` saying what it holds, and a test checks it. CONTRIBUTING.md
  says only that the tests mirror the source tree and that such a folder
  has its README; it never lists the folders, which would drift.
- **In the frontend**, components are PascalCase, named for the
  component; other modules are kebab-case, named for what they hold, as
  `testing/scan-page.tsx`. Tests sit beside them, as `<module>.test.ts` or
  `<Component>.<aspect>.test.tsx`, and a module's tests too many for one
  file as `<module>.<aspect>.test.ts` (Amendment, 2026-11-20,
  inventory-tng-vtda.13).

We rejected prefixing the role files with their feature
(`stock/stock_queries.py`) and suffixing the models' modules
(`models/catalogue_tables.py`): there is one of each per feature, and the
clashes came from importing modules, not from their names. We rejected
flat test names after the module tested, as Ali pointed out that importlib
mode, which lets the tests mirror the tree, is pytest's recommendation for
new projects.

## Amendment: each package mirrored from its own folder (2026-11-24)

Ali decided on 2026-11-24 (inventory-tng-da0t) that the backend's tests
mirror each package they test from a folder named for it. Until then the
contents of `src/inventory_tng/` were mirrored straight under
`backend/tests/`, beside `tests/devtools/`, which mirrors a separate
package, and beside folders that name no package, so a folder's name did
not say which package it mirrored, and an app package named `helpers`
would have clashed.

- **`tests/inventory_tng/` mirrors `src/inventory_tng/` exactly**, its
  top-level modules included, and **`tests/devtools/` mirrors
  `backend/devtools/`**. Every folder in them is a package of the source.
  The names of the test files keep the rule above.
- **Every other folder** names no package and holds a `README.md` saying
  what it holds, as `across/`, `codebase/` and `helpers/` did.
- **`conftest.py` alone sits loose at the top**, as pytest applies it to
  the tests beneath it, every folder's.
  `tests/codebase/test_test_layout.py` checks all three.
- **What sat loose at the top** went where its kind is, so its folder
  says what it is:
  - the test databases (`databases.py`) and the browser tests' server
    (`browser_database.py`) are code the tests share, so `helpers/`;
  - the reference files the tests compare against, written by a helper
    or by hand, are data, so `references/`;
  - the measurements, which pytest collects only when a `measure-*` task
    names one, are not tests, so `measures/`;
  - the tests of the test harness, the helpers in `helpers/` and
    `conftest.py`, test no source package, so `harness/`, its files
    named for what they test: `test_databases.py` the databases and
    `test_database_needs.py` the rules `conftest.py` uses to decide
    whether a test needs the database, in `helpers/database_needs.py`,
    as Ali renamed `helpers/suite_categories.py` on 2026-11-24.
    `test_markup.py` was named among the top-level modules' tests, but it
    tests `helpers/markup.py`, and no `inventory_tng/markup.py` exists,
    so it went to `harness/` with the others. Ali named the folder
    `harness/` on 2026-11-24, as "suite" is ambiguous; we rejected
    `helper_tests/`, which the `conftest.py` test does not fit, and
    `test_harness/`, which reads as a pytest module.

We rejected keeping the loose files at the top, which tells a reader
nothing of what they are, and putting the references and measurements in
`helpers/`, which holds code the tests import.

## Amendment: sub-feature packages (2026-11-27)

Ali decided on 2026-11-27 (inventory-tng-yh9u) that a large feature may
hold packages of its own. `stock/` (33 files), `catalogue/` (21) and
`core/` (31) had grown flat, with prefixes standing in for folders, such
as nine `count_` files in `stock/` and eight `db_` files in `core/`.

- **A feature may hold sub-feature packages**, one per subject, each
  with a feature's role files: routes, forms, queries and rules modules.
- **`core/` may hold packages by subject** in the same way, of plumbing
  only.
- **The first five** are `core/db/` (inventory-tng-qf10),
  `stock/counts/` (inventory-tng-6ztj), `stock/open_packages/`
  (inventory-tng-1gk0), `catalogue/units/` (inventory-tng-tuoy) and
  `core/metrics/` (inventory-tng-utah; Ali, 2026-11-28).
  They keep their feature's `paths.py` and folder under `templates/`.
- **Names drop the prefix the folder repeats**: `stock/counts/forms.py`,
  not `stock/counts/count_forms.py`, and `core/db/sessions.py`, not
  `core/db/db_sessions.py`.
- **Other names are kept**: one named only for the subject, as
  `stock/counts/counts.py`, and one the folder does not repeat, as
  `stock/open_packages/over_recorded.py`.
- **A file serving one page, endpoint or command is still named for
  it**, as `stock/counts/place_routes.py`.
- **More than one `forms.py` in a feature**, one in the feature and one
  in each sub-feature that needs it, is accepted, as `stock/forms.py`,
  `stock/counts/forms.py` and `stock/open_packages/forms.py`.
- **When to split is a judgement under AGENTS.md rule 12**, not a check:
  a subject with its own pages, rules and tests, often shown by several
  files sharing a prefix.
- **A sub-feature is part of its feature for the import rules**: the two
  may import each other both ways, but a runtime import cycle is refused
  (Ali, 2026-11-28).
  `test_import_directions.py` refuses one among any of the app's modules,
  counting imports inside functions and those a package's `__init__.py`
  makes, but not those under `if TYPE_CHECKING:` (inventory-tng-hqff).

Ali chose this over holding a sub-feature apart as a feature is, which
would save rerouting its imports if it were later promoted to a feature.
FastAPI's "Bigger Applications" page is a tutorial with one example tree,
not a layout rule. Guides for apps with many domains package by feature
and nest sub-features once a feature grows: Netflix's Dispatch nests
`incident/severity/` inside `incident/`, and Martin Fowler and Philipp
Hauer describe the same. We rejected folders by feature and then by kind
(`stock/rules/`, `stock/routes/` and so on): they would have left 20 of
`stock/`'s 33 files in one rules folder and split each subject across
five folders.

## Amendment: layout held by review (2026-12-02)

Decided by Ali on 2026-12-02, New York time (inventory-tng-mg0t): the
tests that checked how the code is laid out are removed, as they held
how the code is written, not what it does. They checked which way
imports go, which feature uses a folder of `templates/`, and how
`backend/tests/` is laid out (`test_test_layout.py`, `test_test_imports.py`).
These rules stand, held by review.
Two checks that guard what runs stay, in
`backend/tests/codebase/test_app_imports.py` (once
`test_import_directions.py`): no runtime import cycle, and nothing of the
app importing `backend/devtools/`, which no image ships.

## Amendment: tooling tests (2026-12-04)

As Ali decided on 2026-12-02 (inventory-tng-mg0t),
`backend/tests/codebase/` became `backend/tests/tooling/`, and its
`test_contributing.py`, which by then only checked that each `mise run`
in the docs names a task, became `test_mise_run_names_a_task.py`
(inventory-tng-wvqt).
