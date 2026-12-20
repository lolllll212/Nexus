"""The brain has to survive a restart, and recall has to return the right thing.

Two failures this file pins down:

* the ``memory`` backend kept every memory in the process, so a restart
  forgot everything the user had said - and the agent then went looking for
  the answer in the repository instead of in its memory;
* recall scored a memory by counting how many query words appeared *inside*
  its text, so a stopword like "the" matched nearly every memory and eight
  unrelated facts crowded out the one that mattered.
"""

from __future__ import annotations

import datetime
import json

from nexus.domain.entities.concept import Concept
from nexus.domain.entities.memory import Memory, MemoryType
from nexus.domain.value_objects.synapse import ConnectionType
from nexus.infrastructure.adapters.inmemory.memory_repository import InMemoryMemoryRepository
from nexus.infrastructure.adapters.persistence.json_concept_repository import JsonConceptRepository
from nexus.infrastructure.adapters.persistence.json_memory_repository import JsonMemoryRepository


async def test_the_brain_survives_a_restart(tmp_path):
    """What the user said is still there after the process is gone."""
    store = tmp_path / "memories.json"

    first = JsonMemoryRepository(path=store)
    await first.store(
        Memory(
            content="The user's favourite editor is Neovim and they deploy on Fridays.",
            memory_type=MemoryType.EPISODIC,
        )
    )
    # Writes are coalesced and land on a worker thread, so "the process is
    # about to exit" is spelled out: close() drains the pending snapshot.
    await first.close()
    assert store.exists()

    # A new process, same file: the memory is still there.
    second = JsonMemoryRepository(path=store)
    recalled = await second.retrieve("Which editor does the user prefer?", limit=5)
    assert any("Neovim" in memory.content for memory in recalled)


async def test_the_graph_survives_a_restart(tmp_path):
    store = tmp_path / "concepts.json"

    first = JsonConceptRepository(path=store)
    concept = await first.get_or_create("Neovim", "technology", {"kind": "editor"})
    other = await first.get_or_create("Fridays", "topic")
    await first.connect(concept.id, other.id, ConnectionType.TEMPORAL)
    await first.close()

    second = JsonConceptRepository(path=store)
    restored = await second.get(concept.id)
    assert restored is not None
    assert restored.label == "Neovim"
    connections = await second.get_connections(concept.id)
    assert any(conn.target_id == other.id for conn in connections)


async def test_a_burst_of_memory_writes_collapses_into_one_file_write(tmp_path):
    """Entity synthesis stores one memory per entity; the file is written once.

    Ten sequential stores used to mean ten serializations of the whole brain,
    all of them on the event loop. They must still all be on disk - just via a
    single snapshot.
    """
    store = tmp_path / "memories.json"
    repo = JsonMemoryRepository(path=store)

    writes = 0
    write_payload = repo._write_payload

    def counting_write(payload):  # type: ignore[no-untyped-def]
        nonlocal writes
        writes += 1
        write_payload(payload)

    repo._write_payload = counting_write  # type: ignore[method-assign]

    for index in range(10):
        await repo.store(Memory(content=f"fact {index}", memory_type=MemoryType.EPISODIC))
    await repo.drain()

    assert writes == 1, f"expected a single coalesced write, got {writes}"
    payload = json.loads(store.read_text(encoding="utf-8"))
    assert len(payload["memories"]) == 10


async def test_a_burst_of_concept_mutations_collapses_into_one_file_write(tmp_path):
    """A concept, its edge and its memory are three mutations, one write."""
    store = tmp_path / "concepts.json"
    repo = JsonConceptRepository(path=store)

    writes = 0
    write_payload = repo._write_payload

    def counting_write(payload):  # type: ignore[no-untyped-def]
        nonlocal writes
        writes += 1
        write_payload(payload)

    repo._write_payload = counting_write  # type: ignore[method-assign]

    for index in range(5):
        concept = await repo.get_or_create(f"Topic{index}", "topic")
        await repo.connect(concept.id, concept.id, ConnectionType.SEMANTIC)
    await repo.drain()

    assert writes == 1, f"expected a single coalesced write, got {writes}"
    payload = json.loads(store.read_text(encoding="utf-8"))
    assert len(payload["concepts"]) == 5


async def test_the_file_stays_readable_while_a_write_is_pending(tmp_path):
    """The in-process brain is authoritative between flushes."""
    store = tmp_path / "memories.json"
    repo = JsonMemoryRepository(path=store, debounce_seconds=10.0)

    await repo.store(Memory(content="not yet flushed", memory_type=MemoryType.EPISODIC))

    assert not store.exists()
    recalled = await repo.retrieve("flushed", limit=5)
    assert [memory.content for memory in recalled] == ["not yet flushed"]

    await repo.drain()
    assert json.loads(store.read_text(encoding="utf-8"))["memories"][0]["content"] == ("not yet flushed")


async def test_a_corrupt_brain_is_an_empty_brain_not_a_failed_start(tmp_path):
    store = tmp_path / "memories.json"
    store.write_text("{not json at all", encoding="utf-8")

    repo = JsonMemoryRepository(path=store)
    assert await repo.retrieve("anything", limit=5) == []


async def test_recall_returns_the_relevant_memory_not_the_stopword_matches():
    """A query word inside another word is not a match.

    The old scoring counted "the" inside "teacher" as a hit, so every memory
    scored above zero and recall returned eight unrelated facts.
    """
    repo = InMemoryMemoryRepository()
    await repo.store(
        Memory(
            content="Arvind Prajapati is the physics teacher at DAV School Jaddupur Bhabua.",
            memory_type=MemoryType.SEMANTIC,
        )
    )
    await repo.store(
        Memory(content="The cafeteria serves samosa on Fridays.", memory_type=MemoryType.EPISODIC)
    )

    recalled = await repo.retrieve("Who teaches physics at DAV School Jaddupur Bhabua?", limit=5)

    assert recalled, "the relevant memory must be recalled"
    assert "Arvind Prajapati" in recalled[0].content
    assert all("cafeteria" not in memory.content for memory in recalled)


async def test_recall_still_finds_a_fact_stated_in_a_long_sentence():
    repo = InMemoryMemoryRepository()
    await repo.store(
        Memory(
            content=(
                "Remember this for later: my favourite editor is Neovim and I deploy on "
                "Fridays. Reply with one short sentence confirming it."
            ),
            memory_type=MemoryType.EPISODIC,
        )
    )

    recalled = await repo.retrieve("Which editor do I prefer, and which day do I deploy?", limit=5)

    assert recalled
    assert "Neovim" in recalled[0].content


async def test_recall_returns_the_fact_the_user_stated_last():
    """When two memories match the question equally well, the newer one wins.

    The user said "my favourite editor is Neovim", then said "my favourite
    editor is Helix". Both statements match the question "which editor do I
    prefer" exactly the same way, so the score cannot tell them apart - and
    the older one used to win, because the sort was stable and the store
    kept the memories in the order they arrived.
    """
    repo = InMemoryMemoryRepository()
    await repo.store(
        Memory(
            content="Remember this for later: my favourite editor is Neovim and I deploy on Fridays.",
            memory_type=MemoryType.EPISODIC,
            created_at=datetime.datetime(2026, 11, 23, 5, 51, tzinfo=datetime.timezone.utc),
        )
    )
    await repo.store(
        Memory(
            content="Remember this for later: my favourite editor is Helix and I deploy on Tuesdays.",
            memory_type=MemoryType.EPISODIC,
            created_at=datetime.datetime(2026, 11, 23, 12, 6, tzinfo=datetime.timezone.utc),
        )
    )

    recalled = await repo.retrieve("Which editor do I prefer, and which day do I deploy?", limit=5)

    assert recalled
    assert "Helix" in recalled[0].content


async def test_restoring_a_memory_does_not_make_it_look_new():
    """An upsert keeps the original creation time.

    The knowledge seed re-stores the same deterministic id on every start.
    Without this, a restart would make the curated facts look newer than
    whatever the user said after them - and the curated fact would win.
    """
    repo = InMemoryMemoryRepository()
    original = Memory(
        content="Arvind Prajapati is the physics teacher at DAV School Jaddupur Bhabua.",
        memory_type=MemoryType.SEMANTIC,
        id="seeded-fact",
        created_at=datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc),
    )
    await repo.store(original)

    again = Memory(
        content=original.content,
        memory_type=MemoryType.SEMANTIC,
        id="seeded-fact",
        created_at=datetime.datetime(2026, 11, 23, 12, 0, tzinfo=datetime.timezone.utc),
    )
    await repo.store(again)

    stored = await repo.get_by_id("seeded-fact")
    assert stored is not None
    assert stored.created_at == original.created_at


async def test_a_legacy_exchange_is_read_as_what_the_user_said(tmp_path):
    """The transcripts stored before the change stop answering for the user.

    Every turn used to be stored as "USER: <question>\\nNEXUS: <answer>".
    Recalling one hands the model the agent's own stale answer, so those
    memories are read as the user's turn on load - the reply moves into the
    metadata, where the recall context cannot see it.
    """
    store = tmp_path / "memories.json"
    store.write_text(
        json.dumps(
            {
                "version": 1,
                "memories": [
                    {
                        "id": "old-exchange",
                        "tenant_id": "default",
                        "content": (
                            "USER: Which editor do I prefer?\n"
                            "NEXUS: You prefer Neovim and you deploy on Fridays."
                        ),
                        "memory_type": "episodic",
                        "created_at": "2026-11-23T05:51:35.492526+00:00",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    repo = JsonMemoryRepository(path=store)
    memory = await repo.get_by_id("old-exchange")

    assert memory is not None
    assert memory.content == "Which editor do I prefer?"
    assert "Neovim" not in memory.content
    assert "Neovim" in str(memory.metadata.get("agent_reply", ""))


async def test_a_past_question_is_not_recalled_as_a_fact():
    """The user's own earlier question is not knowledge about them.

    "Which editor do I prefer?" matches a later "which editor do I prefer?"
    almost perfectly, so the past question outranked every fact the user
    had actually stated - and the agent answered from the echo of its own
    earlier question instead of from what the user said.
    """
    repo = InMemoryMemoryRepository()
    await repo.store(
        Memory(
            content="Which editor do I prefer, and on which day do I deploy?",
            memory_type=MemoryType.EPISODIC,
            created_at=datetime.datetime(2026, 11, 23, 12, 26, tzinfo=datetime.timezone.utc),
        )
    )
    await repo.store(
        Memory(
            content="Remember this for later: my favourite editor is Helix and I deploy on Tuesdays.",
            memory_type=MemoryType.EPISODIC,
            created_at=datetime.datetime(2026, 11, 23, 12, 6, tzinfo=datetime.timezone.utc),
        )
    )

    recalled = await repo.retrieve("Which editor do I prefer, and on which day do I deploy?", limit=5)

    assert recalled
    assert "Helix" in recalled[0].content
    assert all("Which editor do I prefer" not in memory.content for memory in recalled)


async def test_a_semantic_fact_is_kept_even_when_it_holds_a_question():
    """The filter is for the raw turns, not for the knowledge."""
    repo = InMemoryMemoryRepository()
    await repo.store(
        Memory(
            content="Is Arvind Prajapati the physics teacher at DAV School Jaddupur Bhabua? Yes.",
            memory_type=MemoryType.SEMANTIC,
        )
    )

    recalled = await repo.retrieve("Who teaches physics at DAV School Jaddupur Bhabua?", limit=5)

    assert recalled
    assert "Arvind Prajapati" in recalled[0].content


async def test_the_store_keeps_the_memory_type_and_the_tenant(tmp_path):
    store = tmp_path / "memories.json"
    repo = JsonMemoryRepository(path=store)
    await repo.store(
        Memory(content="a fact", memory_type=MemoryType.SEMANTIC),
        tenant_id="tenant-a",
    )
    await repo.drain()  # writes are coalesced and land on a worker thread

    payload = json.loads(store.read_text(encoding="utf-8"))
    assert payload["memories"][0]["memory_type"] == "semantic"
    assert payload["memories"][0]["tenant_id"] == "tenant-a"

    # Another tenant must not see it.
    other = JsonMemoryRepository(path=store)
    assert await other.retrieve("fact", limit=5, tenant_id="tenant-b") == []
    assert await other.retrieve("fact", limit=5, tenant_id="tenant-a")


async def test_entity_extraction_survives_a_model_that_ignores_the_schema():
    """The model wrote "name" instead of "label" and the whole synthesis died.

    ``KeyError('label')`` inside the background task meant the facts the user
    stated were never written to the graph - the memory was silently empty.
    """
    from nexus.application.subcortex.synthesis import EntitySynthesisUseCase

    class _LLM:
        async def extract_structured(self, content, schema, instructions=""):
            return {
                "entities": [
                    {"name": "Neovim", "type": "technology", "description": "the editor"},
                    {"type": "topic"},
                    "a bare string entity",
                ]
            }

    class _Repo:
        def __init__(self):
            self.created = []

        async def get_or_create(self, label, concept_type, properties=None, tenant_id="default"):
            self.created.append(label)
            return Concept(label=label, concept_type=concept_type, id=label)

        async def connect(self, source_id, target_id, connection_type=None, tenant_id="default"):
            return None

        async def get_connections(self, concept_id, min_weight=0.0, tenant_id="default"):
            return []

    class _Bus:
        async def publish(self, event):
            return None

    class _Memories:
        def __init__(self):
            self.stored = []

        async def store(self, memory, tenant_id="default"):
            self.stored.append(memory)

    memories = _Memories()
    use_case = EntitySynthesisUseCase(
        llm=_LLM(),
        concept_repo=_Repo(),
        memory_repo=memories,
        event_bus=_Bus(),
    )

    concepts = await use_case.synthesize({"message": "I use Neovim", "session_id": "s1"})

    assert [concept.label for concept in concepts] == ["Neovim", "a bare string entity"]
    assert memories.stored, "the entity has to become a memory"
