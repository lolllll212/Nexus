"""Knowledge Nexus - a human-facing reasoning layer over the whole repository.

The modules in this package turn the previously passive datasets, solvers,
simulators and audits into one *usable* service: ask a question in natural
language, get an evidence-backed answer with citations, a readable reasoning
trace, verified checks and honest limitations. Specialist agents and plugin
tools expose the same service to the swarm and the cortex ReAct loop.
"""

from nexus.application.knowledge.agents import (
    AGENT_BY_NAME,
    KNOWLEDGE_AGENTS,
    KNOWLEDGE_TOOL_IDS,
    AgentSpec,
    KnowledgeAgentFactory,
    KnowledgeAgentRunner,
    KnowledgeCouncil,
)
from nexus.application.knowledge.nexus import KnowledgeAnswer, KnowledgeNexus, classify_intent

__all__ = [
    "AGENT_BY_NAME",
    "KNOWLEDGE_AGENTS",
    "KNOWLEDGE_TOOL_IDS",
    "AgentSpec",
    "KnowledgeAgentFactory",
    "KnowledgeAgentRunner",
    "KnowledgeCouncil",
    "KnowledgeAnswer",
    "KnowledgeNexus",
    "classify_intent",
]
