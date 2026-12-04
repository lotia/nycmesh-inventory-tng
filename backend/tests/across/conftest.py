"""The pages the sweeps visit, in each state helpers.swept_states names,
read whole for the tests of what every page carries."""

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from helpers.swept_pages import built
from helpers.swept_states import Read, before_any_administrator, in_world, read_whole


@pytest.fixture(scope="session")
def swept_in_world(migrated_template: str) -> list[Read]:
    """The pages on the sweeps' world, rendered once a run: nothing reads
    them but to check them, and their world is dropped once they are."""
    with built(migrated_template, 0) as world:
        return read_whole(in_world(world))


@pytest.fixture
def swept(
    swept_in_world: list[Read], make_client: Callable[..., TestClient]
) -> list[Read]:
    """Every page in every state: those on the sweeps' world, and those of
    an app with no administrator yet."""
    return swept_in_world + read_whole(before_any_administrator(make_client))
