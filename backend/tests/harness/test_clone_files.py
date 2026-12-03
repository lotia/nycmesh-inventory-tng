"""tests/helpers/clone_files.py reads the clone's own text files, and only
those: tests built on it read neither tools' output nor secrets nor another
checkout."""

import os
from pathlib import Path

import pytest

from inventory_tng.core.local_env import CLONE

from helpers.clone_files import text_files

pytestmark = [pytest.mark.helper, pytest.mark.clone]


def test_a_file_gone_before_it_is_read_is_skipped(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """As another test process's coverage data is, in a parallel run."""
    (tmp_path / "kept.md").write_text("text")
    walked = [(str(tmp_path), [], ["kept.md", "gone"])]
    monkeypatch.setattr(os, "walk", lambda _: iter(walked))
    assert text_files() == {tmp_path / "kept.md": "text"}


def test_what_a_gitignore_leaves_out_is_not_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tools' output, such as pytest's cache, which holds test ids with
    whatever the tests are given; secrets, such as .env; and other
    checkouts, such as one an agent works apart in, which may hold anything:
    by every .gitignore in the clone, the root's and those below it."""
    top = [".git", ".local", "backend", "frontend"]
    backend = [".pytest_cache", "src"]
    frontend = ["coverage", "node_modules", "test-results", "src"]
    claude = ["worktrees", "skills"]
    beads = ["dolt", "backup"]
    walked = [
        (str(CLONE), top, [".env", "README.md"]),
        (str(CLONE / "backend"), backend, []),
        (str(CLONE / "frontend"), frontend, []),
        (str(CLONE / ".claude"), claude, []),
        (str(CLONE / ".beads"), beads, ["dolt-server.pid", "config.yaml"]),
    ]
    monkeypatch.setattr(os, "walk", lambda _: iter(walked))
    assert list(text_files()) == [CLONE / "README.md", CLONE / ".beads/config.yaml"]
    assert top == ["backend", "frontend"]
    assert (backend, frontend, claude, beads) == (["src"], ["src"], ["skills"], [])
