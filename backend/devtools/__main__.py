"""The developer's commands (CONTRIBUTING.md; docs/decisions/0023), run
from backend/, or with it on PYTHONPATH, as the task scripts do:

    python -m devtools                  # every command, a line on each
    python -m devtools <command> --help

Dispatched as the operator's commands are (inventory_tng.core.entry_point).
"""

import sys
from collections.abc import Sequence
from typing import Final

from inventory_tng.core.entry_point import Commands, dispatch

PROG: Final = "python -m devtools"
COMMANDS: Final[Commands] = {
    "database": (
        "devtools.database",
        "make, seed or drop this checkout's development database",
    ),
    "lan-address": (
        "devtools.lan_address",
        "print this machine's address on its local network",
    ),
    "setting": (
        "devtools.setting",
        "print a setting as the backend reads it",
    ),
    "stack": (
        "devtools.stack",
        "this checkout's compose stack: its .env, its ports, stale stacks",
    ),
    "measure-tests": (
        "devtools.suite_report",
        "measure the test suites: times, coverage, what each test adds",
    ),
    "write-amount-rules": (
        "devtools.write_amount_rules",
        "write frontend/src/amount-rules.json, the scan page's unit rules",
    ),
    "write-api-schema": (
        "devtools.write_api_schema",
        "write frontend/src/api/generated/openapi.json, the API's schema",
    ),
    "write-unit-table": (
        "devtools.write_unit_table",
        "write frontend/src/units.json, the scan page's unit table",
    ),
}


def main(argv: Sequence[str]) -> int:
    return dispatch(
        argv,
        prog=PROG,
        description="The developer's commands (CONTRIBUTING.md).",
        commands=COMMANDS,
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
