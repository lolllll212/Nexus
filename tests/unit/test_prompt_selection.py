"""Which framework prompt a turn gets: the full agent, or the casual one.

A greeting used to pay for the whole 27 KB ReAct framework (~9 K tokens of
prefill) even though the loop already skips tools on casual turns. The slim
prompt must also be reachable through the version store, so the selector and
the prefix cache see a stable key.
"""

from __future__ import annotations

from nexus.application.cortex.react_prompt import (
    REACT_CASUAL_PROMPT,
    REACT_CASUAL_PROMPT_NAME,
    REACT_PROMPT_NAME,
    REACT_SYSTEM_PROMPT,
)
from nexus.domain.entities.conversation import Conversation, MessageRole
from tests.fakes.container import FakeContainer

WORK_REQUEST = "Write a Python function that reverses a string"


async def _system_blocks(message: str) -> list[str]:
    container = FakeContainer()
    conversation = Conversation(
        session_id=f"prompt-{abs(hash(message))}",
        user_id="u1",
        tenant_id="t1",
    )
    conversation.add_message(MessageRole.USER, message)
    context = await container.process_message._build_context(conversation, [])
    return [str(item.get("content", "")) for item in context if item.get("role") == "system"]


async def test_a_greeting_gets_the_casual_prompt() -> None:
    blocks = await _system_blocks("hi")

    assert REACT_CASUAL_PROMPT in blocks
    assert REACT_SYSTEM_PROMPT not in blocks
    # A greeting also skips the deterministic solution brief: routing "hi"
    # through it only adds a page the casual gate will ignore.
    assert not any("REAL-WORLD SOLUTION BRIEF" in block for block in blocks)


async def test_a_polite_greeting_variant_gets_the_casual_prompt() -> None:
    blocks = await _system_blocks("Good morning!")

    assert REACT_CASUAL_PROMPT in blocks


async def test_a_work_request_keeps_the_full_react_prompt() -> None:
    blocks = await _system_blocks(WORK_REQUEST)

    assert REACT_SYSTEM_PROMPT in blocks
    assert REACT_CASUAL_PROMPT not in blocks


async def test_a_question_is_not_treated_as_casual() -> None:
    """A short message that asks something must keep tools and the full rules."""
    blocks = await _system_blocks("what time is it")

    assert REACT_SYSTEM_PROMPT in blocks


async def test_the_casual_prompt_is_a_small_fraction_of_the_framework() -> None:
    assert len(REACT_CASUAL_PROMPT) * 20 < len(REACT_SYSTEM_PROMPT)


async def test_a_greeting_turn_sends_far_fewer_characters() -> None:
    casual = sum(len(block) for block in await _system_blocks("hello"))
    work = sum(len(block) for block in await _system_blocks(WORK_REQUEST))

    assert casual < work // 2, (casual, work)


async def test_the_container_seeds_both_prompt_selectors() -> None:
    """Both names must resolve through the version store, not only the full one."""
    from nexus.infrastructure.di.container import Container

    store = Container._build_prompt_store(None)  # type: ignore[arg-type]

    full = await store.get_active(REACT_PROMPT_NAME)
    casual = await store.get_active(REACT_CASUAL_PROMPT_NAME)

    assert full is not None and full.content == REACT_SYSTEM_PROMPT
    assert casual is not None and casual.content == REACT_CASUAL_PROMPT
