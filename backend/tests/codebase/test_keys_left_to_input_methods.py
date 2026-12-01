"""A text box's own key handler leaves an input method's keys to it: the
arrows that choose a candidate and the Enter that commits it, while someone
composes Japanese or Chinese (inventory-tng-vami). Every key handler in the
frontend asks frontend/src/shared/composing.ts, which knows each browser's
signs of composing, and no other module reads those signs itself.

Read from the source, as a handler's early return cannot be seen on a
rendered page for every key."""

import re
from pathlib import Path
from typing import Final

import pytest

from inventory_tng.core.local_env import CLONE

from helpers.clone_files import holding

pytestmark = pytest.mark.clone

SOURCE: Final = CLONE / "frontend/src"
COMPOSING: Final = "frontend/src/shared/composing.ts"
# A key handler: a listener for a key event, or a property or JSX prop
# for one, capturing or not.
HANDLES_KEYS: Final = re.compile(
    r"[\"'`](?:keydown|keyup|keypress)[\"'`]"
    r"|\bon[Kk]ey(?:[Dd]own|[Uu]p|[Pp]ress)(?:Capture)?\b"
)
# A call of the shared check.
ASKS: Final = re.compile(r"\bcomposing\(")
# A sign of composing read directly: a bare 229 may be anything else.
READS_SIGNS: Final = re.compile(
    r"\bisComposing\b|\bkeyCode\b|\bwhich\s*[!=]==?\s*229\b"
)


def _sources(clone_files: dict[Path, str]) -> dict[Path, str]:
    """The frontend's own modules: no tests."""
    return {
        path: text
        for path, text in clone_files.items()
        if path.is_relative_to(SOURCE)
        and path.suffix in {".ts", ".tsx"}
        and ".test." not in path.name
        and "testing" not in path.parts
    }


def test_each_key_handler_asks_whether_text_is_being_composed(
    clone_files: dict[Path, str],
) -> None:
    # A module asks at least once for each handler it has.
    missing = sorted(
        path.relative_to(SOURCE).as_posix()
        for path, text in _sources(clone_files).items()
        if len(HANDLES_KEYS.findall(text)) > len(ASKS.findall(text))
    )
    assert missing == [], (
        "return early from a key handler while composing(event)"
        " (frontend/src/shared/composing.ts)"
    )


def test_only_composing_reads_the_signs_of_composing(
    clone_files: dict[Path, str],
) -> None:
    assert holding(_sources(clone_files), READS_SIGNS) == [COMPOSING], (
        f"call composing(event) ({COMPOSING})"
    )


@pytest.mark.parametrize(
    "text",
    [
        'input.addEventListener("keydown", (event) => {',
        "box.addEventListener('keyup', on);",
        "onKeyDown={(event) => {",
        "onKeyPress={press}",
        "box.addEventListener(`keydown`, on);",
        "box.onkeydown = (event) => {",
        "onKeyDownCapture={(event) => {",
    ],
)
def test_each_key_handler_is_found(text: str) -> None:
    assert HANDLES_KEYS.search(text)


@pytest.mark.parametrize(
    "text",
    ["if (event.isComposing) return;", "event.keyCode === 229", "e.which == 229"],
)
def test_each_sign_is_found(text: str) -> None:
    assert READS_SIGNS.search(text)


@pytest.mark.parametrize("text", ["const WIDTH = 229;", "rgb(229, 229, 229)"])
def test_another_229_is_no_sign(text: str) -> None:
    assert not READS_SIGNS.search(text)
