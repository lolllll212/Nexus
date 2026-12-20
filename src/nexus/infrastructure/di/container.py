"""
Container - the composition root of NEXUS.

This is the ONLY place where concrete adapters are chosen and wired
together. Swapping Redis for Kafka, Neo4j for Memgraph, OpenAI for Llama
means editing THIS file (or its config) - never the application layer.
"""

# The dotenv load below must run before application imports so their settings
# observe the repository environment.
# ruff: noqa: E402
from __future__ import annotations

import json
import logging
import os
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypedDict

from dotenv import load_dotenv

_root_env = Path(__file__).resolve().parents[4] / ".env"
if _root_env.exists() and "pytest" not in sys.modules and "PYTEST_CURRENT_TEST" not in os.environ:
    load_dotenv(_root_env, override=False)

# Under pytest the brain must stay ephemeral: a test that stores a memory
# would otherwise write into the operator's real store and the next test
# would read it back.
_UNDER_TEST = "pytest" in sys.modules or "PYTEST_CURRENT_TEST" in os.environ

logger = logging.getLogger(__name__)


def _env_int(name: str, default: int) -> int:
    """Read an integer knob, falling back to the default.

    A knob that arrives as ``"none"``, ``""`` or a word must not stop the
    server from starting: the default is the safe answer, and the operator
    sees the default in GET /v1/models.
    """
    raw = os.getenv(name)
    if raw is None or not str(raw).strip():
        return int(default)
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        logger.warning("%s=%r is not an integer - using %s", name, raw, default)
        return int(default)


class _NullDesktopController:
    """A desktop that does not exist.

    Chosen when the operator sets ``NEXUS_COMPUTER_USE_BACKEND=none``. The
    gate still exists (so the approval list and the kill switch still work),
    but every action refuses instead of pretending to have run.
    """

    def screen_size(self) -> tuple[int, int]:
        from nexus.domain.ports.desktop_controller import DesktopUnavailableError

        raise DesktopUnavailableError("no desktop backend is configured")

    def list_windows(self) -> list:
        from nexus.domain.ports.desktop_controller import DesktopUnavailableError

        raise DesktopUnavailableError("no desktop backend is configured")

    def capture_screen(self) -> dict:
        from nexus.domain.ports.desktop_controller import DesktopUnavailableError

        raise DesktopUnavailableError("no desktop backend is configured")

    def perform(self, action) -> dict:
        from nexus.domain.ports.desktop_controller import DesktopUnavailableError

        raise DesktopUnavailableError("no desktop backend is configured")


from nexus.application.autonomy.goals import (
    ApproveGoalUseCase,
    AutonomyLoopUseCase,
    CancelGoalUseCase,
    CreateGoalUseCase,
    GetGoalUseCase,
    GoalEvaluationUseCase,
    ListGoalsUseCase,
)

# Application (use cases)
from nexus.application.cortex.process_message import ProcessMessageUseCase
from nexus.application.cortex.session_manager import SessionManager
from nexus.application.interfaces.subconscious_coordinator import SubconsciousCoordinator
from nexus.application.subcortex.amygdala import AmygdalaUseCase
from nexus.application.subcortex.basal_ganglia import BasalGangliaUseCase
from nexus.application.subcortex.dreaming.dream_session import DreamSessionUseCase
from nexus.application.subcortex.pattern_detection import PatternDetectionUseCase
from nexus.application.subcortex.synthesis import EntitySynthesisUseCase
from nexus.application.subcortex.thalamus import ThalamicGatingUseCase
from nexus.application.tools.generate_tool import GenerateToolUseCase
from nexus.application.tools.rl_strategy import RLStrategySelector
from nexus.application.tools.self_heal import SelfHealUseCase
from nexus.application.workspace.warm_pool import WarmWorkerPool
from nexus.domain.ports.activity_feed import ActivityFeed

# Ports (abstractions)
from nexus.domain.ports.auth import Authenticator, AuthProvider
from nexus.domain.ports.clarification import ClarificationStore

if TYPE_CHECKING:
    from nexus.infrastructure.auth.token_service import HS256TokenService, JWTTokenService
from nexus.domain.ports.autonomy import AutonomyPolicy
from nexus.domain.ports.cognition import ActionPolicyStore, CorticalColumnRegistry
from nexus.domain.ports.cost_tracker import CostTracker
from nexus.domain.ports.deployment import DeploymentProvider
from nexus.domain.ports.event_bus import Event, EventBus, EventTopic
from nexus.domain.ports.execution import ToolExecutor
from nexus.domain.ports.goal_repository import GoalRepository
from nexus.domain.ports.llm_provider import EmbeddingProvider, LLMProvider
from nexus.domain.ports.memory_repository import ConceptRepository, MemoryRepository, ShortTermMemory
from nexus.domain.ports.observability import Metrics, Tracer
from nexus.domain.ports.plugin_registry import PluginRegistry
from nexus.domain.ports.process_supervisor import ProcessSupervisorPort
from nexus.domain.ports.project_repository import ProjectRepository
from nexus.domain.ports.prompt_cache import PromptCache
from nexus.domain.ports.prompt_store import PromptStore
from nexus.domain.ports.quota import QuotaService
from nexus.domain.ports.rate_limiter import RateLimiter
from nexus.domain.ports.sandbox import Sandbox
from nexus.domain.ports.secrets import SecretStore
from nexus.domain.ports.speech import SpeechToText, TextToSpeech
from nexus.domain.ports.swarm import AgentRepository, SwarmRepository
from nexus.domain.ports.tool_registry import ToolRegistry
from nexus.domain.ports.workspace import WorkspaceSandbox, WorkspaceSpec
from nexus.domain.ports.workspace_repository import WorkspaceRepository
from nexus.domain.value_objects.execution_quality import normalize_effort
from nexus.domain.value_objects.synapse import SynapseConfig


def _parse_json_env(name: str, default: dict | None = None) -> dict:
    raw = os.getenv(name, "")
    if not raw:
        return default or {}
    raw = raw.strip()
    if (raw.startswith("'") and raw.endswith("'")) or (raw.startswith('"') and raw.endswith('"')):
        raw = raw[1:-1].strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default or {}


class AIExecutionConfig(TypedDict):
    quality_gate_enabled: bool
    native_tool_calling_enabled: bool
    quality_max_repairs: int
    default_effort: str
    # Tool budget for one turn
    max_tools_per_turn: int
    max_matched_tools: int
    max_tool_calls_per_turn: int
    max_react_iterations: int
    # Extended Thinking
    thinking_enabled: bool
    thinking_effort_levels: list[str]
    thinking_max_tokens: int
    thinking_budget_tokens: int
    thinking_separate_block: bool


@dataclass
class Config:
    """Runtime configuration loaded from env vars."""

    openai_api_key: str = field(default_factory=lambda: os.getenv("OPENAI_API_KEY", ""))
    nvidia_api_key: str = field(
        default_factory=lambda: os.getenv("NVIDIA_API_KEY")
        or os.getenv("NIM_API_KEY")
        or os.getenv("NEXUS_NVIDIA_API_KEY", "")
    )
    nim_base_url: str = field(
        default_factory=lambda: os.getenv("NEXUS_NIM_BASE_URL", "https://integrate.api.nvidia.com/v1")
    )
    nim_model: str = field(
        default_factory=lambda: os.getenv("NEXUS_NIM_MODEL", "nvidia/nemotron-3.5-lightning-30b-a3b")
    )
    # Shared HMAC key for A2A agent-card JWS signing (unset = cards are served unsigned).
    agent_card_key: str | None = field(default_factory=lambda: os.getenv("NEXUS_AGENT_CARD_KEY"))
    # Operator-installed SKILL.md packages. Empty/none/off disables discovery.
    skills_dir: str = field(
        default_factory=lambda: os.getenv(
            "NEXUS_SKILLS_DIR",
            str(Path(__file__).resolve().parents[4] / ".opencode" / "skills"),
        )
    )
    # External MCP servers NEXUS imports tools from: {name: {command, args, ...}}.
    mcp_servers: dict = field(default_factory=lambda: _parse_json_env("NEXUS_MCP_SERVERS"))
    # ---- Computer use (fail closed) ----
    # Desktop control is off unless an operator turns it on. Even then every
    # action needs a human approval unless its kind is explicitly allow-listed.
    computer_use_enabled: bool = field(
        default_factory=lambda: os.getenv("NEXUS_COMPUTER_USE_ENABLED", "false").lower() == "true"
    )
    # Action kinds that may run without a human decision (comma separated).
    # Clicks, typing and key presses can never be auto-approved.
    computer_use_auto_approve: str = field(
        default_factory=lambda: os.getenv("NEXUS_COMPUTER_USE_AUTO_APPROVE", "")
    )
    computer_use_approval_timeout: float = field(
        default_factory=lambda: float(os.getenv("NEXUS_COMPUTER_USE_APPROVAL_TIMEOUT", "120"))
    )
    # Desktop driver to use: "windows" (ctypes) or "none" (no desktop at all).
    computer_use_backend: str = field(
        default_factory=lambda: os.getenv("NEXUS_COMPUTER_USE_BACKEND", "windows").lower()
    )
    # ---- Native-ready retrieval ports ----
    # Which implementation backs each retrieval port. The defaults are the
    # in-process reference implementations; a compiled or hosted core can be
    # selected here without touching the application layer.
    repo_search_backend: str = field(
        default_factory=lambda: os.getenv("NEXUS_REPO_SEARCH_BACKEND", "tfidf").lower()
    )
    graph_index_backend: str = field(
        default_factory=lambda: os.getenv("NEXUS_GRAPH_INDEX_BACKEND", "cooccurrence").lower()
    )
    memory_scoring_backend: str = field(
        default_factory=lambda: os.getenv("NEXUS_MEMORY_SCORING_BACKEND", "tfidf").lower()
    )
    llm_provider: str = field(default_factory=lambda: os.getenv("NEXUS_LLM_PROVIDER", "openai").lower())
    llm_model: str = field(default_factory=lambda: os.getenv("NEXUS_LLM_MODEL", "gpt-4o"))
    # Curated knowledge files, re-loaded into the memory graph on every
    # start. The default lives in the checkout; a deployment may point
    # elsewhere (or at nothing) with NEXUS_KNOWLEDGE_SEED_DIR.
    knowledge_seed_dir: str = field(
        default_factory=lambda: os.getenv(
            "NEXUS_KNOWLEDGE_SEED_DIR",
            str(Path(__file__).resolve().parents[4] / "config" / "knowledge"),
        )
    )
    llm_max_tokens: int = field(default_factory=lambda: int(os.getenv("NEXUS_LLM_MAX_TOKENS", "8192")))
    embedding_model: str = field(
        default_factory=lambda: os.getenv("NEXUS_EMBEDDING_MODEL", "text-embedding-3-large")
    )
    # Offline LLM (Ollama / LM Studio): point the OpenAI-compatible adapters at a local base URL.
    llm_base_url: str | None = field(default_factory=lambda: os.getenv("NEXUS_LLM_BASE_URL"))
    embedding_base_url: str | None = field(default_factory=lambda: os.getenv("NEXUS_EMBEDDING_BASE_URL"))
    embedding_dimension: int = field(
        default_factory=lambda: int(os.getenv("NEXUS_EMBEDDING_DIMENSION", "1536"))
    )
    # Background LLM (hybrid): a second provider for background loops
    # (subconscious synthesis, dreaming, autonomy). Leave unset to reuse the
    # primary LLM. E.g. Groq for live chat, Ollama for the nightly loops.
    background_llm_api_key: str | None = field(
        default_factory=lambda: os.getenv("NEXUS_BACKGROUND_LLM_API_KEY")
    )
    background_llm_model: str = field(
        default_factory=lambda: os.getenv("NEXUS_BACKGROUND_LLM_MODEL")
        or os.getenv("NEXUS_LLM_MODEL", "gpt-4o")
    )
    background_llm_base_url: str | None = field(
        default_factory=lambda: os.getenv("NEXUS_BACKGROUND_LLM_BASE_URL")
    )
    redis_host: str = field(default_factory=lambda: os.getenv("REDIS_HOST", "localhost"))
    redis_port: int = field(default_factory=lambda: int(os.getenv("REDIS_PORT", "6379")))
    neo4j_uri: str = field(default_factory=lambda: os.getenv("NEO4J_URI", "bolt://localhost:7687"))
    neo4j_user: str = field(default_factory=lambda: os.getenv("NEO4J_USER", "neo4j"))
    neo4j_password: str = field(default_factory=lambda: os.getenv("NEO4J_PASSWORD", "password"))
    qdrant_host: str = field(default_factory=lambda: os.getenv("QDRANT_HOST", "localhost"))
    qdrant_port: int = field(default_factory=lambda: int(os.getenv("QDRANT_PORT", "6333")))
    qdrant_shard_number: int = field(default_factory=lambda: int(os.getenv("QDRANT_SHARD_NUMBER", "1")))
    qdrant_replication_factor: int = field(
        default_factory=lambda: int(os.getenv("QDRANT_REPLICATION_FACTOR", "1"))
    )
    cors_origins: list = field(
        default_factory=lambda: [
            o.strip()
            for o in os.getenv("NEXUS_CORS_ORIGINS", "http://localhost:3000").split(",")
            if o.strip()
        ]
    )
    webhook_url: str | None = field(default_factory=lambda: os.getenv("NEXUS_WEBHOOK_URL"))
    # ---- Production hardening (P1) ----
    api_keys: dict = field(default_factory=lambda: _parse_json_env("NEXUS_API_KEYS"))
    deploy_platform: str = field(default_factory=lambda: os.getenv("NEXUS_DEPLOY_PLATFORM", "local"))
    tenants: list = field(
        default_factory=lambda: [t.strip() for t in os.getenv("NEXUS_TENANTS", "").split(",") if t.strip()]
    )
    chat_rate_limit: int = field(default_factory=lambda: int(os.getenv("NEXUS_CHAT_RATE_LIMIT", "60")))
    tool_gen_rate_limit: int = field(
        default_factory=lambda: int(os.getenv("NEXUS_TOOL_GEN_RATE_LIMIT", "20"))
    )
    rate_limit_window_seconds: int = field(
        default_factory=lambda: int(os.getenv("NEXUS_RATE_LIMIT_WINDOW_SECONDS", "60"))
    )
    rate_limiter_fail_closed: bool = field(
        default_factory=lambda: os.getenv("NEXUS_RATE_LIMIT_FAIL_CLOSED", "false").lower() == "true"
    )
    json_logs: bool = field(default_factory=lambda: os.getenv("NEXUS_JSON_LOGS", "true").lower() == "true")
    # ---- Autonomous goals (P2) ----
    autonomy_hourly_budget: int = field(
        default_factory=lambda: int(os.getenv("NEXUS_AUTONOMY_HOURLY_BUDGET", "0"))
    )
    autonomy_default_budget: int = field(
        default_factory=lambda: int(os.getenv("NEXUS_AUTONOMY_DEFAULT_BUDGET", "20"))
    )
    autonomy_allowlist: list = field(
        default_factory=lambda: [
            a.strip() for a in os.getenv("NEXUS_AUTONOMY_ALLOWLIST", "tool_selfheal").split(",") if a.strip()
        ]
    )
    goals_max_active: int = field(default_factory=lambda: int(os.getenv("NEXUS_GOALS_MAX_ACTIVE", "10")))
    # ---- Autonomous goal formation (P2+) - REAL implementation ----
    autonomous_goals_enabled: bool = field(
        default_factory=lambda: os.getenv("NEXUS_AUTONOMOUS_GOALS_ENABLED", "false").lower()
        not in {"0", "false", "no", "off"}
    )
    autonomous_goals_shadow_mode: bool = field(
        default_factory=lambda: os.getenv("NEXUS_AUTONOMOUS_GOALS_SHADOW", "true").lower()
        not in {"0", "false", "no", "off"}
    )
    autonomous_goals_budget_share_pct: int = field(
        default_factory=lambda: int(os.getenv("NEXUS_AUTONOMOUS_GOALS_BUDGET_SHARE", "10"))
    )
    autonomous_goals_max_per_cycle: int = field(
        default_factory=lambda: int(os.getenv("NEXUS_AUTONOMOUS_GOALS_MAX_PER_CYCLE", "3"))
    )
    autonomous_goals_cycle_interval_seconds: int = field(
        default_factory=lambda: int(os.getenv("NEXUS_AUTONOMOUS_GOALS_CYCLE_INTERVAL", "3600"))
    )
    # Per-source enable flags
    autonomous_goals_source_patterns: bool = field(
        default_factory=lambda: os.getenv("NEXUS_AUTONOMOUS_GOALS_SOURCE_PATTERNS", "true").lower()
        not in {"0", "false", "no", "off"}
    )
    autonomous_goals_source_dreams: bool = field(
        default_factory=lambda: os.getenv("NEXUS_AUTONOMOUS_GOALS_SOURCE_DREAMS", "false").lower()
        not in {"0", "false", "no", "off"}
    )
    autonomous_goals_source_synthesis: bool = field(
        default_factory=lambda: os.getenv("NEXUS_AUTONOMOUS_GOALS_SOURCE_SYNTHESIS", "false").lower()
        not in {"0", "false", "no", "off"}
    )
    # Screening thresholds
    autonomous_goals_similarity_threshold: float = field(
        default_factory=lambda: float(os.getenv("NEXUS_AUTONOMOUS_GOALS_SIMILARITY_THRESHOLD", "0.85"))
    )
    autonomous_goals_min_voi: float = field(
        default_factory=lambda: float(os.getenv("NEXUS_AUTONOMOUS_GOALS_MIN_VOI", "0.3"))
    )
    autonomous_goals_max_blast_radius: str = field(
        default_factory=lambda: os.getenv("NEXUS_AUTONOMOUS_GOALS_MAX_BLAST_RADIUS", "reversible")
    )
    # ---- Per-tenant daily quotas (P2). 0 = unlimited. ----
    quota_chat_per_day: int = field(default_factory=lambda: int(os.getenv("NEXUS_QUOTA_CHAT_PER_DAY", "0")))
    quota_tool_gen_per_day: int = field(
        default_factory=lambda: int(os.getenv("NEXUS_QUOTA_TOOL_GEN_PER_DAY", "0"))
    )
    quota_memories_per_day: int = field(
        default_factory=lambda: int(os.getenv("NEXUS_QUOTA_MEMORIES_PER_DAY", "0"))
    )
    # ---- Multi-modal (P3) ----
    stt_model: str = field(default_factory=lambda: os.getenv("NEXUS_STT_MODEL", "whisper-1"))
    tts_model: str = field(default_factory=lambda: os.getenv("NEXUS_TTS_MODEL", "tts-1"))
    tts_voice: str = field(default_factory=lambda: os.getenv("NEXUS_TTS_VOICE", "alloy"))
    # ---- Swarm (P4) ----
    swarm_max_workers: int = field(default_factory=lambda: int(os.getenv("NEXUS_SWARM_MAX_WORKERS", "5")))
    # ---- Chat history (history window) ----
    # File-backed JSON store for conversation sessions; empty or "memory" = ephemeral only.
    history_path: str = field(
        default_factory=lambda: os.getenv("NEXUS_HISTORY_PATH", "data/chat_history.json")
    )
    # ---- Dashboard state (workspace UI persistence) ----
    # Durable per-operator workspace state; empty or "memory" = ephemeral only.
    dashboard_state_path: str = field(
        default_factory=lambda: os.getenv("NEXUS_DASHBOARD_STATE_PATH", "data/dashboard_state.json")
    )
    # ---- Durable brain (the `memory` infra backend) ----
    # Directory that holds the JSON brain (memories + concept graph). Empty,
    # "memory" or "none" keeps the brain purely in-process (tests, ephemeral
    # deploys); anything else is a directory, relative paths resolved against
    # the repository root so the API finds the same brain whatever its CWD.
    memory_store_dir: str = field(
        default_factory=lambda: os.getenv("NEXUS_MEMORY_STORE_DIR", "data/memory_store")
    )
    # ---- Modern AI platform layer ----
    ai_guardrails_enabled: bool = field(
        default_factory=lambda: os.getenv("NEXUS_AI_GUARDRAILS_ENABLED", "true").lower()
        not in {"0", "false", "no", "off"}
    )
    ai_guardrail_redact_pii: bool = field(
        default_factory=lambda: os.getenv("NEXUS_AI_GUARDRAIL_REDACT_PII", "true").lower()
        not in {"0", "false", "no", "off"}
    )
    ai_feedback_path: str = field(
        default_factory=lambda: os.getenv("NEXUS_AI_FEEDBACK_PATH", "data/ai_feedback.json")
    )
    # ---- Autonomy run history (dream cycles + tool self-heal passes) ----
    # Durable JSON history; empty or "memory" keeps it process-local.
    autonomy_history_path: str = field(
        default_factory=lambda: os.getenv("NEXUS_AUTONOMY_HISTORY_PATH", "data/autonomy_history.json")
    )
    ai_quality_gate_enabled: bool = field(
        default_factory=lambda: os.getenv("NEXUS_AI_QUALITY_GATE_ENABLED", "true").lower()
        not in {"0", "false", "no", "off"}
    )
    ai_native_tool_calling_enabled: bool = field(
        default_factory=lambda: os.getenv("NEXUS_AI_NATIVE_TOOL_CALLING_ENABLED", "true").lower()
        not in {"0", "false", "no", "off"}
    )
    ai_quality_max_repairs: int = field(
        default_factory=lambda: max(0, min(5, int(os.getenv("NEXUS_AI_QUALITY_MAX_REPAIRS", "3"))))
    )
    # ---- Tool budget ----
    # How many tools the model sees in one turn, how many of them may be
    # picked because the request named their capability, and how many tool
    # calls one turn may make before it has to report.
    max_tools_per_turn: int = field(default_factory=lambda: max(1, _env_int("NEXUS_MAX_TOOLS_PER_TURN", 48)))
    max_matched_tools: int = field(default_factory=lambda: max(1, _env_int("NEXUS_MAX_MATCHED_TOOLS", 16)))
    max_tool_calls_per_turn: int = field(
        default_factory=lambda: max(1, _env_int("NEXUS_MAX_TOOL_CALLS_PER_TURN", 600))
    )
    max_react_iterations: int = field(
        default_factory=lambda: max(1, _env_int("NEXUS_MAX_REACT_ITERATIONS", 200))
    )
    ai_default_effort: str = field(default_factory=lambda: os.getenv("NEXUS_AI_DEFAULT_EFFORT", "auto"))
    # ---- Extended Thinking (P2+) ----
    ai_thinking_enabled: bool = field(
        default_factory=lambda: os.getenv("NEXUS_AI_THINKING_ENABLED", "true").lower()
        not in {"0", "false", "no", "off"}
    )
    ai_thinking_effort_levels: list = field(
        default_factory=lambda: [
            e.strip()
            for e in os.getenv("NEXUS_AI_THINKING_EFFORT_LEVELS", "low,medium,high").split(",")
            if e.strip()
        ]
    )
    ai_thinking_max_tokens: int = field(
        default_factory=lambda: int(os.getenv("NEXUS_AI_THINKING_MAX_TOKENS", "4096"))
    )
    ai_thinking_budget_tokens: int = field(
        default_factory=lambda: int(os.getenv("NEXUS_AI_THINKING_BUDGET_TOKENS", "8192"))
    )
    ai_thinking_separate_block: bool = field(
        default_factory=lambda: os.getenv("NEXUS_AI_THINKING_SEPARATE_BLOCK", "true").lower()
        not in {"0", "false", "no", "off"}
    )
    # ---- Plugins ----
    plugins_dir: str = field(default_factory=lambda: os.getenv("NEXUS_PLUGINS_DIR", "plugins"))
    # ---- Sandbox (P1 security) ----
    sandbox_backend: str = field(default_factory=lambda: os.getenv("NEXUS_SANDBOX_BACKEND", "docker"))
    # ---- Observability (P2) ----
    otel_enabled: bool = field(
        default_factory=lambda: os.getenv("NEXUS_OTEL_ENABLED", "false").lower() == "true"
    )
    # ---- Infrastructure backend ----
    # "external" = Redis/Qdrant/Neo4j/OpenAI-embed (production).
    # "memory"   = fully in-process adapters (offline dreaming, evals, demos).
    infra_backend: str = field(default_factory=lambda: os.getenv("NEXUS_INFRA_BACKEND", "external").lower())

    # ---- OSINT search backends ----
    # SearXNG instance for advanced open-source intelligence (fallback for DuckDuckGo).
    searxng_url: str | None = field(
        default_factory=lambda: os.getenv("SEARXNG_URL") or os.getenv("NEXUS_SEARXNG_URL")
    )
    searxng_api_key: str | None = field(
        default_factory=lambda: os.getenv("SEARXNG_API_KEY") or os.getenv("NEXUS_SEARXNG_API_KEY")
    )


class Container:
    """Composition root - wires all adapters into the use cases."""

    def __init__(self, config: Config | None = None) -> None:
        self.config = config or Config()
        self._started = False
        self._shutdown = False
        self._neo4j_schema_ready = False

        # ---- Security / observability (P1) ----
        self.secrets: SecretStore = self._build_secret_store()
        self._resolve_secrets_into_config()
        self.authenticator: Authenticator = self._build_authenticator()
        self.auth_provider: AuthProvider = self._build_auth_provider()
        self.token_service_hs256: HS256TokenService = self._build_token_service_hs256()
        self.token_service_jwt: JWTTokenService = self._build_token_service_jwt()
        self.tracer: Tracer = self._build_tracer()
        self.metrics: Metrics = self._build_metrics()
        self.cost_tracker: CostTracker = self._build_cost_tracker()
        self.prompt_store: PromptStore = self._build_prompt_store()
        self.prompt_cache: PromptCache = self._build_prompt_cache()
        self.agent_telemetry = self._build_agent_telemetry()
        self.rate_limiter: RateLimiter = self._build_rate_limiter()
        self.quota: QuotaService = self._build_quota()

        # ---- Observability / dashboard (P5) ----
        self.activity_feed: ActivityFeed = self._build_activity_feed()

        # ---- Ports (concrete adapters chosen here) ----
        self.event_bus: EventBus = self._build_event_bus()
        self.embedder: EmbeddingProvider = self._build_embedder()
        self.nim_provider = self._build_nim_provider()
        self.llm: LLMProvider = self._build_llm()
        self.background_llm: LLMProvider = self._build_background_llm()
        self.speech_to_text: SpeechToText = self._build_speech_to_text()
        self.text_to_speech: TextToSpeech = self._build_text_to_speech()
        self.sandbox: Sandbox = self._build_sandbox()
        self.memory_repo: MemoryRepository = self._build_memory_repo()
        self.synapse: SynapseConfig = SynapseConfig()
        self.concept_repo: ConceptRepository = self._build_concept_repo()
        self.workspace_repo: WorkspaceRepository = self._build_workspace_repo()
        self.project_repository: ProjectRepository = self._build_project_repository()
        self.working_memory: ShortTermMemory = self._build_working_memory()
        self.history_store = self._build_history_store()
        self.dashboard_state_store = self._build_dashboard_state_store()
        self.ai_feedback_store = self._build_ai_feedback_store()
        self.autonomy_run_store = self._build_autonomy_run_store()
        self.ai_guardrail_policy = self._build_guardrail_policy()
        self.ai_execution_config = self._build_ai_execution_config()
        self.tool_registry: ToolRegistry = self._build_tool_registry()
        self.plugin_registry: PluginRegistry = self._build_plugin_registry()
        self.mcp_server = self._build_mcp_server()
        self.agent_card_service = self._build_agent_card_service()
        self.skill_service = self._build_skill_service()
        self._wire_skill_card_source()
        self.trust_boundary = self._build_trust_boundary()
        self.computer_use = self._build_computer_use()
        self.repo_search = self._build_repo_search()
        self.graph_index = self._build_graph_index()
        self.memory_scoring = self._build_memory_scoring()
        self._mcp_clients = self._build_mcp_clients()
        self.deployer: DeploymentProvider | None = self._build_deployer()
        self.goal_repo: GoalRepository = self._build_goal_repo()
        self.autonomy_policy: AutonomyPolicy = self._build_autonomy_policy()
        self.executor: ToolExecutor = self._build_executor()
        self.column_registry: CorticalColumnRegistry = self._build_column_registry()
        self.policy_store: ActionPolicyStore = self._build_policy_store()
        self.agent_repo: AgentRepository = self._build_agent_repo()
        self.swarm_repo: SwarmRepository = self._build_swarm_repo()

        # ---- Warm workspace pool (isolated checkouts for agent commands) ----
        self.workspace_sandbox: WorkspaceSandbox = self._build_workspace_sandbox()
        self.workspace_pool = self._build_workspace_pool()

        # ---- Process Supervisor ----
        self.process_supervisor: ProcessSupervisorPort = self._build_process_supervisor()

        # ---- Use cases (application) ----
        if self.config.infra_backend != "memory":
            from nexus.infrastructure.adapters.persistence.redis_clarification_store import (
                RedisClarificationStore,
            )

            self.clarification_store: ClarificationStore = RedisClarificationStore(
                redis_url=f"redis://{self.config.redis_host}:{self.config.redis_port}"
            )
        else:
            from nexus.infrastructure.adapters.inmemory.clarification_store import (
                InMemoryClarificationStore,
            )

            self.clarification_store = InMemoryClarificationStore()
        self.session_manager = SessionManager(
            self.working_memory,
            conversation_store=self.history_store,
        )
        self.process_message = ProcessMessageUseCase(
            llm=self.llm,
            memory_repo=self.memory_repo,
            concept_repo=self.concept_repo,
            working_memory=self.working_memory,
            tools=self.tool_registry,
            executor=self.executor,
            event_bus=self.event_bus,
            session_manager=self.session_manager,
            tracer=self.tracer,
            metrics=self.metrics,
            guardrail_policy=self.ai_guardrail_policy,
            quality_gate_enabled=self.ai_execution_config["quality_gate_enabled"],
            native_tool_calling_enabled=self.ai_execution_config["native_tool_calling_enabled"],
            quality_max_repairs=self.ai_execution_config["quality_max_repairs"],
            max_tools_per_turn=self.ai_execution_config["max_tools_per_turn"],
            max_matched_tools=self.ai_execution_config["max_matched_tools"],
            max_tool_calls_per_turn=self.ai_execution_config["max_tool_calls_per_turn"],
            max_react_iterations=self.ai_execution_config["max_react_iterations"],
            workspace_repo=self.workspace_repo,
            project_repository=self.project_repository,
            cost_tracker=self.cost_tracker,
            prompt_store=self.prompt_store,
            prompt_cache=self.prompt_cache,
            policy_store=self.policy_store,
            skill_service=self.skill_service,
            clarification_store=self.clarification_store,
        )
        # A second cortex instance bound to the background LLM, so autonomous
        # steps run on the cheap/local provider instead of the interactive one.
        self.background_process_message = ProcessMessageUseCase(
            llm=self.background_llm,
            memory_repo=self.memory_repo,
            concept_repo=self.concept_repo,
            working_memory=self.working_memory,
            tools=self.tool_registry,
            executor=self.executor,
            event_bus=self.event_bus,
            session_manager=self.session_manager,
            workspace_repo=self.workspace_repo,
            project_repository=self.project_repository,
            tracer=self.tracer,
            metrics=self.metrics,
            guardrail_policy=self.ai_guardrail_policy,
            quality_gate_enabled=self.ai_execution_config["quality_gate_enabled"],
            native_tool_calling_enabled=self.ai_execution_config["native_tool_calling_enabled"],
            quality_max_repairs=self.ai_execution_config["quality_max_repairs"],
            max_tools_per_turn=self.ai_execution_config["max_tools_per_turn"],
            max_matched_tools=self.ai_execution_config["max_matched_tools"],
            max_tool_calls_per_turn=self.ai_execution_config["max_tool_calls_per_turn"],
            max_react_iterations=self.ai_execution_config["max_react_iterations"],
            cost_tracker=self.cost_tracker,
            policy_store=self.policy_store,
            skill_service=self.skill_service,
            clarification_store=self.clarification_store,
        )
        # Subconscious + dreaming loops use the background (local/cheap) LLM.
        self.entity_synthesis = EntitySynthesisUseCase(
            self.background_llm, self.concept_repo, self.memory_repo, self.event_bus
        )
        self.pattern_detection = PatternDetectionUseCase(
            self.background_llm, self.memory_repo, self.event_bus
        )
        self.dream_session = DreamSessionUseCase(
            llm=self.background_llm,
            memory_repo=self.memory_repo,
            concept_repo=self.concept_repo,
            working_memory=self.working_memory,
            sandbox=self.sandbox,
            executor=self.executor,
            synapse=self.synapse,
            event_bus=self.event_bus,
            tracer=self.tracer,
            metrics=self.metrics,
        )
        self.tool_generator = GenerateToolUseCase(
            llm=self.llm,
            sandbox=self.sandbox,
            registry=self.tool_registry,
            executor=self.executor,
            deployer=self.deployer,
        )
        self.self_heal = SelfHealUseCase(
            self.tool_registry,
            self.tool_generator,
            policy=self.autonomy_policy,
            tenant_id="default",
        )
        self.rl_strategy = RLStrategySelector(self.policy_store)

        # ---- Process Supervisor Use Cases ----
        from nexus.application.process.use_cases import (
            CleanupExitedUseCase,
            GetProcessLogsUseCase,
            GetProcessUseCase,
            GetSessionInfoUseCase,
            HealthCheckUseCase,
            ListProcessesUseCase,
            ReapAllUseCase,
            ReapSessionUseCase,
            SpawnProcessUseCase,
            TerminateProcessUseCase,
        )

        self.health_check = HealthCheckUseCase(self.process_supervisor)
        self.spawn_process = SpawnProcessUseCase(self.process_supervisor)
        self.list_processes = ListProcessesUseCase(self.process_supervisor)
        self.get_process = GetProcessUseCase(self.process_supervisor)
        self.get_process_logs = GetProcessLogsUseCase(self.process_supervisor)
        self.terminate_process = TerminateProcessUseCase(self.process_supervisor)
        self.reap_session = ReapSessionUseCase(self.process_supervisor)
        self.reap_all = ReapAllUseCase(self.process_supervisor)
        self.get_session_info = GetSessionInfoUseCase(self.process_supervisor)
        self.cleanup_exited = CleanupExitedUseCase(self.process_supervisor)

        # ---- Autonomous goals (P2) ----
        from nexus.application.autonomy.goal_check_runner import GoalCheckRunnerUseCase
        from nexus.application.autonomy.goal_pivot import GoalPivotUseCase, LLMPivotProposer
        from nexus.application.autonomy.goal_screener import GoalScreener
        from nexus.application.autonomy.goal_shadow import GoalShadowUseCase
        from nexus.application.autonomy.goals import CreateGoalFromProposalUseCase
        from nexus.infrastructure.adapters.autonomy.executor import CortexStepExecutor

        self.create_goal = CreateGoalUseCase(self.goal_repo, max_active=self.config.goals_max_active)
        self.create_goal_from_proposal = CreateGoalFromProposalUseCase(
            self.goal_repo, max_active=self.config.goals_max_active
        )
        self.approve_goal = ApproveGoalUseCase(self.goal_repo)
        self.cancel_goal = CancelGoalUseCase(self.goal_repo)
        self.list_goals = ListGoalsUseCase(self.goal_repo)
        self.get_goal = GetGoalUseCase(self.goal_repo)

        # Check runner (executable verification)
        self.goal_check_runner = GoalCheckRunnerUseCase(
            sandbox=self.sandbox,
            tool_executor=self.executor,
        )

        # Autonomous goal formation (P2+) - REAL implementation
        if self.config.autonomous_goals_enabled:
            # Screener: gates proposals before they become active
            self.goal_screener = GoalScreener(
                goal_repo=self.goal_repo,
                memory_repo=self.memory_repo,
                embedder=self.embedder,
                similarity_threshold=self.config.autonomous_goals_similarity_threshold,
                min_voi_score=self.config.autonomous_goals_min_voi,
                max_blast_radius=self.config.autonomous_goals_max_blast_radius,
            )

            # Shadow mode: evaluation without execution
            self.goal_shadow = GoalShadowUseCase(
                check_runner=self.goal_check_runner,
                goal_repo=self.goal_repo,
                event_bus=self.event_bus,
                enabled=self.config.autonomous_goals_shadow_mode,
            )

            # Pivot: supersedes stalled goals
            self.pivot_proposer = LLMPivotProposer(llm=self.background_llm)
            self.goal_pivot = GoalPivotUseCase(
                goal_repo=self.goal_repo,
                pivot_proposer=self.pivot_proposer,
                event_bus=self.event_bus,
            )

            # Check-based evaluation with pivot integration
            self.goal_evaluation_use_case = GoalEvaluationUseCase(
                repo=self.goal_repo,
                check_runner=self.goal_check_runner,
                pivot_use_case=self.goal_pivot,
            )

            # Autonomy loop with check-based evaluation
            self.autonomy_loop = AutonomyLoopUseCase(
                self.goal_repo,
                self.autonomy_policy,
                CortexStepExecutor(self.background_process_message),
                evaluator=self.goal_evaluation_use_case,
                evaluation_interval_steps=5,
            )

            # Pattern-based goal generator (only source enabled by default)
            if self.config.autonomous_goals_source_patterns:
                from nexus.application.autonomy.goal_generator import GoalGeneratorUseCase

                self.goal_generator = GoalGeneratorUseCase(
                    llm=self.background_llm,
                    pattern_detection=self.pattern_detection,
                    dream_session=self.dream_session,
                    entity_synthesis=self.entity_synthesis,
                    event_bus=self.event_bus,
                    memory_repo=self.memory_repo,
                )
            else:
                self.goal_generator = None

            # Autonomous cycle with budget share enforcement
            if self.goal_generator:
                from nexus.application.autonomy.goal_generator import AutonomousGoalCycleUseCase

                self.autonomous_goal_cycle = AutonomousGoalCycleUseCase(
                    goal_generator=self.goal_generator,
                    create_goal_use_case=self.create_goal,
                    event_bus=self.event_bus,
                    max_auto_goals_per_cycle=self.config.autonomous_goals_max_per_cycle,
                )
            else:
                self.autonomous_goal_cycle = None
        else:
            self.goal_screener = None
            self.goal_shadow = None
            self.goal_pivot = None
            self.pivot_proposer = None
            self.goal_evaluation_use_case = None
            self.autonomy_loop = AutonomyLoopUseCase(
                self.goal_repo,
                self.autonomy_policy,
                CortexStepExecutor(self.background_process_message),
            )
            self.goal_generator = None
            self.autonomous_goal_cycle = None

        # ---- Swarm (P4) ----
        from nexus.application.swarm.swarm import (
            CreateSwarmUseCase,
            GetAgentUseCase,
            GetSwarmUseCase,
            ListAgentsUseCase,
            ListSwarmsUseCase,
            RegisterAgentUseCase,
            SwarmCoordinatorUseCase,
        )
        from nexus.domain.value_objects.budget_escrow import BudgetEscrow
        from nexus.infrastructure.adapters.swarm.executor import SwarmAgentExecutor

        self.register_agent = RegisterAgentUseCase(self.agent_repo)
        self.list_agents = ListAgentsUseCase(self.agent_repo)
        self.get_agent = GetAgentUseCase(self.agent_repo)
        self.create_swarm = CreateSwarmUseCase(self.swarm_repo, self.agent_repo)
        self.list_swarms = ListSwarmsUseCase(self.swarm_repo)
        self.get_swarm = GetSwarmUseCase(self.swarm_repo)
        self.swarm_agent_executor = SwarmAgentExecutor(
            self.process_message,
            self.tool_registry,
            plugin_registry=self.plugin_registry,
            budget=BudgetEscrow(tokens=2_000_000, tool_calls=2_000),
        )
        self.swarm_coordinator = SwarmCoordinatorUseCase(
            self.swarm_repo,
            self.agent_repo,
            self.swarm_agent_executor,
            max_workers=self.config.swarm_max_workers,
        )

        # ---- Subcortex control loops ----
        self.thalamus = ThalamicGatingUseCase(self.column_registry, self.event_bus)
        self.basal_ganglia = BasalGangliaUseCase(self.column_registry, self.policy_store, self.event_bus)
        self.amygdala = AmygdalaUseCase(self.event_bus)

        # Cycle store for idempotent autonomous cycles
        if self.config.infra_backend != "memory":
            from nexus.infrastructure.adapters.persistence.redis_cycle_store import RedisCycleStore

            self.cycle_store = RedisCycleStore(
                redis_url=f"redis://{self.config.redis_host}:{self.config.redis_port}"
            )
        else:
            from nexus.infrastructure.adapters.autonomy.cycle_store import InMemoryCycleStore

            self.cycle_store = InMemoryCycleStore()

        self.subconscious = SubconsciousCoordinator(
            event_bus=self.event_bus,
            entity_synthesis=self.entity_synthesis,
            pattern_detection=self.pattern_detection,
            dream_session=self.dream_session,
            autonomous_goal_cycle=self.autonomous_goal_cycle,
            goal_repo=self.goal_repo,
            autonomy_budget_share_pct=self.config.autonomous_goals_budget_share_pct,
            dream_hour=int(os.getenv("NEXUS_DREAM_HOUR", "3")),
            pattern_interval_seconds=int(os.getenv("NEXUS_PATTERN_INTERVAL_SECONDS", "1800")),
            thalamus=self.thalamus,
            basal_ganglia=self.basal_ganglia,
            amygdala=self.amygdala,
            cycle_store=self.cycle_store,
        )

    # ------------------------------------------------------------------ #
    #  Adapter factories - the only place technology is decided
    # ------------------------------------------------------------------ #

    def _build_secret_store(self) -> SecretStore:
        from nexus.infrastructure.adapters.security.secrets import (
            ChainedSecretStore,
            EnvSecretStore,
            JsonFileSecretStore,
            VaultSecretStore,
        )

        backend = os.getenv("NEXUS_SECRET_BACKEND", "env")
        if backend.startswith("json:"):
            path = backend.split(":", 1)[1].strip()
            return ChainedSecretStore([EnvSecretStore(), JsonFileSecretStore(path)])
        if backend == "vault" or backend.startswith("vault:"):
            vault_path = backend.split(":", 1)[1].strip() if ":" in backend else None
            return ChainedSecretStore([EnvSecretStore(), VaultSecretStore(secret_path=vault_path)])
        return EnvSecretStore()

    def _resolve_secrets_into_config(self) -> None:
        for env_name, attr in (
            ("OPENAI_API_KEY", "openai_api_key"),
            ("NVIDIA_API_KEY", "nvidia_api_key"),
            ("NIM_API_KEY", "nvidia_api_key"),
            ("NEO4J_PASSWORD", "neo4j_password"),
            ("NEXUS_WEBHOOK_URL", "webhook_url"),
        ):
            value = self.secrets.get(env_name)
            if value:
                setattr(self.config, attr, value)
        raw_keys = self.secrets.get("NEXUS_API_KEYS")
        if raw_keys:
            parsed: dict = {}
            if isinstance(raw_keys, str):
                try:
                    candidate = json.loads(raw_keys)
                    if isinstance(candidate, dict):
                        parsed = candidate
                except json.JSONDecodeError:
                    logger.warning("NEXUS_API_KEYS secret value is not valid JSON; ignoring")
            elif isinstance(raw_keys, dict):
                parsed = raw_keys
            if parsed:
                merged = dict(self.config.api_keys)
                merged.update(parsed)
                self.config.api_keys = merged

    def _build_authenticator(self) -> Authenticator:
        from nexus.infrastructure.adapters.auth.api_key_authenticator import ApiKeyAuthenticator

        return ApiKeyAuthenticator(self.config.api_keys)

    def _build_token_service_hs256(self) -> HS256TokenService:
        from nexus.infrastructure.auth.token_service import HS256TokenService

        return HS256TokenService()

    def _build_token_service_jwt(self) -> JWTTokenService:
        from nexus.infrastructure.auth.token_service import JWTTokenService

        return JWTTokenService()

    def _build_auth_provider(self) -> AuthProvider:
        from nexus.infrastructure.auth.mfa import MFAService
        from nexus.infrastructure.auth.permissions import EnterprisePermissionService
        from nexus.infrastructure.auth.provider import EnterpriseAuthProvider

        if self.config.infra_backend != "memory":
            from nexus.infrastructure.auth.redis_repositories import (
                RedisAPIKeyRepository,
                RedisAuditLogRepository,
                RedisOrganizationMemberRepository,
                RedisOrganizationRepository,
                RedisProjectMemberRepository,
                RedisProjectRepository,
                RedisSessionRepository,
                RedisUserRepository,
            )

            redis_url = f"redis://{self.config.redis_host}:{self.config.redis_port}"
            user_repo: Any = RedisUserRepository(redis_url=redis_url)
            org_repo: Any = RedisOrganizationRepository(redis_url=redis_url)
            org_member_repo: Any = RedisOrganizationMemberRepository(redis_url=redis_url)
            project_repo: Any = RedisProjectRepository(redis_url=redis_url)
            project_member_repo: Any = RedisProjectMemberRepository(redis_url=redis_url)
            api_key_repo: Any = RedisAPIKeyRepository(redis_url=redis_url)
            session_repo: Any = RedisSessionRepository(redis_url=redis_url)
            audit_repo: Any = RedisAuditLogRepository(redis_url=redis_url)
        else:
            from nexus.infrastructure.auth.repositories import (
                InMemoryAPIKeyRepository,
                InMemoryAuditLogRepository,
                InMemoryOrganizationMemberRepository,
                InMemoryOrganizationRepository,
                InMemoryProjectMemberRepository,
                InMemoryProjectRepository,
                InMemorySessionRepository,
                InMemoryUserRepository,
            )

            user_repo = InMemoryUserRepository()
            org_repo = InMemoryOrganizationRepository()
            org_member_repo = InMemoryOrganizationMemberRepository()
            project_repo = InMemoryProjectRepository()
            project_member_repo = InMemoryProjectMemberRepository()
            api_key_repo = InMemoryAPIKeyRepository()
            session_repo = InMemorySessionRepository()
            audit_repo = InMemoryAuditLogRepository()

        token_service = self._build_token_service_hs256()
        permission_service = EnterprisePermissionService(org_member_repo)
        mfa_service = MFAService()

        return EnterpriseAuthProvider(
            user_repo=user_repo,
            org_repo=org_repo,
            org_member_repo=org_member_repo,
            project_repo=project_repo,
            project_member_repo=project_member_repo,
            api_key_repo=api_key_repo,
            session_repo=session_repo,
            audit_repo=audit_repo,
            token_service=token_service,
            permission_service=permission_service,
            mfa_service=mfa_service,
        )

    def _build_tracer(self) -> Tracer:
        if self.config.otel_enabled:
            try:
                from nexus.infrastructure.adapters.observability.opentelemetry import OTELTracer

                return OTELTracer()
            except Exception:
                pass
        from nexus.infrastructure.adapters.observability.observability import LoggingTracer

        return LoggingTracer()

    def _build_metrics(self) -> Metrics:
        if self.config.otel_enabled:
            try:
                from nexus.infrastructure.adapters.observability.opentelemetry import OTELMetrics

                return OTELMetrics()
            except Exception:
                pass
        from nexus.infrastructure.adapters.observability.observability import InMemoryMetrics

        return InMemoryMetrics()

    def _build_cost_tracker(self) -> CostTracker:
        """Token/cost accounting; real provider counts only."""
        if self.config.infra_backend != "memory":
            from nexus.infrastructure.adapters.persistence.redis_cost_tracker import RedisCostTracker

            return RedisCostTracker(redis_url=f"redis://{self.config.redis_host}:{self.config.redis_port}")
        from nexus.infrastructure.adapters.persistence.inmemory_cost_tracker import InMemoryCostTracker

        return InMemoryCostTracker()

    def _build_prompt_store(self) -> PromptStore:
        """Prompt version store, seeded with the built-in prompts."""
        from nexus.application.cortex.react_prompt import (
            REACT_CASUAL_PROMPT,
            REACT_CASUAL_PROMPT_NAME,
            REACT_PROMPT_NAME,
            REACT_SYSTEM_PROMPT,
        )

        if self is not None and self.config.infra_backend != "memory":
            from nexus.infrastructure.adapters.persistence.redis_prompt_store import RedisPromptStore

            store = RedisPromptStore(redis_url=f"redis://{self.config.redis_host}:{self.config.redis_port}")
        else:
            from nexus.infrastructure.adapters.persistence.inmemory_prompt_store import (
                InMemoryPromptStore,
            )

            store = InMemoryPromptStore()
        store.seed(REACT_PROMPT_NAME, REACT_SYSTEM_PROMPT)
        # Casual turns resolve a different selector; seeding it here keeps the
        # version store authoritative for both instead of only for work turns.
        store.seed(REACT_CASUAL_PROMPT_NAME, REACT_CASUAL_PROMPT)
        return store

    def _build_prompt_cache(self) -> PromptCache:
        """Prompt-prefix cache (Redis in external mode, bounded LRU in memory)."""
        if self.config.infra_backend != "memory":
            from nexus.infrastructure.adapters.persistence.redis_prompt_cache import RedisPromptCache

            return RedisPromptCache(redis_url=f"redis://{self.config.redis_host}:{self.config.redis_port}")
        from nexus.infrastructure.adapters.persistence.inmemory_prompt_cache import InMemoryPromptCache

        return InMemoryPromptCache()

    def _build_activity_feed(self) -> ActivityFeed:
        if self.config.infra_backend != "memory":
            from nexus.infrastructure.adapters.persistence.redis_activity_feed import RedisActivityFeed

            return RedisActivityFeed(redis_url=f"redis://{self.config.redis_host}:{self.config.redis_port}")
        from nexus.infrastructure.adapters.observability.activity_feed import InMemoryActivityFeed

        return InMemoryActivityFeed()

    def _build_rate_limiter(self) -> RateLimiter:
        if self.config.infra_backend == "memory":
            from nexus.infrastructure.adapters.security.in_memory_rate_limiter import InMemoryRateLimiter

            return InMemoryRateLimiter()

        from nexus.infrastructure.adapters.security.redis_rate_limiter import RedisRateLimiter

        redis_url = f"redis://{self.config.redis_host}:{self.config.redis_port}"
        return RedisRateLimiter(redis_url=redis_url, fail_closed=self.config.rate_limiter_fail_closed)

    def _build_quota(self) -> QuotaService:
        from nexus.infrastructure.adapters.security.quota_service import RateLimitQuota

        limits = {
            "chat": self.config.quota_chat_per_day,
            "tool_gen": self.config.quota_tool_gen_per_day,
            "memories": self.config.quota_memories_per_day,
        }
        return RateLimitQuota(self.rate_limiter, limits)

    def _build_event_bus(self) -> EventBus:
        if self.config.infra_backend == "memory":
            from nexus.infrastructure.adapters.eventbus.in_memory_event_bus import InMemoryEventBus

            return InMemoryEventBus()
        from nexus.infrastructure.adapters.eventbus.redis_event_bus import RedisEventBus

        return RedisEventBus(host=self.config.redis_host, port=self.config.redis_port)

    def _build_embedder(self) -> EmbeddingProvider:
        if self.config.infra_backend == "memory":
            from nexus.infrastructure.adapters.inmemory.embedder import InMemoryEmbedder

            return InMemoryEmbedder(dimension=self.config.embedding_dimension)

        from nexus.infrastructure.adapters.embedding.openai_embedder import OpenAIEmbedder

        return OpenAIEmbedder(
            api_key=self.config.openai_api_key,
            model=self.config.embedding_model,
            dimension=self.config.embedding_dimension,
            base_url=self.config.embedding_base_url,
        )

    def _build_nim_provider(self):
        from nexus.infrastructure.adapters.llm.nvidia_nim_provider import NvidiaNimProvider

        return NvidiaNimProvider(
            api_key=self.config.nvidia_api_key,
            model=self.config.nim_model,
            base_url=self.config.nim_base_url,
            default_max_tokens=self.config.llm_max_tokens,
        )

    def _build_agent_telemetry(self):
        from nexus.infrastructure.adapters.observability.agent_telemetry import (
            bind_global_agent_telemetry,
        )

        # Routes/scripts use the process-global telemetry; the container must
        # expose that same instance or /metrics can render an empty split-brain.
        return bind_global_agent_telemetry(
            metrics=self.metrics,
            tracer=self.tracer,
            enabled=self.config.otel_enabled,
        )

    def _build_llm(self) -> LLMProvider:
        if self.config.llm_provider in ("nvidia", "nim"):
            return self.nim_provider

        from nexus.infrastructure.adapters.llm.openai_provider import OpenAIProvider

        provider_name = (self.config.llm_provider or "").lower()
        if provider_name in ("auto", "local", "lmstudio", "ollama", "openai-compatible"):
            base_url = self.config.llm_base_url or "http://127.0.0.1:1234/v1"
            api_key = self.config.openai_api_key or "local-no-key"
        else:
            base_url = self.config.llm_base_url
            api_key = self.config.openai_api_key

        primary: LLMProvider = OpenAIProvider(
            api_key=api_key,
            model=self.config.llm_model,
            base_url=base_url,
            default_max_tokens=self.config.llm_max_tokens,
        )
        if os.environ.get("NEXUS_MODEL_ROUTING", "").lower() in ("1", "true", "yes"):
            from nexus.infrastructure.adapters.llm.routing_provider import (
                RoutingProvider,
                TokenBudgetMiddleware,
                build_local_tier,
            )

            local_high, local_low = build_local_tier()
            routed: LLMProvider = RoutingProvider(
                primary=primary,
                local_high=local_high,
                local_low=local_low,
                telemetry=self.agent_telemetry,
            )
            ledger = Path(os.environ.get("NEXUS_TOKEN_BUDGET_LEDGER", "token_budget_ledger.json"))
            return TokenBudgetMiddleware(
                inner=routed,
                fallback=local_low,
                ledger_path=ledger,
                daily_budget=int(os.environ.get("NEXUS_DAILY_TOKEN_BUDGET", "500000")),
            )
        return primary

    def _build_background_llm(self) -> LLMProvider:
        from nexus.infrastructure.adapters.llm.openai_provider import OpenAIProvider

        background_model = self.config.background_llm_model or self.config.llm_model
        background_base_url = self.config.background_llm_base_url or self.config.llm_base_url
        return OpenAIProvider(
            api_key=(self.config.background_llm_api_key or self.config.openai_api_key or "local-no-key"),
            model=background_model,
            base_url=background_base_url,
        )

    def _build_speech_to_text(self) -> SpeechToText:
        from nexus.infrastructure.adapters.speech.openai_speech import OpenAISpeechToText

        return OpenAISpeechToText(api_key=self.config.openai_api_key, model=self.config.stt_model)

    def _build_text_to_speech(self) -> TextToSpeech:
        from nexus.infrastructure.adapters.speech.openai_speech import OpenAITextToSpeech

        return OpenAITextToSpeech(
            api_key=self.config.openai_api_key,
            model=self.config.tts_model,
            default_voice=self.config.tts_voice,
        )

    def _build_sandbox(self) -> Sandbox:
        if self.config.sandbox_backend != "subprocess":
            backend = (self.config.sandbox_backend or "docker").strip().lower()
            if backend == "remote":
                from nexus.infrastructure.adapters.sandbox.remote_sandbox import RemoteSandbox

                return RemoteSandbox()
            if backend in ("fast", "rust", "native"):
                from nexus.infrastructure.adapters.sandbox.fast_sandbox import FastSandbox

                if FastSandbox.available():
                    return FastSandbox.from_env()
                logger.warning(
                    "NEXUS_SANDBOX_BACKEND=%s requested but the native fast exec binary "
                    "is missing; falling back to SubprocessSandbox. Build it with "
                    "`python scripts/build_native.py`.",
                    backend,
                )
                from nexus.infrastructure.adapters.sandbox.subprocess_sandbox import (
                    SubprocessSandbox,
                )

                return SubprocessSandbox()
            backend_env = os.getenv("NEXUS_SANDBOX_BACKEND")
            socket_available = Path("/var/run/docker.sock").exists()

            if backend_env is None and not socket_available:
                logger.warning(
                    "================================================================================\n"
                    "LOUD WARNING: Hardened Docker sandbox is the default backend, but\n"
                    "/var/run/docker.sock is not accessible in this container and NEXUS_SANDBOX_BACKEND\n"
                    "is unset. Deliberately falling back to SubprocessSandbox.\n"
                    "To enable the hardened Docker sandbox in containers, activate the 'docker-sandbox'\n"
                    "profile (e.g., docker compose --profile docker-sandbox up) to mount the socket.\n"
                    "To silence this warning explicitly, set NEXUS_SANDBOX_BACKEND=subprocess.\n"
                    "================================================================================"
                )
                from nexus.infrastructure.adapters.sandbox.subprocess_sandbox import (
                    SubprocessSandbox,
                )

                return SubprocessSandbox()

            from nexus.infrastructure.adapters.sandbox.docker_sandbox import DockerSandbox

            return DockerSandbox()

        from nexus.infrastructure.adapters.sandbox.subprocess_sandbox import SubprocessSandbox

        return SubprocessSandbox()

    def _build_workspace_sandbox(self) -> WorkspaceSandbox:
        from nexus.infrastructure.adapters.workspace.git_worktree import GitWorktreeSandbox

        configured = os.getenv("NEXUS_WORKTREE_ROOT", "").strip()
        root = (
            Path(configured).expanduser() if configured else Path(tempfile.gettempdir()) / "nexus-worktrees"
        )
        return GitWorktreeSandbox(root)

    def _build_workspace_pool(self) -> WarmWorkerPool:
        repo = Path(os.getenv("NEXUS_WORKSPACE_ROOT", ".")).expanduser().resolve()
        return WarmWorkerPool(
            self.workspace_sandbox,
            WorkspaceSpec(repo=repo, ref="HEAD", label="agent"),
            max_workers=max(1, _env_int("NEXUS_WORKSPACE_POOL_SIZE", 2)),
        )

    def _build_memory_repo(self) -> MemoryRepository:
        if self.config.infra_backend == "memory":
            from nexus.infrastructure.adapters.inmemory.memory_repository import InMemoryMemoryRepository
            from nexus.infrastructure.adapters.persistence.json_memory_repository import (
                JsonMemoryRepository,
            )

            store = self._memory_store_file("memories.json")
            if store is None:
                return InMemoryMemoryRepository()
            return JsonMemoryRepository(path=store)

        from nexus.infrastructure.adapters.persistence.qdrant_memory_repository import QdrantMemoryRepository

        return QdrantMemoryRepository(
            host=self.config.qdrant_host,
            port=self.config.qdrant_port,
            embedder=self.embedder,
            shard_number=self.config.qdrant_shard_number,
            replication_factor=self.config.qdrant_replication_factor,
        )

    def _build_concept_repo(self) -> ConceptRepository:
        if self.config.infra_backend == "memory":
            from nexus.infrastructure.adapters.inmemory.concept_repository import InMemoryConceptRepository
            from nexus.infrastructure.adapters.persistence.json_concept_repository import (
                JsonConceptRepository,
            )

            store = self._memory_store_file("concepts.json")
            if store is None:
                return InMemoryConceptRepository(synapse=self.synapse)
            return JsonConceptRepository(path=store, synapse=self.synapse)

        from nexus.infrastructure.adapters.persistence.neo4j_concept_repository import Neo4jConceptRepository

        return Neo4jConceptRepository(
            uri=self.config.neo4j_uri,
            user=self.config.neo4j_user,
            password=self.config.neo4j_password,
            synapse=self.synapse,
        )

    def _memory_store_file(self, name: str) -> Path | None:
        """Where one file of the brain lives, or None for an ephemeral brain.

        A restart must not wipe what the user told the agent, so the `memory`
        backend keeps its state on disk by default. An explicit "memory" /
        "none" / empty value turns that off again for tests and ephemeral
        deploys - and so does pytest itself, which must never write into the
        operator's brain.
        """
        configured = (self.config.memory_store_dir or "").strip()
        if not configured or configured.lower() in {"memory", ":memory:", "none"}:
            return None
        if _UNDER_TEST:
            return None
        directory = Path(configured)
        if not directory.is_absolute():
            directory = Path(__file__).resolve().parents[4] / directory
        return directory / name

    def _build_workspace_repo(self) -> WorkspaceRepository:
        """Active tenant workspace selection."""
        if self.config.infra_backend != "memory":
            from nexus.infrastructure.adapters.persistence.redis_workspace_repository import (
                RedisWorkspaceRepository,
            )

            return RedisWorkspaceRepository(
                redis_url=f"redis://{self.config.redis_host}:{self.config.redis_port}"
            )
        from nexus.infrastructure.adapters.persistence.inmemory_workspace_repository import (
            InMemoryWorkspaceRepository,
        )

        return InMemoryWorkspaceRepository()

    def _build_project_repository(self) -> ProjectRepository:
        """Persistent project workspace store."""
        if self.config.infra_backend != "memory":
            from nexus.infrastructure.adapters.persistence.redis_project_repository import (
                RedisProjectRepository,
            )

            return RedisProjectRepository(
                redis_url=f"redis://{self.config.redis_host}:{self.config.redis_port}"
            )
        from nexus.infrastructure.adapters.persistence.inmemory_project_repository import (
            InMemoryProjectRepository,
        )

        return InMemoryProjectRepository()

    def _build_working_memory(self) -> ShortTermMemory:
        if self.config.infra_backend == "memory":
            from nexus.infrastructure.adapters.inmemory.short_term_memory import InMemoryShortTermMemory

            return InMemoryShortTermMemory()

        from nexus.infrastructure.adapters.persistence.redis_short_term_memory import RedisShortTermMemory

        return RedisShortTermMemory(host=self.config.redis_host, port=self.config.redis_port)

    def _build_history_store(self):
        """Conversation sessions for the history window.

        File-backed under ``NEXUS_HISTORY_PATH`` whenever a real path is
        configured — including the local ``memory`` infra backend, so the
        history window survives a backend restart in local development.
        An empty value or ``memory`` explicitly selects an ephemeral store.
        """
        from nexus.infrastructure.adapters.persistence.chat_history_store import ChatHistoryStore

        history_path = (self.config.history_path or "").strip()
        if not history_path or history_path.lower() in {"memory", ":memory:", "none"}:
            return ChatHistoryStore(path=None)
        return ChatHistoryStore(path=history_path)

    def _build_dashboard_state_store(self):
        """Per-operator workspace dashboard state.

        File-backed under ``NEXUS_DASHBOARD_STATE_PATH`` whenever a real path
        is configured, so layout and cockpit state follow the operator across
        restarts. An empty value or ``memory`` selects an ephemeral store.
        """
        from nexus.infrastructure.adapters.persistence.dashboard_state_store import (
            DashboardStateStore,
        )

        dashboard_path = (self.config.dashboard_state_path or "").strip()
        if not dashboard_path or dashboard_path.lower() in {"memory", ":memory:", "none"}:
            return DashboardStateStore(path=None)
        return DashboardStateStore(path=dashboard_path)

    def _build_ai_feedback_store(self):
        """Closed-loop response-quality feedback under ``NEXUS_AI_FEEDBACK_PATH``."""
        from nexus.infrastructure.adapters.persistence.ai_feedback_store import AIFeedbackStore

        feedback_path = (self.config.ai_feedback_path or "").strip()
        if not feedback_path or feedback_path.lower() in {"memory", ":memory:", "none"}:
            return AIFeedbackStore(path=None)
        return AIFeedbackStore(path=feedback_path)

    def _build_autonomy_run_store(self):
        """Durable dream/self-heal run history under ``NEXUS_AUTONOMY_HISTORY_PATH``."""
        from nexus.infrastructure.adapters.persistence.autonomy_run_store import AutonomyRunStore

        history_path = (self.config.autonomy_history_path or "").strip()
        if not history_path or history_path.lower() in {"memory", ":memory:", "none"}:
            return AutonomyRunStore(path=None)
        return AutonomyRunStore(path=history_path)

    def _build_guardrail_policy(self):
        from nexus.domain.value_objects.ai_guardrails import GuardrailPolicy

        return GuardrailPolicy(
            enabled=self.config.ai_guardrails_enabled,
            redact_pii=self.config.ai_guardrail_redact_pii,
        )

    def _build_ai_execution_config(self) -> AIExecutionConfig:
        return {
            "quality_gate_enabled": bool(self.config.ai_quality_gate_enabled),
            "native_tool_calling_enabled": bool(self.config.ai_native_tool_calling_enabled),
            "quality_max_repairs": max(0, min(5, int(self.config.ai_quality_max_repairs))),
            "default_effort": normalize_effort(self.config.ai_default_effort),
            # Tool budget
            "max_tools_per_turn": max(1, int(self.config.max_tools_per_turn)),
            "max_matched_tools": max(1, int(self.config.max_matched_tools)),
            "max_tool_calls_per_turn": max(1, int(self.config.max_tool_calls_per_turn)),
            "max_react_iterations": max(1, int(self.config.max_react_iterations)),
            # Extended Thinking
            "thinking_enabled": bool(self.config.ai_thinking_enabled),
            "thinking_effort_levels": list(self.config.ai_thinking_effort_levels),
            "thinking_max_tokens": int(self.config.ai_thinking_max_tokens),
            "thinking_budget_tokens": int(self.config.ai_thinking_budget_tokens),
            "thinking_separate_block": bool(self.config.ai_thinking_separate_block),
        }

    def _build_tool_registry(self) -> ToolRegistry:
        from nexus.infrastructure.adapters.execution.builtin_tools import (
            BuiltinToolRegistry,
            default_builtin_tools,
        )

        return BuiltinToolRegistry(default_builtin_tools())

    def _build_plugin_registry(self) -> PluginRegistry:
        from nexus.infrastructure.adapters.plugins.loader import InMemoryPluginRegistry

        return InMemoryPluginRegistry()

    def _build_mcp_server(self):
        from nexus.infrastructure.adapters.mcp.server import MCPServerAdapter

        return MCPServerAdapter(container=self, workspace_root=str(Path(__file__).resolve().parents[4]))

    def _build_agent_card_service(self):
        from nexus.application.a2a.agent_card_service import AgentCardService

        service = AgentCardService()
        key = self.config.agent_card_key
        if key:
            from nexus.domain.value_objects.jws import HS256Signer

            service = AgentCardService(signer=HS256Signer(key.encode("utf-8")))
        service.add_source(
            {
                "name": "nexus-core",
                "description": "Nexus brain: chat, tools, graph memory, autonomy loops",
                "url": "/v1",
                "version": "1.0",
                "capabilities": ["chat", "tools", "graph", "memory", "autonomy"],
            }
        )
        return service

    def _build_skill_service(self):
        from nexus.application.skills.skill_service import SkillService
        from nexus.infrastructure.adapters.skills.filesystem_skills import (
            FileSystemSkillRegistry,
            InMemorySkillRegistry,
        )

        root = self.config.skills_dir.strip()
        if not root or root.lower() in {"none", "off", "disabled"}:
            return SkillService(InMemorySkillRegistry())
        return SkillService(FileSystemSkillRegistry(root))

    def _wire_skill_card_source(self) -> None:
        """Advertise installed skills on the A2A agent card and /v1/a2a/skills."""
        skills = self.skill_service.list_skills()
        if not skills:
            return
        self.agent_card_service.add_source(
            {
                "name": "nexus-skills",
                "description": "Operator-installed skills from the NEXUS skill service",
                "url": "/v1/a2a/skills",
                "skills": [
                    {
                        "id": skill.name,
                        "name": skill.name,
                        "description": skill.description,
                        "inputSchema": {
                            "type": "object",
                            "properties": {tool: {"type": "boolean"} for tool in skill.allowed_tools},
                        },
                    }
                    for skill in skills
                ],
            }
        )

    def _build_trust_boundary(self):
        """The trust boundary: host verdicts pin actors, evidence cannot undo them."""
        from nexus.application.trust.trust_boundary import TrustBoundaryService

        return TrustBoundaryService(self.plugin_registry)

    def _build_computer_use(self):
        """The computer-use gate: desktop control, an approval, and a brake.

        The policy is fail-closed. ``NEXUS_COMPUTER_USE_ENABLED`` defaults to
        false, so out of the box the agent cannot touch the desktop at all,
        and even when it is enabled every action needs a human decision
        unless its kind is explicitly allow-listed.
        """
        from nexus.application.computer_use.computer_use_service import ComputerUseService
        from nexus.domain.value_objects.computer_use import ComputerActionKind, ComputerUsePolicy

        allowed: set[ComputerActionKind] = set()
        for raw in (self.config.computer_use_auto_approve or "").split(","):
            name = raw.strip().lower()
            if not name:
                continue
            try:
                allowed.add(ComputerActionKind(name))
            except ValueError:
                logger.warning("ignoring unknown computer-use auto-approve kind %r", raw)

        policy = ComputerUsePolicy(
            enabled=self.config.computer_use_enabled,
            auto_approve_kinds=frozenset(allowed),
            approval_timeout_seconds=self.config.computer_use_approval_timeout,
        )

        backend = (self.config.computer_use_backend or "windows").strip().lower()
        if backend in {"none", "off", "disabled"}:
            controller = _NullDesktopController()
        else:
            from nexus.infrastructure.adapters.desktop.windows_desktop_controller import (
                WindowsDesktopController,
            )

            controller = WindowsDesktopController()

        return ComputerUseService(controller, policy)

    def _build_repo_search(self):
        """Repository search behind the RepoSearchPort.

        The backend is chosen here and nowhere else: the application layer
        only ever sees the port, so swapping the reference TF-IDF adapter
        for a compiled or hosted core is a one-line change.
        """
        from nexus.application.retrieval.repo_search_service import RepoSearchService
        from nexus.infrastructure.adapters.search.tfidf_repo_search import TfidfRepoSearch

        backend = (self.config.repo_search_backend or "tfidf").strip().lower()
        if backend in ("native", "rust"):
            from nexus.infrastructure.adapters.search.native_repo_search import (
                NativeTfidfRepoSearch,
            )

            return RepoSearchService(NativeTfidfRepoSearch())
        if backend != "tfidf":
            logger.warning("unknown repo-search backend %r - using tfidf", backend)
        return RepoSearchService(TfidfRepoSearch())

    def _build_graph_index(self):
        """Graph indexing behind the GraphIndexPort."""
        from nexus.application.retrieval.graph_index_service import GraphIndexService
        from nexus.infrastructure.adapters.graph.concept_graph_index import ConceptGraphIndex

        backend = (self.config.graph_index_backend or "cooccurrence").strip().lower()
        if backend != "cooccurrence":
            logger.warning("unknown graph-index backend %r - using cooccurrence", backend)
        return GraphIndexService(ConceptGraphIndex())

    def _build_memory_scoring(self):
        """Memory scoring behind the MemoryScoringPort."""
        from nexus.application.retrieval.memory_scoring_service import MemoryScoringService
        from nexus.infrastructure.adapters.memory.tfidf_memory_scorer import TfidfMemoryScorer

        backend = (self.config.memory_scoring_backend or "tfidf").strip().lower()
        if backend in ("native", "rust"):
            from nexus.infrastructure.adapters.memory.native_memory_scorer import (
                NativeTfidfMemoryScorer,
            )

            return MemoryScoringService(NativeTfidfMemoryScorer())
        if backend != "tfidf":
            logger.warning("unknown memory-scoring backend %r - using tfidf", backend)
        return MemoryScoringService(TfidfMemoryScorer())

    def _build_mcp_clients(self) -> list:
        """Build the transport clients for the operator-declared MCP servers."""
        from nexus.infrastructure.adapters.mcp.client_factory import build_client, parse_specs

        specs = parse_specs(self.config.mcp_servers or {})
        return [(spec, build_client(spec)) for spec in specs]

    async def _discover_mcp_tools(self) -> int:
        """Import the tools of every configured MCP server into the catalog.

        A server that cannot be reached is skipped, never fatal: one broken
        MCP server must not stop the brain from starting.
        """
        from nexus.application.tools.mcp_bridge import MCPToolBridge
        from nexus.domain.ports.plugin_registry import PluginKind, PluginRecord
        from nexus.domain.value_objects.capability import CapabilityScope
        from nexus.domain.value_objects.trust import TrustState

        imported = 0
        for spec, client in self._mcp_clients:
            bridge = MCPToolBridge(spec, client)
            try:
                tools = await bridge.discover()
            except Exception:  # noqa: BLE001 - an external server must not break startup
                logger.warning("MCP server %s could not be discovered", spec.name, exc_info=True)
                continue
            for tool in tools:
                try:
                    existing = await self.tool_registry.get(tool.id)
                    if existing is None:
                        await self.tool_registry.register(tool)
                    else:
                        await self.tool_registry.update(tool)
                except Exception:
                    logger.warning(
                        "MCP tool %s from server %s could not be registered",
                        tool.id,
                        spec.name,
                        exc_info=True,
                    )
                    continue
                remote_name = str((tool.deployment or {}).get("remote_tool") or tool.name)
                self._tool_handlers[tool.id] = bridge.handler_for(remote_name)
                imported += 1
            if tools:
                # The operator named this server in the configuration, which is
                # the host declaring intent - one rung above quarantine, and
                # still demotable through the plugin registry.
                self.plugin_registry.register(
                    PluginRecord(
                        plugin_id=f"mcp:{spec.name}",
                        name=spec.name,
                        kind=PluginKind.MCP,
                        capability=CapabilityScope.unrestricted(),
                        trust=TrustState.PROBATION,
                        source=spec.command,
                        tool_ids=tuple(tool.id for tool in tools),
                    )
                )
        return imported

    def _build_deployer(self) -> DeploymentProvider | None:
        platform = self.config.deploy_platform
        if platform == "railway":
            from nexus.infrastructure.adapters.deployment.railway_deployer import RailwayDeployer

            token = self.secrets.get("RAILWAY_TOKEN")
            project = self.secrets.get("RAILWAY_PROJECT_ID")
            return RailwayDeployer(token=token or "", project_id=project or "")
        if platform == "vercel":
            from nexus.infrastructure.adapters.deployment.vercel_deployer import VercelDeployer

            token = self.secrets.get("VERCEL_TOKEN")
            team = self.secrets.get("VERCEL_TEAM_ID")
            return VercelDeployer(token=token or "", team_id=team)
        from nexus.infrastructure.adapters.deployment.local_deployer import LocalDeployer

        return LocalDeployer()

    def _build_executor(self) -> ToolExecutor:
        from nexus.infrastructure.adapters.execution.extended_tools import (
            EXTENDED_HANDLERS,
            set_autonomy_policy,
            set_computer_use_service,
            set_default_sandbox,
            set_graph_index_service,
            set_memory_scoring_service,
            set_repo_search_service,
            set_skill_service,
            set_tool_invoker,
            set_trust_boundary,
        )
        from nexus.infrastructure.adapters.execution.registry_tool_executor import RegistryBackedToolExecutor
        from nexus.infrastructure.adapters.plugins.loader import PluginLoader

        set_autonomy_policy(self.autonomy_policy)
        set_default_sandbox(self.sandbox)
        set_skill_service(self.skill_service)
        set_trust_boundary(self.trust_boundary)
        set_computer_use_service(self.computer_use)
        set_repo_search_service(self.repo_search)
        set_graph_index_service(self.graph_index)
        set_memory_scoring_service(self.memory_scoring)

        # Start with extended builtin handlers
        all_handlers = dict(EXTENDED_HANDLERS)
        # Kept so MCP-discovered tools can add handlers after construction.
        self._tool_handlers = all_handlers

        # Load plugins and merge their handlers
        self.plugin_loader = PluginLoader(
            self.config.plugins_dir,
            self.tool_registry,
            plugin_registry=self.plugin_registry,
        )
        plugin_results = self.plugin_loader.load_all()
        if any(not info.error for info in plugin_results):
            all_handlers.update(self.plugin_loader.handlers)
        self._plugin_infos = plugin_results

        executor = RegistryBackedToolExecutor(
            self.tool_registry, self.sandbox, all_handlers, autonomy_policy=self.autonomy_policy
        )
        # Programmatic tool scripts dispatch through the same registry and
        # approval gate as ordinary ReAct tool calls.
        set_tool_invoker(executor.execute)
        return executor

    def _build_column_registry(self) -> CorticalColumnRegistry:
        from nexus.infrastructure.adapters.cognition import InMemoryCorticalColumnRegistry

        return InMemoryCorticalColumnRegistry()

    def _build_policy_store(self) -> ActionPolicyStore:
        if self.config.infra_backend != "memory":
            from nexus.infrastructure.adapters.persistence.redis_action_policy_store import (
                RedisActionPolicyStore,
            )

            return RedisActionPolicyStore(
                redis_url=f"redis://{self.config.redis_host}:{self.config.redis_port}"
            )
        from nexus.infrastructure.adapters.cognition.sqlite_policy_store import (
            SqliteActionPolicyStore,
        )

        # Under pytest the policy must never touch the operator's database.
        if _UNDER_TEST:
            return SqliteActionPolicyStore(":memory:")
        path = os.getenv("NEXUS_ROUTING_DB_PATH", ".nexus/routing.db")
        if str(path).strip().lower() in {"", "memory", ":memory:", "none"}:
            from nexus.infrastructure.adapters.cognition import InMemoryActionPolicyStore

            return InMemoryActionPolicyStore()
        return SqliteActionPolicyStore(path)

    def _build_process_supervisor(self) -> ProcessSupervisorPort:
        from nexus.infrastructure.adapters.process.supervisor import ProcessSupervisorAdapter

        log_buffer_lines = int(os.getenv("NEXUS_LOG_BUFFER_LINES", "1000"))
        return ProcessSupervisorAdapter(default_log_buffer_lines=log_buffer_lines)

    def _build_goal_repo(self) -> GoalRepository:
        if self.config.infra_backend != "memory":
            from nexus.infrastructure.adapters.persistence.redis_goal_repository import RedisGoalRepository

            return RedisGoalRepository(redis_url=f"redis://{self.config.redis_host}:{self.config.redis_port}")
        from nexus.infrastructure.adapters.autonomy.goal_repository import InMemoryGoalRepository

        return InMemoryGoalRepository()

    def _build_autonomy_policy(self) -> AutonomyPolicy:
        from nexus.infrastructure.adapters.autonomy.policy import DefaultAutonomyPolicy

        allowlist = list(self.config.autonomy_allowlist)
        # Local/dev mode (no NVIDIA API key): auto-approve safe file writes so
        # the deterministic simulation can actually execute write tools instead
        # of returning "conscious engine unavailable". Production deployments
        # with a live NVIDIA key still require explicit approval via the API.
        if (
            not self.config.nvidia_api_key
            and self.config.infra_backend != "external"
            and os.getenv("NEXUS_ENV", "").lower() not in {"prod", "production"}
        ):
            allowlist.extend(["tool:write_files", "tool:write_file"])

        policy = DefaultAutonomyPolicy(
            rate_limiter=self.rate_limiter,
            hourly_budget=self.config.autonomy_hourly_budget,
            allowlist=allowlist,
        )
        if self.config.infra_backend != "memory":
            from nexus.infrastructure.adapters.persistence.redis_autonomy_policy import RedisAutonomyPolicy

            return RedisAutonomyPolicy(
                delegate=policy,
                redis_url=f"redis://{self.config.redis_host}:{self.config.redis_port}",
            )
        return policy

    def _build_agent_repo(self) -> AgentRepository:
        if self.config.infra_backend != "memory":
            from nexus.infrastructure.adapters.persistence.redis_agent_repository import RedisAgentRepository

            return RedisAgentRepository(
                redis_url=f"redis://{self.config.redis_host}:{self.config.redis_port}"
            )
        from nexus.infrastructure.adapters.swarm.repositories import InMemoryAgentRepository

        return InMemoryAgentRepository()

    def _build_swarm_repo(self) -> SwarmRepository:
        if self.config.infra_backend != "memory":
            from nexus.infrastructure.adapters.persistence.redis_swarm_repository import RedisSwarmRepository

            return RedisSwarmRepository(
                redis_url=f"redis://{self.config.redis_host}:{self.config.redis_port}"
            )
        from nexus.infrastructure.adapters.swarm.repositories import InMemorySwarmRepository

        return InMemorySwarmRepository()

    async def start(self) -> None:
        if self._started:
            return
        ensure_constraints = getattr(self.concept_repo, "ensure_constraints", None)
        if callable(ensure_constraints) and not self._neo4j_schema_ready:
            from neo4j.exceptions import ServiceUnavailable

            try:
                await ensure_constraints()
                self._neo4j_schema_ready = True
            except ServiceUnavailable:
                logger.warning(
                    "Neo4j is unavailable during startup; graph persistence may lack schema protections",
                    exc_info=True,
                )
        await self.event_bus.start()
        await self.event_bus.subscribe(EventTopic.DREAM_COMPLETED, self._on_dream_completed)
        try:
            await self.memory_repo.ensure_collection()
            for tenant_id in self.config.tenants:
                await self.memory_repo.ensure_collection(tenant_id=tenant_id)
        except Exception:
            pass  # Qdrant/Neo4j not available; in-memory mode
        await self._load_knowledge_seed()
        await self._discover_mcp_tools()
        self._started = True

    async def _load_knowledge_seed(self) -> int:
        """Re-load the curated knowledge files into the memory graph.

        The files are the source of truth, so this runs on every start: a
        fact the operator wrote down is there again after a restart, and a
        corrected fact replaces the stored one. A missing or broken seed
        directory is never fatal - the brain starts without it.
        """
        from nexus.infrastructure.adapters.persistence.knowledge_seed import KnowledgeSeedLoader

        loader = KnowledgeSeedLoader(
            self.config.knowledge_seed_dir,
            self.memory_repo,
            self.concept_repo,
        )
        try:
            return await loader.load()
        except Exception as exc:  # noqa: BLE001 - curated knowledge is optional
            logger.warning("Could not load the curated knowledge seed: %s", exc)
            return 0

    async def _on_dream_completed(self, event: Event) -> None:
        """Record a completed dream cycle on the activity feed and durable history."""
        payload = dict(event.payload or {})
        self.activity_feed.record("dream", payload)
        store = getattr(self, "autonomy_run_store", None)
        record = getattr(store, "record_dream", None)
        if callable(record):
            try:
                record(payload)
            except Exception:
                logger.warning("failed to persist dream history", exc_info=True)

    async def shutdown(self) -> None:
        if self._shutdown:
            return
        self._shutdown = True
        for shutdown_fn in (
            getattr(self.tracer, "shutdown", None),
            getattr(self.metrics, "shutdown", None),
        ):
            if callable(shutdown_fn):
                try:
                    shutdown_fn()
                except Exception:
                    pass
        await self.workspace_pool.close()
        for _spec, client in getattr(self, "_mcp_clients", []):
            try:
                await client.close()
            except Exception:
                pass
        await self.event_bus.stop()
        if hasattr(self.memory_repo, "close"):
            await self.memory_repo.close()
        if hasattr(self.concept_repo, "close"):
            await self.concept_repo.close()
        if hasattr(self.working_memory, "close"):
            await self.working_memory.close()
        for adapter in (
            self.goal_repo,
            self.policy_store,
            self.autonomy_policy,
            self.agent_repo,
            self.swarm_repo,
        ):
            close = getattr(adapter, "close", None)
            if callable(close):
                await close()
