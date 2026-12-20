"""Prompt versioning tests - pin the PromptStore contract.

The store is global (not tenant-scoped), immutable per version, with one active
version per name. Every write creates a new version; activating deactivates
others.
"""

from __future__ import annotations

import pytest

from nexus.domain.value_objects.system_prompt import SystemPrompt
from nexus.infrastructure.adapters.persistence.inmemory_prompt_store import (
    InMemoryPromptStore,
)


@pytest.fixture
def store() -> InMemoryPromptStore:
    return InMemoryPromptStore()


async def test_create_and_get_active(store: InMemoryPromptStore) -> None:
    p1 = await store.create("react", "v1 content", activate=True)
    assert p1.version == 1
    assert p1.active is True

    active = await store.get_active("react")
    assert active is not None
    assert active.version == 1
    assert active.content == "v1 content"


async def test_create_new_version_deactivates_old(store: InMemoryPromptStore) -> None:
    await store.create("react", "v1", activate=True)
    p2 = await store.create("react", "v2", activate=True)

    assert p2.version == 2
    assert p2.active is True

    active = await store.get_active("react")
    assert active is not None
    assert active.version == 2
    assert active.content == "v2"

    # v1 is still retrievable but not active
    v1 = await store.get("react", 1)
    assert v1 is not None
    assert v1.active is False


async def test_get_unknown_returns_none(store: InMemoryPromptStore) -> None:
    assert await store.get_active("nonexistent") is None
    assert await store.get("nonexistent", 1) is None


async def test_activate_existing_version(store: InMemoryPromptStore) -> None:
    await store.create("react", "v1", activate=True)
    await store.create("react", "v2", activate=False)

    activated = await store.activate("react", 1)
    assert activated is not None
    assert activated.version == 1
    assert activated.active is True

    active = await store.get_active("react")
    assert active is not None
    assert active.version == 1


async def test_activate_unknown_returns_none(store: InMemoryPromptStore) -> None:
    assert await store.activate("react", 99) is None


async def test_list_active_returns_one_per_name(store: InMemoryPromptStore) -> None:
    await store.create("react", "react v1", activate=True)
    await store.create("summary", "summary v1", activate=True)

    active = await store.list_active()
    names = {p.name for p in active}
    assert names == {"react", "summary"}


async def test_list_versions_ascending(store: InMemoryPromptStore) -> None:
    await store.create("react", "v1", activate=True)
    await store.create("react", "v2", activate=False)
    await store.create("react", "v3", activate=False)

    versions = await store.list_versions("react")
    assert [p.version for p in versions] == [1, 2, 3]


async def test_seed_installs_and_activates() -> None:
    store = InMemoryPromptStore()
    prompt = store.seed("react-system", "seeded content")

    assert prompt.version == 1
    assert prompt.active is True
    assert prompt.content == "seeded content"

    active = await store.get_active("react-system")
    assert active is not None
    assert active.content == "seeded content"


async def test_seed_overwrites_when_name_exists() -> None:
    store = InMemoryPromptStore()
    await store.create("react", "v1", activate=True)
    prompt = store.seed("react", "seeded v2")

    assert prompt.version == 2
    assert prompt.active is True
    active = await store.get_active("react")
    assert active is not None
    assert active.content == "seeded v2"


# --------------------------------------------------------------------------- #
#  SystemPrompt value object
# --------------------------------------------------------------------------- #


def test_systemprompt_prefix_key() -> None:
    sp = SystemPrompt(name="react", content="hello", version=1, active=True)
    key1 = sp.prefix_key(thinking=False)
    key2 = sp.prefix_key(thinking=True)
    key3 = sp.prefix_key(thinking=False)

    assert key1 == key3  # same inputs -> same key
    assert key1 != key2  # thinking changes the key
