"""Every `mise run` the docs give names a real task, so a renamed task's
old name does not linger where people read it (AGENTS.md rule 10)."""

import os
import re
import tomllib
from pathlib import Path
from typing import Final

import pytest

from inventory_tng.core.local_env import CLONE

pytestmark = pytest.mark.clone

TASK_SCRIPTS: Final = CLONE / "mise-tasks"
# A task named as a command, in a doc, a comment or a script.
RUN: Final = re.compile(r"\bmise run ([a-z][a-z0-9-]*)")
# Decision records keep the history, which may name a task since renamed.
DECISIONS: Final = CLONE / "docs" / "decisions"


def tasks() -> set[str]:
    """mise.toml's tasks and the task scripts mise runs."""
    scripts = {
        script.name
        for script in TASK_SCRIPTS.iterdir()
        if script.is_file() and os.access(script, os.X_OK)
    }
    return set(tomllib.loads((CLONE / "mise.toml").read_text())["tasks"]) | scripts


def test_every_mise_run_names_a_task(clone_files: dict[Path, str]) -> None:
    known = tasks()
    unknown = {
        str(path.relative_to(CLONE)): names
        for path, text in clone_files.items()
        if not path.is_relative_to(DECISIONS)
        and (names := set(RUN.findall(text)) - known)
    }
    assert unknown == {}
