"""Tests for the curated knowledge seed.

The seed is what makes a fact the operator wrote down survive a restart: it
is re-loaded into the memory graph on every container start, so the first
question after a restart can already recall it.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.domain.entities.memory import MemoryType
from nexus.infrastructure.adapters.inmemory.concept_repository import (
    InMemoryConceptRepository,
)
from nexus.infrastructure.adapters.inmemory.memory_repository import (
    InMemoryMemoryRepository,
)
from nexus.infrastructure.adapters.persistence.knowledge_seed import KnowledgeSeedLoader

REPO_ROOT = Path(__file__).resolve().parents[2]
SHIPPED_SEED = REPO_ROOT / "config" / "knowledge" / "dav-school-jaddupur-teachers.json"


def _write_seed(directory: Path, payload: dict) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "facts.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


@pytest.fixture
def repos():
    return InMemoryMemoryRepository(), InMemoryConceptRepository()


# --------------------------------------------------------------------------- #
# Reading
# --------------------------------------------------------------------------- #


async def test_the_facts_are_stored_as_semantic_memories(repos, tmp_path):
    memory_repo, concept_repo = repos
    _write_seed(
        tmp_path,
        {
            "version": 1,
            "sets": [
                {
                    "id": "my-set",
                    "title": "My set",
                    "facts": [
                        {
                            "id": "fact-1",
                            "subject": "Ada Lovelace",
                            "role": "Mathematician",
                            "statement": "Ada Lovelace wrote the first algorithm.",
                            "concepts": ["ada lovelace", "algorithms"],
                        }
                    ],
                }
            ],
        },
    )

    loader = KnowledgeSeedLoader(tmp_path, memory_repo, concept_repo)
    stored = await loader.load()

    assert stored == 1
    memories = list(memory_repo.memories.values())
    assert len(memories) == 1
    memory = memories[0]
    assert memory.memory_type == MemoryType.SEMANTIC
    assert "Ada Lovelace wrote the first algorithm." in memory.content
    assert "Mathematician" in memory.content
    assert memory.metadata["seed_set"] == "my-set"
    assert memory.metadata["seed_fact"] == "fact-1"


async def test_the_facts_are_recallable_by_their_terms(repos, tmp_path):
    """The point of the seed: a question about the fact finds it."""
    memory_repo, concept_repo = repos
    _write_seed(
        tmp_path,
        {
            "sets": [
                {
                    "id": "my-set",
                    "facts": [
                        {
                            "id": "fact-1",
                            "subject": "Arvind Prajapati",
                            "role": "Physics teacher",
                            "statement": (
                                "Arvind Prajapati is the physics teacher at DAV School " "Jaddupur (Bhabua)."
                            ),
                        }
                    ],
                }
            ]
        },
    )

    loader = KnowledgeSeedLoader(tmp_path, memory_repo, concept_repo)
    await loader.load()

    found = await memory_repo.retrieve("who teaches physics at dav school?", limit=5)
    assert found
    assert "Arvind Prajapati" in found[0].content


async def test_a_missing_directory_is_not_an_error(repos, tmp_path):
    memory_repo, concept_repo = repos

    loader = KnowledgeSeedLoader(tmp_path / "does-not-exist", memory_repo, concept_repo)

    assert await loader.load() == 0


async def test_a_malformed_file_is_skipped_not_fatal(repos, tmp_path):
    """A broken knowledge file must never stop the brain from starting."""
    memory_repo, concept_repo = repos
    (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")
    _write_seed(
        tmp_path,
        {"sets": [{"id": "good", "facts": [{"id": "f1", "statement": "A fact."}]}]},
    )

    loader = KnowledgeSeedLoader(tmp_path, memory_repo, concept_repo)

    assert await loader.load() == 1


async def test_a_fact_without_a_statement_is_ignored(repos, tmp_path):
    memory_repo, concept_repo = repos
    _write_seed(
        tmp_path,
        {
            "sets": [
                {
                    "id": "my-set",
                    "facts": [
                        {"id": "no-statement"},
                        {"id": "good", "statement": "A fact."},
                    ],
                }
            ]
        },
    )

    loader = KnowledgeSeedLoader(tmp_path, memory_repo, concept_repo)

    assert await loader.load() == 1


# --------------------------------------------------------------------------- #
# Idempotency
# --------------------------------------------------------------------------- #


async def test_seeding_twice_does_not_duplicate_the_facts(repos, tmp_path):
    """The file is the source of truth, so a re-seed replaces the fact."""
    memory_repo, concept_repo = repos
    _write_seed(
        tmp_path,
        {"sets": [{"id": "my-set", "facts": [{"id": "fact-1", "statement": "A fact."}]}]},
    )

    loader = KnowledgeSeedLoader(tmp_path, memory_repo, concept_repo)
    await loader.load()
    await loader.load()

    assert len(memory_repo.memories) == 1


async def test_a_corrected_fact_replaces_the_stored_one(repos, tmp_path):
    memory_repo, concept_repo = repos
    path = _write_seed(
        tmp_path,
        {"sets": [{"id": "my-set", "facts": [{"id": "fact-1", "statement": "The old fact."}]}]},
    )

    loader = KnowledgeSeedLoader(tmp_path, memory_repo, concept_repo)
    await loader.load()

    path.write_text(
        json.dumps({"sets": [{"id": "my-set", "facts": [{"id": "fact-1", "statement": "The new fact."}]}]}),
        encoding="utf-8",
    )
    await loader.load()

    memories = list(memory_repo.memories.values())
    assert len(memories) == 1
    assert "The new fact." in memories[0].content


def test_the_memory_id_is_deterministic():
    first = KnowledgeSeedLoader.memory_id("my-set", "fact-1")
    second = KnowledgeSeedLoader.memory_id("my-set", "fact-1")
    other = KnowledgeSeedLoader.memory_id("my-set", "fact-2")

    assert first == second
    assert first != other


# --------------------------------------------------------------------------- #
# The shipped seed
# --------------------------------------------------------------------------- #


def test_the_shipped_dav_school_seed_is_valid_json():
    payload = json.loads(SHIPPED_SEED.read_text(encoding="utf-8"))

    assert payload["version"] == 1
    assert payload["sets"]


async def test_the_shipped_seed_holds_the_teacher_facts(repos):
    """Every teacher named in the source file must be in the seed."""
    memory_repo, concept_repo = repos

    loader = KnowledgeSeedLoader(SHIPPED_SEED.parent, memory_repo, concept_repo)
    stored = await loader.load()

    assert stored >= 11  # nine teachers + the principal + the chairman

    contents = " ".join(m.content for m in memory_repo.memories.values())
    for teacher in (
        "Pramod Chaubey",
        "Asha Pandey",
        "Arvind Prajapati",
        "Sumit Seth",
        "Soarabh Aggarwal",
        "Manoj Singh",
        "Pramod Pandey",
        "Alok Upadhyay",
        "Rajan Singh",
    ):
        assert teacher in contents, f"{teacher} is missing from the seed"


async def test_the_shipped_seed_is_recallable_by_a_question(repos):
    memory_repo, concept_repo = repos

    loader = KnowledgeSeedLoader(SHIPPED_SEED.parent, memory_repo, concept_repo)
    await loader.load()

    found = await memory_repo.retrieve("who is the physics teacher at dav school bhabua", limit=5)
    assert found
    assert any("Arvind Prajapati" in m.content for m in found)

    found = await memory_repo.retrieve("who is the vice principal", limit=5)
    assert any("Asha Pandey" in m.content for m in found)


async def test_the_shipped_seed_links_the_concepts(repos):
    memory_repo, concept_repo = repos

    loader = KnowledgeSeedLoader(SHIPPED_SEED.parent, memory_repo, concept_repo)
    await loader.load()

    assert concept_repo.concepts
    labels = {c.label for c in concept_repo.concepts.values()}
    assert "dav school jaddupur bhabua" in labels
    assert "physics teacher" in labels
