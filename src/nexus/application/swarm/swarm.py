"""Swarm application layer - agent management and the leader/worker coordinator."""

from __future__ import annotations

import asyncio
import secrets
from typing import Protocol

from nexus.domain.entities.agent import Agent
from nexus.domain.entities.swarm import Swarm, SwarmResult, SwarmStatus
from nexus.domain.exceptions import AgentNotFoundError, SwarmNotFoundError
from nexus.domain.ports.swarm import AgentRepository, SwarmRepository
from nexus.domain.swarm_mesh import CrdtBlackboard, attenuate_ticket, issue_ticket
from nexus.domain.value_objects.capability import CapabilityScope


class AgentRunner(Protocol):
    """Executes a single agent on a task."""

    async def run_agent(self, agent: Agent, task: str, tenant_id: str) -> str: ...


class RegisterAgentUseCase:
    """Persist a new swarm agent (tenant-scoped)."""

    def __init__(self, repo: AgentRepository) -> None:
        self._repo = repo

    async def execute(
        self,
        name: str,
        tenant_id: str,
        owner_id: str,
        system_prompt: str,
        role: str = "worker",
        tools: list[str] | None = None,
        capability: CapabilityScope | None = None,
    ) -> Agent:
        agent = Agent(
            name=name,
            tenant_id=tenant_id,
            owner_id=owner_id,
            system_prompt=system_prompt,
            role=role,
            tools=list(tools or []),
            capability=capability,
        )
        await self._repo.save(agent, tenant_id=tenant_id)
        return agent


class ListAgentsUseCase:
    """Tenant-scoped agent listing, optionally filtered by role."""

    def __init__(self, repo: AgentRepository) -> None:
        self._repo = repo

    async def execute(self, tenant_id: str, role: str | None = None, limit: int = 100) -> list[Agent]:
        if role is not None:
            return await self._repo.list_by_role(role, tenant_id=tenant_id, limit=limit)
        return await self._repo.list_all(tenant_id=tenant_id, limit=limit)


class GetAgentUseCase:
    """Tenant-scoped agent detail."""

    def __init__(self, repo: AgentRepository) -> None:
        self._repo = repo

    async def execute(self, agent_id: str, tenant_id: str) -> Agent:
        agent = await self._repo.get(agent_id, tenant_id=tenant_id)
        if agent is None:
            raise AgentNotFoundError(agent_id)
        return agent


class CreateSwarmUseCase:
    """Create a swarm: a leader + worker agents, all in one tenant."""

    def __init__(self, swarm_repo: SwarmRepository, agent_repo: AgentRepository) -> None:
        self._swarm_repo = swarm_repo
        self._agent_repo = agent_repo

    async def execute(
        self,
        name: str,
        tenant_id: str,
        owner_id: str,
        leader_id: str,
        worker_ids: list[str],
    ) -> Swarm:
        if await self._agent_repo.get(leader_id, tenant_id=tenant_id) is None:
            raise AgentNotFoundError(leader_id)
        for wid in worker_ids:
            if await self._agent_repo.get(wid, tenant_id=tenant_id) is None:
                raise AgentNotFoundError(wid)
        swarm = Swarm(
            name=name,
            tenant_id=tenant_id,
            owner_id=owner_id,
            leader_id=leader_id,
            worker_ids=list(worker_ids),
        )
        await self._swarm_repo.save(swarm, tenant_id=tenant_id)
        return swarm


class ListSwarmsUseCase:
    """Tenant-scoped swarm listing."""

    def __init__(self, swarm_repo: SwarmRepository) -> None:
        self._swarm_repo = swarm_repo

    async def execute(self, tenant_id: str, limit: int = 100) -> list[Swarm]:
        return await self._swarm_repo.list_all(tenant_id=tenant_id, limit=limit)


class GetSwarmUseCase:
    """Tenant-scoped swarm detail."""

    def __init__(self, swarm_repo: SwarmRepository) -> None:
        self._swarm_repo = swarm_repo

    async def execute(self, swarm_id: str, tenant_id: str) -> Swarm:
        swarm = await self._swarm_repo.get(swarm_id, tenant_id=tenant_id)
        if swarm is None:
            raise SwarmNotFoundError(swarm_id)
        return swarm


class SwarmCoordinatorUseCase:
    """Fan out a task to workers, then synthesize a final answer via the leader."""

    def __init__(
        self,
        swarm_repo: SwarmRepository,
        agent_repo: AgentRepository,
        runner: AgentRunner,
        max_workers: int = 5,
    ) -> None:
        self._swarm_repo = swarm_repo
        self._agent_repo = agent_repo
        self._runner = runner
        self._max_workers = max_workers

    async def run(self, swarm: Swarm, task: str, tenant_id: str) -> SwarmResult:
        swarm.status = SwarmStatus.RUNNING
        await self._swarm_repo.save(swarm, tenant_id=tenant_id)

        leader = await self._agent_repo.get(swarm.leader_id, tenant_id=tenant_id)
        if leader is None or not leader.is_active:
            swarm.status = SwarmStatus.FAILED
            await self._swarm_repo.save(swarm, tenant_id=tenant_id)
            raise AgentNotFoundError(swarm.leader_id)

        # Phase 1: mint a per-run root capability ticket + CRDT blackboard, then
        # fan out to active workers concurrently (bounded by max_workers).
        worker_responses: dict[str, str] = {}
        worker_ids = swarm.worker_ids[: self._max_workers]
        resolved_workers: dict[str, Agent | None] = {}
        for wid in worker_ids:
            worker = await self._agent_repo.get(wid, tenant_id=tenant_id)
            resolved_workers[wid] = worker if (worker is not None and worker.is_active) else None

        active_workers = [w for w in resolved_workers.values() if w is not None]
        mesh_secret = secrets.token_bytes(32)
        if leader.tools:
            leader_tool_set = set(leader.tools)
            root_tools = {"blackboard:write"} | leader_tool_set
        else:
            leader_tool_set = None
            root_tools = {"blackboard:write"} | {t for w in active_workers for t in w.tools}

        root_ticket = issue_ticket(
            issuer=f"swarm:{swarm.id}",
            subject=leader.id,
            tenant_id=tenant_id,
            allowed_tools=root_tools,
            secret=mesh_secret,
            max_depth=2,
        )
        blackboard = CrdtBlackboard(leader.id)
        blackboard.put("task", task, author=leader.id, ticket=root_ticket, secret=mesh_secret)
        ticket_digests: dict[str, str] = {leader.id: root_ticket.digest}

        semaphore = asyncio.Semaphore(max(1, self._max_workers))

        async def _run_worker(worker_id: str) -> tuple[str, str, CrdtBlackboard | None]:
            worker = resolved_workers[worker_id]
            if worker is None:
                return worker_id, "(worker unavailable)", None
            child_tools = (
                {"blackboard:write"} | (set(worker.tools) & leader_tool_set)
                if leader_tool_set is not None
                else {"blackboard:write"} | set(worker.tools)
            )
            worker_ticket = attenuate_ticket(
                root_ticket,
                subject=worker.id,
                secret=mesh_secret,
                allowed_tools=child_tools,
            )
            ticket_digests[worker.id] = worker_ticket.digest
            async with semaphore:
                output = await self._runner.run_agent(worker, task, tenant_id)
            worker_board = CrdtBlackboard(worker.id)
            worker_board.put(
                f"worker:{worker.id}",
                output,
                author=worker.id,
                ticket=worker_ticket,
                secret=mesh_secret,
            )
            return worker.id, output, worker_board

        results = await asyncio.gather(*(_run_worker(wid) for wid in worker_ids), return_exceptions=True)
        for wid, res in zip(worker_ids, results):
            if isinstance(res, BaseException):
                worker_responses[wid] = f"(worker error: {res})"
            else:
                key, text, worker_board = res
                worker_responses[key] = text
                if worker_board is not None:
                    blackboard.merge(worker_board)

        # Phase 2: leader synthesizes the final answer from merged worker outputs.
        brief = task
        if worker_responses:
            summary = "\n".join(f"{name}: {out}" for name, out in worker_responses.items())
            brief = f"{task}\n\nWorker reports:\n{summary}"

        final = await self._runner.run_agent(leader, brief, tenant_id)
        blackboard.put("final_response", final, author=leader.id, ticket=root_ticket, secret=mesh_secret)
        session_id = f"swarm:{swarm.id}"

        swarm.status = SwarmStatus.DONE
        await self._swarm_repo.save(swarm, tenant_id=tenant_id)
        return SwarmResult(
            final_response=final,
            worker_responses=worker_responses,
            session_id=session_id,
            blackboard_digest=blackboard.state_digest(),
            ticket_digests=ticket_digests,
        )
