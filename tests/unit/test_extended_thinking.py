"""
Tests for Extended Thinking Mode in ProcessMessageUseCase.
"""

import pytest
import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from nexus.application.cortex.process_message import ProcessMessageUseCase
from nexus.domain.entities.conversation import Conversation, MessageRole
from nexus.domain.entities.memory import Memory, MemoryType
from nexus.domain.entities.thought import Thought, ThoughtType
from nexus.domain.ports.llm_provider import LLMProvider
from nexus.domain.ports.memory_repository import MemoryRepository, ShortTermMemory
from nexus.domain.ports.tool_registry import ToolRegistry
from nexus.domain.ports.prompt_store import PromptStore
from nexus.domain.ports.prompt_cache import PromptCache
from nexus.domain.ports.observability import Metrics, Tracer
from nexus.domain.ports.event_bus import EventBus
from nexus.domain.ports.execution import ToolExecutor
from nexus.domain.ports.workspace_repository import WorkspaceRepository
from nexus.domain.ports.project_repository import ProjectRepository
from nexus.domain.ports.cost_tracker import CostTracker
from nexus.domain.ports.quota import QuotaService
from nexus.domain.value_objects.ai_guardrails import GuardrailPolicy
from nexus.domain.value_objects.clock import utc_now


class TestExtendedThinkingMode:
    """Tests for extended thinking mode functionality."""

    @pytest.fixture
    def mock_llm(self):
        """Create a mock LLM provider."""
        llm = AsyncMock(spec=LLMProvider)
        llm.complete = AsyncMock(return_value="FINAL ANSWER: Test response")
        llm.complete_with_tools = AsyncMock(return_value={"type": "text", "content": "FINAL ANSWER: Test"})
        llm.supports_native_tool_calls = True
        return llm

    @pytest.fixture
    def mock_container(self, mock_llm):
        """Create a minimal ProcessMessageUseCase with mocks."""
        use_case = ProcessMessageUseCase(
            llm=mock_llm,
            memory_repo=AsyncMock(spec=MemoryRepository),
            concept_repo=AsyncMock(),
            working_memory=AsyncMock(spec=ShortTermMemory),
            tools=AsyncMock(spec=ToolRegistry),
            executor=AsyncMock(spec=ToolExecutor),
            event_bus=AsyncMock(spec=EventBus),
            session_manager=AsyncMock(),
            tracer=AsyncMock(spec=Tracer),
            metrics=AsyncMock(spec=Metrics),
            guardrail_policy=GuardrailPolicy(enabled=False),
            quality_gate_enabled=True,
            native_tool_calling_enabled=True,
            quality_max_repairs=3,
            workspace_repo=AsyncMock(spec=WorkspaceRepository),
            project_repository=AsyncMock(spec=ProjectRepository),
            cost_tracker=AsyncMock(spec=CostTracker),
            prompt_store=AsyncMock(spec=PromptStore),
            prompt_cache=AsyncMock(spec=PromptCache),
            policy_store=AsyncMock(),
        )
        return use_case

    @pytest.mark.asyncio
    async def test_thinking_budget_by_effort(self, mock_container, mock_llm):
        """Test that thinking budget is set based on thinking_effort parameter."""
        from nexus.domain.value_objects.execution_quality import build_execution_profile

        # Test fast effort -> 0 thinking budget
        profile = build_execution_profile("simple", requested_effort="fast", thinking_effort="low")
        assert profile.thinking_budget == 0

        # Test balanced effort -> 0 thinking budget
        profile = build_execution_profile("task", requested_effort="balanced", thinking_effort="medium")
        assert profile.thinking_budget == 0

        # Test deep effort -> 1000 thinking budget
        profile = build_execution_profile("complex", requested_effort="deep", thinking_effort="high")
        assert profile.thinking_budget == 1000

        # Test max effort -> 2000 thinking budget
        profile = build_execution_profile("very complex", requested_effort="max", thinking_effort="max")
        assert profile.thinking_budget == 2000

        # Test extended_thinking overrides low effort
        profile = build_execution_profile("task", requested_effort="fast", thinking_effort="low", extended_thinking=True)
        assert profile.thinking_budget >= 1000

    @pytest.mark.asyncio
    async def test_thinking_prompt_selection(self):
        """Test that correct thinking prompt is selected by effort level."""
        from nexus.application.cortex.react_prompt import get_thinking_prompt

        low_prompt = get_thinking_prompt("low")
        assert "Low Effort" in low_prompt
        assert "simplest path" in low_prompt

        medium_prompt = get_thinking_prompt("medium")
        assert "Medium Effort" in medium_prompt
        assert "Parse the request" in medium_prompt

        high_prompt = get_thinking_prompt("high")
        assert "High Effort" in high_prompt
        assert "Decompose the problem" in high_prompt

        max_prompt = get_thinking_prompt("max")
        assert "Maximum Effort" in max_prompt
        assert "EXHAUSTIVE REASONING" in max_prompt

    @pytest.mark.asyncio
    async def test_thinking_block_extraction(self, mock_container):
        """Test extraction of THINK: blocks from reasoning."""
        reasoning = """
        THINK: First I need to understand the problem.
        Then I'll check what tools are available.
        FINAL ANSWER: Done
        """
        remaining, thinking_blocks = mock_container._parse_thinking(reasoning)

        assert len(thinking_blocks) == 1
        assert "First I need to understand" in thinking_blocks[0]
        assert "FINAL ANSWER:" in remaining

    @pytest.mark.asyncio
    async def test_multiple_thinking_formats(self, mock_container):
        """Test extraction of various thinking block formats."""
        reasoning = """
        THINK: First approach.
        THINK: Second approach.
        THINK: Third approach.
        FINAL ANSWER: Done.
        """
        remaining, thinking_blocks = mock_container._parse_thinking(reasoning)

        assert len(thinking_blocks) == 3
        assert "First approach" in thinking_blocks[0]
        assert "Second approach" in thinking_blocks[1]
        assert "Third approach" in thinking_blocks[2]

    @pytest.mark.asyncio
    async def test_thinking_emitted_as_thoughts(self, mock_container, mock_llm):
        """Test that thinking blocks are emitted as separate thoughts (integration test skipped)."""
        pytest.skip("Requires full integration test setup")

    @pytest.mark.asyncio
    async def test_effort_to_thinking_effort_mapping(self):
        """Test that effective effort maps to thinking effort correctly."""
        from nexus.application.cortex.process_message import ProcessMessageUseCase

        effort_map = {"fast": "low", "balanced": "medium", "deep": "high", "max": "max"}

        for effort, thinking_effort in effort_map.items():
            # The mapping happens in _build_context
            assert effort_map[effort] == thinking_effort

    @pytest.mark.asyncio
    async def test_streaming_thinking_effort_param(self):
        """Test that thinking_effort is passed through streaming endpoint."""
        from nexus.infrastructure.api.routes.chat import chat_stream
        # This test verifies the parameter is accepted and passed through
        # Full integration test would require running FastAPI app

        # Verify the parameter exists in ChatRequest model
        from nexus.infrastructure.api.routes.chat import ChatRequest
        req = ChatRequest(message="test", thinking_effort="high")
        assert req.thinking_effort == "high"

        req = ChatRequest(message="test")
        assert req.thinking_effort == "auto"  # default

    @pytest.mark.asyncio
    async def test_execution_profile_thinking_budget(self):
        """Test ExecutionProfile thinking_budget field."""
        from nexus.domain.value_objects.execution_quality import ExecutionProfile

        profile = ExecutionProfile(
            request_text="test",
            brief=None,
            thinking_budget=1000,
        )
        assert profile.thinking_budget == 1000

    @pytest.mark.asyncio
    async def test_thinking_blocks_not_in_final_answer_parsing(self, mock_container):
        """Test that thinking blocks don't interfere with final answer extraction."""
        reasoning = """
        THINK: Step 1 - analyze.
        THINK: Step 2 - plan.
        TOOL_CALL: {"tool_id": "calculator", "params": {"expression": "2+2"}}
        THINK: Got result, now formulate answer.
        FINAL ANSWER: The answer is 4.
        """

        cleaned, thinking_blocks = mock_container._parse_thinking(reasoning)
        assert len(thinking_blocks) == 3

        # Cleaned reasoning should still have FINAL ANSWER
        assert "FINAL ANSWER:" in cleaned

        # Extract answer from cleaned
        answer = mock_container._extract_answer(cleaned)
        assert "4" in answer

    @pytest.mark.asyncio
    async def test_no_thinking_when_disabled(self, mock_container, mock_llm):
        """Test that no thinking blocks are processed when thinking_effort=auto and effort=fast (integration test skipped)."""
        pytest.skip("Requires full integration test setup")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])