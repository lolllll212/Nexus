"""SwarmAgentExecutor - runs one agent on a task through the cortex.

Each agent gets its own system prompt injected (P4), and its tool access is
narrowed to what it is allowed to touch:

* the agent's allowlist (``agent.tools``; empty means no allowlist),
* the agent's :class:`CapabilityScope`, when declared, and
* the set of tools owned by plugins that are still quarantined.

The narrowed view is a :class:`ScopedToolRegistry`; disallowed tools are
invisible to the ReAct loop for the duration of the run and the shared registry
is never mutated.

When a budget policy is supplied, every run reserves an escrow grant first and
settles it with the provider-reported usage afterwards. A crashed, cancelled,
or timed-out run releases the whole grant in ``finally`` so the delegation tree
never leaks budget.
"""

from __future__ import annotations

from typing import Any

from nexus.application.cortex.process_message import ProcessMessageUseCase
from nexus.application.swarm.escrow import EscrowLedger, usage_tokens
from nexus.application.tools.capability_gate import CapabilityGate, scoped_view
from nexus.domain.entities.agent import Agent
from nexus.domain.ports.plugin_registry import PluginRegistry
from nexus.domain.ports.tool_registry import ToolRegistry
from nexus.domain.value_objects.budget_escrow import BudgetEscrow


class SwarmAgentExecutor:
    """Executes an agent: injects its system prompt and scopes its tools."""

    def __init__(
        self,
        process_message: ProcessMessageUseCase,
        tool_registry: ToolRegistry,
        *,
        plugin_registry: PluginRegistry | None = None,
        capability_gate: CapabilityGate | None = None,
        budget: BudgetEscrow | None = None,
    ) -> None:
        self._process_message = process_message
        self._tool_registry = tool_registry
        self._plugin_registry = plugin_registry
        self._gate = capability_gate or CapabilityGate()
        self._ledger = EscrowLedger(budget) if budget is not None else None

    @property
    def budget_summary(self) -> dict[str, Any] | None:
        """Remaining delegation budget, or ``None`` when budgeting is off."""
        return None if self._ledger is None else self._ledger.summary()

    def _plugin_records(self):
        if self._plugin_registry is None:
            return ()
        return self._plugin_registry.list_all()

    def _registry_for(self, agent: Agent) -> ToolRegistry | None:
        allowlist = set(agent.tools) if agent.tools else None
        records = self._plugin_records()
        if allowlist is None and agent.capability is None and not records:
            return None
        return scoped_view(
            self._tool_registry,
            scope=agent.capability,
            allowlist=allowlist,
            plugin_records=records,
            gate=self._gate,
        )

    async def run_agent(self, agent: Agent, task: str, tenant_id: str) -> str:
        tools_registry = self._registry_for(agent)
        grant = self._ledger.open() if self._ledger is not None else None
        result = None
        try:
            result = await self._process_message.execute(
                user_id=agent.owner_id,
                message=task,
                session_id=f"agent:{agent.id}",
                tenant_id=tenant_id,
                system_prompt=agent.system_prompt,
                tools=tools_registry,
            )
            return result.response
        finally:
            if self._ledger is not None and grant is not None:
                if result is None:
                    self._ledger.release(grant.grant_id)
                else:
                    self._ledger.settle(
                        grant.grant_id,
                        tokens_used=usage_tokens(result.usage),
                        calls_used=len(result.tools_used),
                    )
