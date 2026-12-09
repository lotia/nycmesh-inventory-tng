"""backend/Containerfile builds with the tools development and CI run: node
and uv at mise.toml's versions, and Python at backend/.python-version's
release, which uv installs (inventory-tng-8t5g). mise upgrade --bump moves
only mise.toml, so these fail until the Containerfile is moved with it, as
mise run update-tools does (CONTRIBUTING.md, Dependency updates)."""

import re
import tomllib

import pytest

from inventory_tng.core.local_env import CLONE

pytestmark = pytest.mark.clone


def _pins() -> dict[str, str]:
    return tomllib.loads((CLONE / "mise.toml").read_text())["tools"]


def _instructions() -> list[str]:
    """The Containerfile's instructions, one a line, without comments, with
    continued lines joined and runs of spaces made one."""
    text = (CLONE / "backend" / "Containerfile").read_text()
    lines = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
    joined = "\n".join(lines).replace("\\\n", " ")
    return [" ".join(line.split()) for line in joined.splitlines() if line.strip()]


def _images() -> list[str]:
    """Every image the build starts from or copies from."""
    images = []
    for instruction in _instructions():
        images += re.findall(r"^FROM (?:--\S+ )*(\S+)", instruction)
        images += re.findall(r"--from=(\S+/\S+)", instruction)
    return images


def _versions(name: str) -> list[str]:
    """The version in the tag of each image named `name`: the tag up to its
    first hyphen, so node:26.14.0-trixie-slim gives 26.14.0."""
    return [
        image.rpartition(":")[2].split("-")[0]
        for image in _images()
        if image.rpartition(":")[0].endswith(f"/{name}")
    ]


@pytest.mark.parametrize(("tool", "image"), [("node", "node"), ("uv", "astral-sh/uv")])
def test_the_image_tag_is_mise_tomls_version(tool: str, image: str) -> None:
    pinned = _pins()[tool]
    named = _versions(image)
    assert named == [pinned], (
        f"backend/Containerfile uses {tool} {named}, mise.toml pins {pinned}: "
        f"move the {tool} image's tag to mise.toml's version"
    )


# Python comes only from uv, which installs the release .python-version pins.
_MOVE = "pin the release in backend/.python-version (uv python pin) instead"


def test_no_image_brings_python() -> None:
    with_python = [image for image in _images() if "python" in image]
    assert not with_python, (
        f"backend/Containerfile builds on {with_python}: start from Debian, and {_MOVE}"
    )


def test_python_version_is_copied() -> None:
    assert any(
        re.match(r"COPY (?:--\S+ )*backend/\.python-version ", instruction)
        for instruction in _instructions()
    ), (
        "backend/Containerfile does not copy backend/.python-version, which "
        "uv python install reads: copy it before that step"
    )


def test_uv_python_install_names_no_version() -> None:
    # What follows each install's flags: a version, if it names one.
    installs = [
        named
        for instruction in _instructions()
        for named in re.findall(r"uv python install(?: --?[\w-]+)*(.*)", instruction)
    ]
    assert installs, f"backend/Containerfile never runs uv python install: {_MOVE}"
    versions = [named.strip() for named in installs if re.match(r" [^&|;]*\d", named)]
    assert not versions, f"backend/Containerfile installs Python {versions}: {_MOVE}"


def test_nothing_chooses_another_python() -> None:
    """UV_PYTHON, or a uv command's --python, would choose a Python over
    .python-version's."""
    overrides = [
        setting or flag
        for instruction in _instructions()
        for setting, flag in re.findall(
            r"(\bUV_PYTHON[= ]\S*)|\buv\b[^&|;]* ((?:--python|-p)[= ]\S+)",
            instruction,
        )
    ]
    assert not overrides, f"backend/Containerfile names Python {overrides}: {_MOVE}"
