# 0026 — Administrators work only in the browser

**Status:** accepted · 2026-11-01, New York time

## Context

Administrators change the catalogue, locations and volunteers (0004), and
manage each other's accounts (0012). That they work only in the browser
shaped 0012 and 0018, but was written down only as part of those records'
context.

## Decision

- **Every administrator task is a page in the browser** (Ali, 2026-11-01,
  New York time).
- **Administrators have no shell, server or code access.**
- **A command may exist for the operator who runs the server**, never as
  the way an administrator works (0018).

## Consequences

- A new administrator feature is not done until it has its page.
- Docs never say that an administrator runs a command; a command in the
  docs is for the operator.
