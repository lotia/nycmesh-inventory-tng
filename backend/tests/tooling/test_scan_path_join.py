"""The scan page joins a place's path as the server does."""

import pytest

from inventory_tng.core.local_env import CLONE
from inventory_tng.core.phrases import PATH_BETWEEN

pytestmark = pytest.mark.clone


def test_the_scan_page_joins_a_path_as_the_server_does() -> None:
    # Exact markup on purpose: the scan page's source, which a test of the
    # server cannot run.
    search = (CLONE / "frontend/src/scan/search.ts").read_text()
    assert f'.join("{PATH_BETWEEN}")' in search
