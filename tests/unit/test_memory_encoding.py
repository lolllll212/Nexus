"""What the brain remembers has to be what the user said.

The episodic memory used to be the whole exchange::

    USER: Which editor do I prefer?
    NEXUS: You prefer Neovim and you deploy on Fridays.

Two things broke because of that:

* the transcript repeats the question, so a later question about the same
  topic matched the echo of itself and the memory that came back was the
  agent's own previous answer rather than a fact about the user;
* the agent's answer went stale while the memory did not. The user said
  "my favourite editor is Helix", the agent had once answered "Neovim", and
  every later recall handed the model its old reply as if the user had said
  it - so "which editor do I prefer?" came back "Neovim/Fridays".

The reply is still kept (in the metadata), so the dreaming pass can see the
whole exchange - it just never reaches the recall context.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.application.cortex.process_message import ProcessMessageUseCase
from nexus.application.cortex.session_manager import SessionManager
from nexus.domain.entities.memory import Memory, MemoryType
from tests.fakes import (
    FakeConceptRepository,
    FakeEventBus,
    FakeExecutor,
    FakeLLM,
    FakeMemoryRepository,
    FakeShortTermMemory,
    FakeToolRegistry,
)


@pytest.mark.asyncio
async def test_the_brain_remembers_the_users_turn_not_the_exchange():
    """The stored memory is what the user said - the agent's reply is kept aside."""
    memory_repo = FakeMemoryRepository()
    use_case = ProcessMessageUseCase(
        llm=FakeLLM(script={"complete": "FINAL ANSWER: You prefer Neovim and deploy on Fridays."}),
        memory_repo=memory_repo,
        concept_repo=FakeConceptRepository(),
        working_memory=FakeShortTermMemory(),
        tools=FakeToolRegistry(),
        executor=FakeExecutor(),
        event_bus=FakeEventBus(),
        session_manager=SessionManager(FakeShortTermMemory()),
    )

    await use_case.execute(
        user_id="u1",
        message="Remember this for later: my favourite editor is Helix and I deploy on Tuesdays.",
        session_id="s1",
    )

    stored = list(memory_repo.memories.values())
    assert len(stored) == 1
    memory = stored[0]
    assert memory.memory_type == MemoryType.EPISODIC
    assert "Helix" in memory.content
    assert "Tuesdays" in memory.content
    # The agent's reply must not be part of what recall hands to the model.
    assert "Neovim" not in memory.content
    assert "NEXUS:" not in memory.content
    # ... but it is not thrown away either.
    assert "Neovim" in str(memory.metadata.get("agent_reply", ""))


@pytest.mark.asyncio
async def test_an_old_answer_cannot_win_a_later_question():
    """The memory of a question is not the memory of its answer.

    The whole point of the new encoding: a question that was asked before
    must not come back with the agent's old answer attached to it.
    """
    memory_repo = FakeMemoryRepository()
    use_case = ProcessMessageUseCase(
        llm=FakeLLM(script={"complete": "FINAL ANSWER: You prefer Neovim and deploy on Fridays."}),
        memory_repo=memory_repo,
        concept_repo=FakeConceptRepository(),
        working_memory=FakeShortTermMemory(),
        tools=FakeToolRegistry(),
        executor=FakeExecutor(),
        event_bus=FakeEventBus(),
        session_manager=SessionManager(FakeShortTermMemory()),
    )

    await use_case.execute(
        user_id="u1",
        message="Which editor do I prefer?",
        session_id="s1",
    )

    stored = list(memory_repo.memories.values())[0]
    assert "Neovim" not in stored.content
    assert stored.content.strip() == "Which editor do I prefer?"


@pytest.mark.asyncio
async def test_the_model_can_see_when_each_memory_was_written():
    """Two memories can disagree, and only the date tells them apart.

    The user said "my favourite editor is Neovim", then said "my favourite
    editor is Helix". Both facts are in the recall, and without the date the
    model has no reason to prefer one - it answered with the older one and
    called the newer one an "alternative".
    """
    memory_repo = FakeMemoryRepository()
    await memory_repo.store(
        Memory(
            content="Remember this for later: my favourite editor is Helix and I deploy on Tuesdays.",
            memory_type=MemoryType.EPISODIC,
        )
    )

    class _RecordingLLM(FakeLLM):
        def __init__(self):
            super().__init__(script={"complete": "FINAL ANSWER: Helix, on Tuesdays."})
            self.seen: list[list[dict]] = []

        async def complete(self, messages, temperature=0.7, max_tokens=4096, tools=None):
            self.seen.append(messages)
            return await super().complete(messages, temperature, max_tokens, tools)

    llm = _RecordingLLM()
    use_case = ProcessMessageUseCase(
        llm=llm,
        memory_repo=memory_repo,
        concept_repo=FakeConceptRepository(),
        working_memory=FakeShortTermMemory(),
        tools=FakeToolRegistry(),
        executor=FakeExecutor(),
        event_bus=FakeEventBus(),
        session_manager=SessionManager(FakeShortTermMemory()),
    )

    await use_case.execute(
        user_id="u1",
        message="Which editor do I prefer, and on which day do I deploy?",
        session_id="s1",
    )

    prompt = "\n".join(str(message.get("content", "")) for message in llm.seen[0])
    assert "Retrieved memory context" in prompt
    assert "Helix" in prompt
    # The date the memory was written, so a newer fact can win.
    assert (
        "["
        + memory_repo.memories[next(iter(memory_repo.memories))].created_at.strftime("%Y-%m-%d %H:%M")
        + "]"
        in prompt
    )
    # And the rule that says which one wins.
    assert "newest date is the current fact" in prompt
