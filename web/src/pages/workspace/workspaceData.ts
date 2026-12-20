/**
 * Workspace dashboard data — deterministic local seeds and helpers.
 *
 * The ARTEX-style workspace is a self-contained cockpit: every view reads
 * from these seeds (and persists edits under `nexus_aw_*` keys) so the demo
 * stays responsive even when the local backend or an LLM provider is offline.
 * The Workspace view opts into the real backend health/projects endpoints.
 */

/* ── Shared types ─────────────────────────────────────────────────────────── */

export type AgentIconKey = 'sparkles' | 'search' | 'code' | 'activity' | 'bot';
export type AgentId = 'main' | 'research' | 'coding' | 'ops';

export interface AgentConfig {
  id: string;
  name: string;
  description: string;
  accent: string;
  icon: AgentIconKey;
  model: string;
  temperature: number;
  maxSteps: number;
  enabled: boolean;
  builtin?: boolean;
  toolsCount: number;
}

export interface MessageAttachment {
  id: string;
  name: string;
  size: number;
}

export type ToolRunStatus = 'running' | 'success' | 'error' | 'awaiting' | 'stopped';

export interface ToolRun {
  id: string;
  tool: string;
  summary: string;
  status: ToolRunStatus;
  durationMs?: number;
  output?: string;
}

/** A reasoning segment in an assistant message's opencode-style activity timeline. */
export interface ThoughtActivity {
  kind: 'thought';
  id: string;
  text: string;
  durationMs?: number;
  /** Epoch milliseconds when the thought started, used for the live duration. */
  startedAt?: number;
  active?: boolean;
}

/** A tool execution reference in an assistant message's activity timeline. */
export interface ToolActivity {
  kind: 'tool';
  id: string;
  runId: string;
}

export type ActivityEntry = ThoughtActivity | ToolActivity;

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  createdAt: string;
  agentId?: AgentId;
  thinking?: string;
  thinkingDurationMs?: number;
  activity?: ActivityEntry[];
  toolRuns?: ToolRun[];
  attachments?: MessageAttachment[];
  streaming?: boolean;
}

export interface Conversation {
  id: string;
  title: string;
  agentId: AgentId;
  createdAt: string;
  updatedAt: string;
  pinned?: boolean;
  messages: ChatMessage[];
}

export type ViewId =
  | 'dashboard'
  | 'chat'
  | 'developer'
  | 'tasks'
  | 'findings'
  | 'traffic'
  | 'tool-execution'
  | 'llm-recording'
  | 'assets'
  | 'asset-sync'
  | 'workspace'
  | 'autonomy'
  | 'intelligence'
  | 'artex'
  | 'llm'
  | 'agent'
  | 'mcp'
  | 'skill'
  | 'tools'
  | 'notifications'
  | 'interception-rules'
  | 'asset-interception'
  | 'approval-records'
  | 'logs'
  | 'system-settings';

export type Priority = 'high' | 'medium' | 'low';
export type TaskStatus = 'queued' | 'in_progress' | 'blocked' | 'done';

export interface TaskItem {
  id: string;
  title: string;
  description: string;
  agentId: AgentId;
  priority: Priority;
  status: TaskStatus;
  updatedAt: string;
  tags: string[];
}

export type FindingSeverity = 'critical' | 'high' | 'medium' | 'low';
export type FindingStatus = 'open' | 'acknowledged' | 'resolved' | 'dismissed';

export interface Finding {
  id: string;
  title: string;
  description: string;
  severity: FindingSeverity;
  status: FindingStatus;
  agentId: AgentId;
  target: string;
  createdAt: string;
  evidence: string[];
}

export type TrafficRange = '1h' | '6h' | '24h' | '7d';

export interface TrafficPoint {
  label: string;
  requests: number;
  blocked: number;
}

/* ── Helpers ──────────────────────────────────────────────────────────────── */

const NOW = Date.now();
const DAY_MS = 86_400_000;
const startOfTodayDate = new Date(NOW);
startOfTodayDate.setHours(0, 0, 0, 0);
const TODAY_START = startOfTodayDate.getTime();

/** Timestamp `mins` minutes ago, clamped so it always lands on today. */
const todayAgo = (mins: number): string =>
  new Date(Math.max(TODAY_START + 60_000, NOW - mins * 60_000)).toISOString();

/** Timestamp yesterday at a fixed local wall-clock time. */
const yesterdayAt = (hours: number, minutes: number): string => {
  const d = new Date(TODAY_START - DAY_MS);
  d.setHours(hours, minutes, 0, 0);
  return d.toISOString();
};

/** Timestamp `days` days ago at a fixed local wall-clock time. */
const daysAgoAt = (days: number, hours = 10, minutes = 0): string => {
  const d = new Date(TODAY_START - days * DAY_MS);
  d.setHours(hours, minutes, 0, 0);
  return d.toISOString();
};

export function nowIso(): string {
  return new Date().toISOString();
}

let idCounter = 0;
export function uid(prefix: string): string {
  idCounter += 1;
  return `${prefix}-${Date.now().toString(36)}${idCounter.toString(36)}`;
}

export function formatClock(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
}

export function formatShortDate(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleDateString([], { month: 'short', day: 'numeric' });
}

export function formatFullDateTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleString([], {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  });
}

export function relativeTime(iso: string): string {
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return '';
  const diff = Math.max(0, Date.now() - t);
  const mins = Math.floor(diff / 60_000);
  if (mins < 1) return 'just now';
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days === 1) return 'Yesterday';
  if (days < 7) return `${days}d ago`;
  return formatShortDate(iso);
}

/** Compact timestamp used in the conversation list: clock today, date older. */
export function formatListTime(iso: string): string {
  const group = conversationGroup(iso);
  if (group === 'Today') return formatClock(iso);
  if (group === 'Yesterday') return 'Yesterday';
  const d = new Date(iso);
  if (group === 'Previous 7 days') return d.toLocaleDateString([], { weekday: 'short' });
  return formatShortDate(iso);
}

function startOfLocalDay(date: Date): number {
  const copy = new Date(date);
  copy.setHours(0, 0, 0, 0);
  return copy.getTime();
}

export type ConversationGroup = 'Today' | 'Yesterday' | 'Previous 7 days' | 'Older';
export const CONVERSATION_GROUP_ORDER: ConversationGroup[] = [
  'Today',
  'Yesterday',
  'Previous 7 days',
  'Older',
];

export function conversationGroup(iso: string): ConversationGroup {
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return 'Older';
  const diffDays = Math.round(
    (startOfLocalDay(new Date()) - startOfLocalDay(new Date(t))) / DAY_MS,
  );
  if (diffDays <= 0) return 'Today';
  if (diffDays === 1) return 'Yesterday';
  if (diffDays <= 6) return 'Previous 7 days';
  return 'Older';
}

export function formatDuration(ms: number | undefined): string {
  if (ms === undefined || Number.isNaN(ms)) return '';
  if (ms < 1000) return `${Math.round(ms)} ms`;
  return `${(ms / 1000).toFixed(2)} s`;
}

/** Compact opencode-style duration: `909ms`, `3.8s`, `1m 5s`. */
export function formatActivityDuration(ms: number | undefined): string {
  if (ms === undefined || !Number.isFinite(ms)) return '';
  const clamped = Math.max(0, ms);
  if (clamped < 1000) return `${Math.round(clamped)}ms`;
  if (clamped < 60_000) return `${(clamped / 1000).toFixed(1)}s`;
  const minutes = Math.floor(clamped / 60_000);
  const seconds = Math.round((clamped % 60_000) / 1000);
  return seconds > 0 ? `${minutes}m ${seconds}s` : `${minutes}m`;
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  const units = ['KB', 'MB', 'GB', 'TB'];
  let value = bytes / 1024;
  let index = 0;
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024;
    index += 1;
  }
  return `${value >= 10 || index === 0 ? value.toFixed(0) : value.toFixed(1)} ${units[index]}`;
}

export function formatNumber(value: number): string {
  return value.toLocaleString();
}

export function titleCase(value: string): string {
  return value.replace(/[_-]+/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

export function deriveConversationTitle(text: string): string {
  const clean = text.replace(/[#*`>_~]/g, ' ').replace(/\s+/g, ' ').trim();
  if (!clean) return 'New conversation';
  const words = clean.split(' ').slice(0, 7).join(' ');
  const title = words.length > 48 ? `${words.slice(0, 47).trimEnd()}…` : words;
  return title.charAt(0).toUpperCase() + title.slice(1);
}

/* ── Storage keys ─────────────────────────────────────────────────────────── */

export const STORAGE_KEYS = {
  view: 'nexus_aw_view',
  conversations: 'nexus_aw_conversations_v1',
  model: 'nexus_aw_model',
  agents: 'nexus_aw_agents_v1',
  tasks: 'nexus_aw_tasks_v1',
  findings: 'nexus_aw_findings_v1',
  toolExecutions: 'nexus_aw_tool_executions_v1',
  assets: 'nexus_aw_assets_v1',
  syncTargets: 'nexus_aw_sync_targets_v1',
  syncJobs: 'nexus_aw_sync_jobs_v1',
  syncAutoVerify: 'nexus_aw_sync_autoverify',
  syncInterval: 'nexus_aw_sync_interval',
  mcpServers: 'nexus_aw_mcp_v1',
  skills: 'nexus_aw_skills_v1',
  tools: 'nexus_aw_tools_v1',
  notifications: 'nexus_aw_notifications_v1',
  notificationPrefs: 'nexus_aw_notification_prefs',
  rulesEnabled: 'nexus_aw_rules_enabled',
  interceptionRules: 'nexus_aw_interception_rules_v1',
  assetPolicies: 'nexus_aw_asset_policies_v1',
  quarantine: 'nexus_aw_quarantine_v1',
  approvals: 'nexus_aw_approvals_v1',
  llmProviders: 'nexus_aw_llm_providers_v1',
  llmSettings: 'nexus_aw_llm_settings',
  systemSettings: 'nexus_aw_system_settings',
} as const;

/* ── Agents ───────────────────────────────────────────────────────────────── */

export const SEED_AGENTS: AgentConfig[] = [
  {
    id: 'main',
    name: 'Main agent',
    description:
      'Orchestrates tools, memory, and specialist agents to complete end-to-end work.',
    accent: '#111111',
    icon: 'sparkles',
    model: 'NEXUS Auto',
    temperature: 0.2,
    maxSteps: 24,
    enabled: true,
    builtin: true,
    toolsCount: 14,
  },
  {
    id: 'research',
    name: 'Research agent',
    description:
      'Finds, verifies, and synthesizes evidence from the web, memory, and workspace.',
    accent: '#2563eb',
    icon: 'search',
    model: 'NEXUS Auto',
    temperature: 0.3,
    maxSteps: 16,
    enabled: true,
    builtin: true,
    toolsCount: 8,
  },
  {
    id: 'coding',
    name: 'Coding agent',
    description: 'Reads repositories, drafts patches, and verifies changes with focused tests.',
    accent: '#059669',
    icon: 'code',
    model: 'Qwen2.5 Coder 7B',
    temperature: 0.1,
    maxSteps: 20,
    enabled: true,
    builtin: true,
    toolsCount: 11,
  },
  {
    id: 'ops',
    name: 'Ops agent',
    description:
      'Watches system health, CI, traffic, and approval queues across the workspace.',
    accent: '#d97706',
    icon: 'activity',
    model: 'Qwen 3.5 9B',
    temperature: 0.2,
    maxSteps: 12,
    enabled: true,
    builtin: true,
    toolsCount: 9,
  },
];

export const AGENT_ACCENTS: Record<string, string> = {
  main: '#111111',
  research: '#2563eb',
  coding: '#059669',
  ops: '#d97706',
};

export function agentById(agents: AgentConfig[], id: string): AgentConfig {
  return agents.find((a) => a.id === id) ?? agents[0] ?? SEED_AGENTS[0];
}

/* ── Models ───────────────────────────────────────────────────────────────── */

export interface ModelOption {
  id: string;
  name: string;
  provider: string;
  context: string;
  contextWindow: number;
  description: string;
}

export const MODEL_OPTIONS: ModelOption[] = [
  {
    id: 'nexus-auto',
    name: 'NEXUS Auto',
    provider: 'NEXUS Cortex',
    context: '128k context',
    contextWindow: 128_000,
    description: 'Routes each turn to the best available model for the task.',
  },
  {
    id: 'qwen3.5-9b',
    name: 'Qwen 3.5 9B',
    provider: 'LM Studio · local',
    context: '64k context',
    contextWindow: 64_000,
    description: 'Reasoning model served locally on port 1234.',
  },
  {
    id: 'qwen2.5-coder-7b',
    name: 'Qwen2.5 Coder 7B',
    provider: 'LM Studio · local',
    context: '32k context',
    contextWindow: 32_000,
    description: 'Fast local model for code edits, tests, and boilerplate.',
  },
  {
    id: 'deepseek-v4.1-flash',
    name: 'DeepSeek V4.1 Flash',
    provider: 'NEXUS Cloud',
    context: '128k context',
    contextWindow: 128_000,
    description: 'Low-latency cloud fallback for long-context analysis.',
  },
];

export function modelById(id: string): ModelOption {
  return MODEL_OPTIONS.find((m) => m.id === id) ?? MODEL_OPTIONS[0];
}

/* ── Seed conversations ───────────────────────────────────────────────────── */

export const STARTER_PROMPTS: Record<string, string[]> = {
  main: [
    'Audit tool permissions in this workspace',
    'Summarize today’s CI and traffic signals',
    'Plan the next release and list key risks',
  ],
  research: [
    'Research how local model routing should fall back',
    'Summarize the latest findings with evidence',
    'Compare the memory recall options',
  ],
  coding: [
    'Review the latest diff for missing tests',
    'Find where provider routing is implemented',
    'Draft a fix for the failing plan-gate test',
  ],
  ops: [
    'Summarize failing CI checks on main',
    'Flag unusual inbound traffic from today',
    'List pending approvals and their risk',
  ],
};

export const SEED_CONVERSATIONS: Conversation[] = [
  {
    id: 'conv-audit-permissions',
    title: 'Audit tool execution permissions',
    agentId: 'main',
    createdAt: todayAgo(12),
    updatedAt: todayAgo(8),
    messages: [
      {
        id: 'msg-audit-1',
        role: 'user',
        content:
          'Audit tool execution permissions for the local workspace. Flag anything that bypasses the approval gate, then recommend the smallest safe fix.',
        createdAt: todayAgo(12),
        attachments: [{ id: 'att-1', name: 'tool_policy.yaml', size: 4820 }],
      },
      {
        id: 'msg-audit-2',
        role: 'assistant',
        agentId: 'main',
        createdAt: todayAgo(11),
        thinking:
          'Reviewed the active tool policy against the runtime registry, then checked each enabled tool for approval gaps.',
        thinkingDurationMs: 3800,
        toolRuns: [
          {
            id: 'run-audit-1',
            tool: 'inspect_policy',
            summary: 'scope="workspace" · include_defaults=true',
            status: 'success',
            durationMs: 412,
            output:
              '{\n  "require_approval": ["shell.exec", "computer.use", "file.delete"],\n  "auto_allow": ["read.*", "search.*"],\n  "fail_closed": true\n}',
          },
          {
            id: 'run-audit-2',
            tool: 'list_tools',
            summary: 'enabled_only=true',
            status: 'success',
            durationMs: 268,
            output: '14 enabled tools · 3 MCP tools · 1 policy override detected',
          },
          {
            id: 'run-audit-3',
            tool: 'scan_permissions',
            summary: 'diff="policy vs. runtime"',
            status: 'success',
            durationMs: 731,
            output: '2 findings · 1 high · 1 medium',
          },
        ],
        content: [
          'I reviewed the active tool policy against the runtime registry. **Two gaps** can bypass the approval gate:',
          '',
          '### Risky gaps',
          '1. **`shell.exec` batch mode** — the `batch=true` argument is not covered by the current rule, so a chained command can skip review.',
          '2. **`mcp:postgres.query`** — server-side tools inherit `auto_allow` instead of requiring approval.',
          '',
          '### Smallest safe fix',
          '- Add a rule for `shell.exec` that matches any argument shape, not just `command`.',
          '- Mark `mcp:*` tools as `require_approval` by default.',
          '',
          '| Area | Current | Recommended |',
          '| --- | --- | --- |',
          '| Shell execution | Partial | Require approval |',
          '| MCP tools | Auto-allow | Require approval |',
          '| Read / search | Auto-allow | Keep as-is |',
          '',
          'No other bypasses were found in the 14 enabled tools. Want me to draft the interception rule patch?',
        ].join('\n'),
      },
    ],
  },
  {
    id: 'conv-ci-checks',
    title: 'Summarize failing CI checks on main',
    agentId: 'ops',
    createdAt: todayAgo(46),
    updatedAt: todayAgo(42),
    messages: [
      {
        id: 'msg-ci-1',
        role: 'user',
        content: 'Summarize the failing CI checks on main and tell me who owns each one.',
        createdAt: todayAgo(46),
      },
      {
        id: 'msg-ci-2',
        role: 'assistant',
        agentId: 'ops',
        createdAt: todayAgo(44),
        toolRuns: [
          {
            id: 'run-ci-1',
            tool: 'ci_status',
            summary: 'branch="main" · workflow="ci.yml"',
            status: 'success',
            durationMs: 864,
            output: '{"failing": 2, "passing": 11, "run": "ci-4821"}',
          },
          {
            id: 'run-ci-2',
            tool: 'read_file',
            summary: 'path=".github/workflows/ci.yml"',
            status: 'success',
            durationMs: 121,
            output: 'lint → ruff check src/ tests/\ntest → pytest tests/ -q (timeout: 45s)',
          },
        ],
        content: [
          'Two checks are failing on `main`:',
          '',
          '1. **`test (py3.11)`** — `tests/unit/test_swarm.py::test_plan_gate` times out after 45s. Owner: **Tron** (domain-layer tests).',
          '2. **`lint`** — `ruff` reports 2 unused imports in `src/nexus/infrastructure/adapters/swarm/executor.py`. Owner: **Xenom**.',
          '',
          'The other 11 checks passed. Neither failure blocks the current release candidate once fixed — the quickest path is to remove the unused imports and re-run `test_swarm` after the timeout fix.',
        ].join('\n'),
      },
    ],
  },
  {
    id: 'conv-release-notes',
    title: 'Draft release notes for v2.4',
    agentId: 'main',
    createdAt: todayAgo(98),
    updatedAt: todayAgo(95),
    messages: [
      {
        id: 'msg-release-1',
        role: 'user',
        content: 'Draft concise release notes for v2.4 using the merged pull requests from this week.',
        createdAt: todayAgo(98),
      },
      {
        id: 'msg-release-2',
        role: 'assistant',
        agentId: 'main',
        createdAt: todayAgo(96),
        toolRuns: [
          {
            id: 'run-release-1',
            tool: 'git_log',
            summary: 'range="v2.3..HEAD" · since="7 days"',
            status: 'success',
            durationMs: 318,
            output: '14 commits · 6 features · 3 fixes · 5 chores',
          },
        ],
        content: [
          '## NEXUS v2.4 — Release notes',
          '',
          '### Highlights',
          '- **Programmatic tool scripts** — multi-step coding loops can now run as a single `run_tool_script` call.',
          '- **Plan-first edit gate** — file edits are blocked unless covered by an active plan.',
          '- **Approval records** — every high-risk tool request now leaves an auditable trail.',
          '',
          '### Fixes',
          '- Hardened the `run_tool_script` bridge parser.',
          '- Work turns now nudge the model toward scripted execution.',
          '- Faster memory recall with TF-IDF scoring in local mode.',
          '',
          '### Upgrade notes',
          'Run `python -m nexus.training.cli import-seed` after upgrading to refresh the seed corpus.',
        ].join('\n'),
      },
    ],
  },
  {
    id: 'conv-memory-recall',
    title: 'Investigate slow memory recall queries',
    agentId: 'research',
    createdAt: yesterdayAt(16, 38),
    updatedAt: yesterdayAt(16, 42),
    messages: [
      {
        id: 'msg-memory-1',
        role: 'user',
        content:
          'Memory recall feels slow on large workspaces. Where is the time going and what should we tune first?',
        createdAt: yesterdayAt(16, 38),
      },
      {
        id: 'msg-memory-2',
        role: 'assistant',
        agentId: 'research',
        createdAt: yesterdayAt(16, 41),
        toolRuns: [
          {
            id: 'run-memory-1',
            tool: 'search_memory',
            summary: 'query="recall latency" · k=8',
            status: 'success',
            durationMs: 1284,
            output: '8 matches · 823 ms scoring · 460 ms graph traversal',
          },
          {
            id: 'run-memory-2',
            tool: 'profile_trace',
            summary: 'trace="memory.recall"',
            status: 'success',
            durationMs: 690,
            output: 'top cost: concept graph traversal (56%)',
          },
        ],
        content: [
          'The slow path is the **concept graph expansion**, not the vector lookup:',
          '',
          '- **Graph traversal** accounts for ~56% of recall latency on workspaces above 2k memories.',
          '- **TF-IDF scoring** takes ~31%; embeddings are only ~13%.',
          '- Recall currently fetches 3 hops deep before applying the `limit`.',
          '',
          '**Tune first:** cap traversal at 2 hops and prefetch only memory IDs instead of full records. On the sample workload that cuts p50 recall from 1.28s to roughly 640ms.',
        ].join('\n'),
      },
    ],
  },
  {
    id: 'conv-routing-fallback',
    title: 'Refactor provider routing fallback',
    agentId: 'coding',
    createdAt: yesterdayAt(11, 12),
    updatedAt: yesterdayAt(11, 18),
    messages: [
      {
        id: 'msg-routing-1',
        role: 'user',
        content:
          'Refactor the provider routing fallback so local-tier failures retry on the primary model without duplicating the request.',
        createdAt: yesterdayAt(11, 12),
      },
      {
        id: 'msg-routing-2',
        role: 'assistant',
        agentId: 'coding',
        createdAt: yesterdayAt(11, 17),
        toolRuns: [
          {
            id: 'run-routing-1',
            tool: 'repo_grep',
            summary: 'pattern="RoutingProvider" · path="src/nexus/infrastructure"',
            status: 'success',
            durationMs: 92,
            output: '6 matches in 4 files',
          },
          {
            id: 'run-routing-2',
            tool: 'run_tests',
            summary: 'tests="tests/unit/test_routing_provider.py"',
            status: 'success',
            durationMs: 2140,
            output: '12 passed in 2.14s',
          },
        ],
        content: [
          'Refactored `RoutingProvider` so the fallback wraps the **entire** completion call:',
          '',
          '```python',
          'try:',
          '    return await self._local.complete(request)',
          'except LocalTierError:',
          '    return await self._primary.complete(request)',
          '```',
          '',
          'The primary path is now only invoked after a local failure, so requests are never duplicated. `tests/unit/test_routing_provider.py` passes (12 tests).',
        ].join('\n'),
      },
    ],
  },
  {
    id: 'conv-webhook-traffic',
    title: 'Map inbound webhook traffic anomalies',
    agentId: 'ops',
    createdAt: daysAgoAt(3, 14, 58),
    updatedAt: daysAgoAt(3, 15, 5),
    messages: [
      {
        id: 'msg-webhook-1',
        role: 'user',
        content: 'Group inbound webhook traffic by source and flag anything unusual from the last 24 hours.',
        createdAt: daysAgoAt(3, 14, 58),
      },
      {
        id: 'msg-webhook-2',
        role: 'assistant',
        agentId: 'ops',
        createdAt: daysAgoAt(3, 15, 3),
        toolRuns: [
          {
            id: 'run-webhook-1',
            tool: 'query_traffic',
            summary: 'window="24h" · group_by="source"',
            status: 'success',
            durationMs: 520,
            output: '2,418 requests · 3 sources · 1 anomaly',
          },
        ],
        content: [
          'One source stands out in the last 24 hours:',
          '',
          '- **`partner-sync`** sent 1,904 requests (79% of webhook traffic), up **6.4×** from its 7-day median.',
          '- 38 of those requests were rejected with `401` after a signing-secret rotation at 09:14 UTC.',
          '- **`github`** (402 requests) and **`stripe`** (112 requests) look normal.',
          '',
          'Recommendation: confirm the partner rotated their secret and temporarily raise the rate limit for `partner-sync` once signatures verify.',
        ].join('\n'),
      },
    ],
  },
  {
    id: 'conv-skill-manifest',
    title: 'Extract skill manifest requirements',
    agentId: 'research',
    createdAt: daysAgoAt(5, 13, 24),
    updatedAt: daysAgoAt(5, 13, 30),
    messages: [
      {
        id: 'msg-skill-1',
        role: 'user',
        content: 'Extract the required fields from the skill manifest schema and show a minimal valid example.',
        createdAt: daysAgoAt(5, 13, 24),
      },
      {
        id: 'msg-skill-2',
        role: 'assistant',
        agentId: 'research',
        createdAt: daysAgoAt(5, 13, 29),
        toolRuns: [
          {
            id: 'run-skill-1',
            tool: 'read_file',
            summary: 'path="docs/skills/manifest.schema.json"',
            status: 'success',
            durationMs: 88,
            output: 'required: ["name", "description", "triggers", "version"]',
          },
        ],
        content: [
          'A skill manifest needs four fields:',
          '',
          '| Field | Type | Required |',
          '| --- | --- | --- |',
          '| `name` | string | yes |',
          '| `description` | string | yes |',
          '| `triggers` | string[] | yes |',
          '| `version` | semver | yes |',
          '',
          'Minimal example:',
          '',
          '```json',
          '{ "name": "release-notes", "description": "Draft release notes", "triggers": ["release", "changelog"], "version": "1.0.0" }',
          '```',
          '',
          'Optional fields such as `tools` and `instructions` can be added later without breaking validation.',
        ].join('\n'),
      },
    ],
  },
  {
    id: 'conv-asset-sync-plan',
    title: 'Plan asset sync for Qdrant snapshots',
    agentId: 'main',
    createdAt: daysAgoAt(6, 9, 44),
    updatedAt: daysAgoAt(6, 9, 52),
    messages: [
      {
        id: 'msg-asset-1',
        role: 'user',
        content: 'Plan a safe asset sync for the Qdrant snapshot archive and tell me what could break.',
        createdAt: daysAgoAt(6, 9, 44),
      },
      {
        id: 'msg-asset-2',
        role: 'assistant',
        agentId: 'main',
        createdAt: daysAgoAt(6, 9, 50),
        toolRuns: [
          {
            id: 'run-asset-1',
            tool: 'list_assets',
            summary: 'type="dataset" · status="all"',
            status: 'success',
            durationMs: 240,
            output: '4 datasets · 2 out of sync · archive free space 12 GB',
          },
        ],
        content: [
          'Safe sync plan for the Qdrant snapshot archive:',
          '',
          '1. **Freeze writes** for `nexus_memory` and take a snapshot (`POST /collections/nexus_memory/snapshots`).',
          '2. **Stage** the snapshot to the primary object store and verify its SHA-256 checksum.',
          '3. **Replicate** to the local snapshot archive, then mark the asset row `synced`.',
          '',
          'What could break: snapshots taken while a compaction is running are incomplete, and the archive target currently has ~12 GB free — enough for one snapshot, not two. Clear old snapshots before scheduling the next run.',
        ].join('\n'),
      },
    ],
  },
];

/* ── Tasks ────────────────────────────────────────────────────────────────── */

export const SEED_TASKS: TaskItem[] = [
  {
    id: 'task-1042',
    title: 'Add interception rule for shell batch mode',
    description:
      'Close the shell.exec batch bypass found in the permissions audit by matching any argument shape and routing it to approval.',
    agentId: 'main',
    priority: 'high',
    status: 'in_progress',
    updatedAt: todayAgo(18),
    tags: ['security', 'tools'],
  },
  {
    id: 'task-1043',
    title: 'Verify approval gate on MCP Postgres tools',
    description:
      'Confirm mcp:* tools require approval by default and add a regression test around query inheritance.',
    agentId: 'ops',
    priority: 'high',
    status: 'queued',
    updatedAt: todayAgo(34),
    tags: ['mcp', 'approvals'],
  },
  {
    id: 'task-1044',
    title: 'Re-index workspace memory snapshots',
    description:
      'Refresh embeddings for the local snapshot archive after the TF-IDF scoring change.',
    agentId: 'research',
    priority: 'medium',
    status: 'in_progress',
    updatedAt: todayAgo(65),
    tags: ['memory', 'index'],
  },
  {
    id: 'task-1045',
    title: 'Triage failing eval cases on nightly run',
    description:
      'Nightly golden-set pass rate dropped 7% — blocked waiting for the missing fixture export from the training repo.',
    agentId: 'coding',
    priority: 'medium',
    status: 'blocked',
    updatedAt: todayAgo(120),
    tags: ['evals', 'ci'],
  },
  {
    id: 'task-1046',
    title: 'Rotate provider API keys for staging',
    description: 'Replaced staging keys for the cloud router and verified the health probe.',
    agentId: 'ops',
    priority: 'high',
    status: 'done',
    updatedAt: yesterdayAt(15, 20),
    tags: ['security', 'providers'],
  },
  {
    id: 'task-1047',
    title: 'Draft release notes for v2.4.0',
    description: 'Collected merged pull requests from the last week into grouped release notes.',
    agentId: 'main',
    priority: 'low',
    status: 'done',
    updatedAt: yesterdayAt(10, 5),
    tags: ['release'],
  },
  {
    id: 'task-1048',
    title: 'Tighten asset sync checksum verification',
    description:
      'Verify SHA-256 after replication and mark the asset row degraded when the archive copy disagrees.',
    agentId: 'coding',
    priority: 'medium',
    status: 'queued',
    updatedAt: daysAgoAt(2, 11, 15),
    tags: ['assets', 'sync'],
  },
  {
    id: 'task-1049',
    title: 'Document side-question usage for operators',
    description: 'Add a short guide explaining when to use a side question instead of a new conversation.',
    agentId: 'research',
    priority: 'low',
    status: 'queued',
    updatedAt: daysAgoAt(3, 16, 40),
    tags: ['docs'],
  },
];

/* ── Findings ─────────────────────────────────────────────────────────────── */

export const SEED_FINDINGS: Finding[] = [
  {
    id: 'find-201',
    title: 'Shell batch mode bypasses approval gate',
    description:
      'The shell.exec approval rule only matches the `command` argument. Passing `batch=true` executes chained commands without review.',
    severity: 'high',
    status: 'open',
    agentId: 'main',
    target: 'tool:shell.exec',
    createdAt: todayAgo(22),
    evidence: [
      'Tool policy auto_allow covers read.* and search.* only.',
      'Runtime scan shows shell.exec batch=true is not matched by the approval rule.',
      '14 tools enabled; 3 are MCP-backed and inherit defaults.',
    ],
  },
  {
    id: 'find-202',
    title: 'MCP database queries inherit auto-allow',
    description:
      'Server-side MCP tools fall through to the default auto-allow list instead of requiring approval.',
    severity: 'high',
    status: 'open',
    agentId: 'ops',
    target: 'mcp:postgres.query',
    createdAt: todayAgo(48),
    evidence: [
      'mcp:postgres.query resolved to auto_allow in the runtime registry.',
      'Tool policy has no explicit mcp:* rule.',
      'Two pending approval records show the inherited policy gap.',
    ],
  },
  {
    id: 'find-203',
    title: 'Memory recall tail latency above SLO',
    description:
      'p95 recall on workspaces above 2k memories reaches 2.9s; graph traversal dominates the profile.',
    severity: 'medium',
    status: 'acknowledged',
    agentId: 'research',
    target: 'memory.recall',
    createdAt: yesterdayAt(16, 50),
    evidence: [
      'Profile trace attributes 56% of latency to concept graph traversal.',
      'Recall fetches 3 hops before applying the limit.',
      'Capping at 2 hops reduces p50 from 1.28s to ~640ms.',
    ],
  },
  {
    id: 'find-204',
    title: 'Partner webhook signing secret may be stale',
    description:
      '38 partner-sync webhook requests returned 401 after the 09:14 UTC secret rotation.',
    severity: 'high',
    status: 'open',
    agentId: 'ops',
    target: 'webhook:partner-sync',
    createdAt: todayAgo(36),
    evidence: [
      'partner-sync traffic is up 6.4× over its 7-day median.',
      'All 38 rejections are signature mismatches.',
      'Rotation event logged at 09:14 UTC today.',
    ],
  },
  {
    id: 'find-205',
    title: 'Snapshot archive disk headroom below 15%',
    description:
      'The local snapshot archive has ~12 GB free — enough for one snapshot but not two.',
    severity: 'low',
    status: 'open',
    agentId: 'ops',
    target: 'asset-sync:archive',
    createdAt: daysAgoAt(2, 9, 30),
    evidence: [
      'Disk free: 12.1 GB of 128 GB (9.5%).',
      'Latest Qdrant snapshot is 312 MB compressed / 1.1 GB expanded.',
    ],
  },
  {
    id: 'find-206',
    title: 'Eval flake on test_plan_gate timeout',
    description:
      'test_plan_gate occasionally exceeds the 45s test timeout on the py3.11 runner.',
    severity: 'medium',
    status: 'resolved',
    agentId: 'coding',
    target: 'ci:test_swarm',
    createdAt: daysAgoAt(3, 14, 0),
    evidence: ['Timeout reproduced twice on the shared runner.', 'Fixed by isolating the temp plan store.'],
  },
  {
    id: 'find-207',
    title: 'Duplicate tool-card metadata in registry',
    description: 'Two read-only tools shared the same display icon after the registry migration.',
    severity: 'low',
    status: 'dismissed',
    agentId: 'coding',
    target: 'tools:registry',
    createdAt: daysAgoAt(4, 12, 20),
    evidence: ['Cosmetic only; icon keys now resolve through the shared map.'],
  },
];

/* ── Traffic ──────────────────────────────────────────────────────────────── */

export const TRAFFIC_RANGES: Array<{ id: TrafficRange; label: string }> = [
  { id: '1h', label: '1h' },
  { id: '6h', label: '6h' },
  { id: '24h', label: '24h' },
  { id: '7d', label: '7d' },
];

export interface TrafficSummary {
  requests: number;
  blocked: number;
  errorRate: number;
  avgLatencyMs: number;
}

export const TRAFFIC_SUMMARIES: Record<TrafficRange, TrafficSummary> = {
  '1h': { requests: 162, blocked: 3, errorRate: 0.6, avgLatencyMs: 184 },
  '6h': { requests: 604, blocked: 11, errorRate: 0.8, avgLatencyMs: 201 },
  '24h': { requests: 2418, blocked: 38, errorRate: 0.9, avgLatencyMs: 212 },
  '7d': { requests: 17320, blocked: 204, errorRate: 1.1, avgLatencyMs: 229 },
};

export function buildTrafficSeries(range: TrafficRange): TrafficPoint[] {
  const summary = TRAFFIC_SUMMARIES[range];
  const config: Record<
    TrafficRange,
    { points: number; stepMs: number; seed: number; label: (ts: number) => string }
  > = {
    '1h': {
      points: 12,
      stepMs: 5 * 60_000,
      seed: 1.1,
      label: (ts) => formatClock(new Date(ts).toISOString()),
    },
    '6h': {
      points: 12,
      stepMs: 30 * 60_000,
      seed: 2.3,
      label: (ts) => formatClock(new Date(ts).toISOString()),
    },
    '24h': {
      points: 12,
      stepMs: 2 * 3_600_000,
      seed: 0.8,
      label: (ts) => formatClock(new Date(ts).toISOString()),
    },
    '7d': {
      points: 7,
      stepMs: DAY_MS,
      seed: 1.7,
      label: (ts) =>
        new Date(ts).toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric' }),
    },
  };
  const cfg = config[range];
  const weights = Array.from({ length: cfg.points }, (_, i) => {
    const wave = 1 + 0.32 * Math.sin(i * 0.85 + cfg.seed) + 0.16 * Math.cos(i * 0.4 + cfg.seed * 0.5);
    return Math.max(0.25, wave);
  });
  const totalWeight = weights.reduce((a, b) => a + b, 0);
  const blockedWeights = weights.map((w, i) => Math.max(0.05, w * (0.5 + 0.5 * Math.abs(Math.sin(i + cfg.seed)))));
  const totalBlockedWeight = blockedWeights.reduce((a, b) => a + b, 0);
  const start = Date.now() - (cfg.points - 1) * cfg.stepMs;
  return weights.map((w, i) => ({
    label: cfg.label(start + i * cfg.stepMs),
    requests: Math.round((summary.requests * w) / totalWeight),
    blocked: Math.max(0, Math.round((summary.blocked * blockedWeights[i]) / totalBlockedWeight)),
  }));
}

export const TRAFFIC_ROUTES: Array<{
  method: 'GET' | 'POST';
  path: string;
  calls: number;
  p50: number;
  errorRate: number;
}> = [
  { method: 'POST', path: '/v1/chat/completions', calls: 964, p50: 412, errorRate: 0.4 },
  { method: 'GET', path: '/v1/tools', calls: 512, p50: 38, errorRate: 0 },
  { method: 'POST', path: '/v1/tools/execute', calls: 287, p50: 198, errorRate: 1.2 },
  { method: 'POST', path: '/api/history/sessions', calls: 214, p50: 64, errorRate: 0.5 },
  { method: 'GET', path: '/v1/system/health', calls: 198, p50: 12, errorRate: 0 },
  { method: 'POST', path: '/api/history/append', calls: 146, p50: 82, errorRate: 2.1 },
  { method: 'POST', path: '/webhooks/partner-sync', calls: 97, p50: 144, errorRate: 12.4 },
];

export const TRAFFIC_SOURCES: Array<{ name: string; requests: number; share: number }> = [
  { name: 'Main agent', requests: 1184, share: 49 },
  { name: 'Ops agent', requests: 512, share: 21 },
  { name: 'Research agent', requests: 362, share: 15 },
  { name: 'Coding agent', requests: 243, share: 10 },
  { name: 'Inbound webhooks', requests: 117, share: 5 },
];

/* ── Tool executions ──────────────────────────────────────────────────────── */

export type ToolCategory = 'Web' | 'Code' | 'Memory' | 'Files' | 'System' | 'Comms';
export type ToolExecStatus = 'success' | 'error' | 'awaiting' | 'denied';

export interface ToolExecutionRecord {
  id: string;
  tool: string;
  category: ToolCategory;
  agentId: AgentId;
  status: ToolExecStatus;
  durationMs?: number;
  startedAt: string;
  args: string;
  output: string;
}

export const SEED_TOOL_EXECUTIONS: ToolExecutionRecord[] = [
  {
    id: 'ex-901',
    tool: 'web_search',
    category: 'Web',
    agentId: 'research',
    status: 'success',
    durationMs: 842,
    startedAt: todayAgo(6),
    args: '{\n  "query": "qdrant snapshot API freeze writes",\n  "max_results": 5\n}',
    output: '5 results · docs.qdrant.tech, github.com/qdrant/qdrant, qdrant.tech/documentation',
  },
  {
    id: 'ex-902',
    tool: 'read_file',
    category: 'Files',
    agentId: 'coding',
    status: 'success',
    durationMs: 64,
    startedAt: todayAgo(12),
    args: '{\n  "path": "src/nexus/infrastructure/adapters/swarm/executor.py"\n}',
    output: '214 lines · 7.8 KB · sha256 9c1e…f04a',
  },
  {
    id: 'ex-903',
    tool: 'run_tests',
    category: 'Code',
    agentId: 'coding',
    status: 'success',
    durationMs: 4210,
    startedAt: todayAgo(19),
    args: '{\n  "pattern": "tests/unit/test_swarm.py",\n  "timeout": 60\n}',
    output: '18 passed in 4.21s',
  },
  {
    id: 'ex-904',
    tool: 'shell.exec',
    category: 'System',
    agentId: 'main',
    status: 'awaiting',
    startedAt: todayAgo(27),
    args: '{\n  "command": "python -m nexus.training.cli import-seed",\n  "batch": false\n}',
    output: 'Awaiting approval · high-risk tool · request apr-101',
  },
  {
    id: 'ex-905',
    tool: 'mcp:postgres.query',
    category: 'Memory',
    agentId: 'ops',
    status: 'awaiting',
    startedAt: todayAgo(31),
    args: "{\n  \"sql\": \"select count(*) from sessions where updated_at > now() - interval '1 day'\"\n}",
    output: 'Awaiting approval · inherited policy · request apr-102',
  },
  {
    id: 'ex-906',
    tool: 'search_memory',
    category: 'Memory',
    agentId: 'research',
    status: 'success',
    durationMs: 1284,
    startedAt: todayAgo(55),
    args: '{\n  "query": "recall latency graph traversal",\n  "limit": 8\n}',
    output: '8 matches · top score 0.87 · 823 ms scoring · 460 ms graph traversal',
  },
  {
    id: 'ex-907',
    tool: 'repo_grep',
    category: 'Code',
    agentId: 'coding',
    status: 'success',
    durationMs: 92,
    startedAt: todayAgo(90),
    args: '{\n  "pattern": "RoutingProvider",\n  "path": "src/nexus"\n}',
    output: '6 matches in 4 files',
  },
  {
    id: 'ex-908',
    tool: 'write_file',
    category: 'Files',
    agentId: 'coding',
    status: 'error',
    durationMs: 41,
    startedAt: yesterdayAt(17, 10),
    args: '{\n  "path": "src/nexus/infrastructure/adapters/llm/routing_provider.py"\n}',
    output: 'PermissionError: file is locked by plan gate (no active plan)',
  },
  {
    id: 'ex-909',
    tool: 'query_traffic',
    category: 'System',
    agentId: 'ops',
    status: 'success',
    durationMs: 520,
    startedAt: yesterdayAt(15, 42),
    args: '{\n  "window": "24h",\n  "group_by": "source"\n}',
    output: '2,418 requests · 3 sources · 1 anomaly',
  },
];

/* ── LLM recordings ───────────────────────────────────────────────────────── */

export interface LlmRecording {
  id: string;
  model: string;
  agentId: AgentId;
  startedAt: string;
  promptTokens: number;
  completionTokens: number;
  latencyMs: number;
  status: 'completed' | 'failed';
  temperature: number;
  maxTokens: number;
  finishReason: string;
  systemPrompt: string;
  userPrompt: string;
  response: string;
}

export const SEED_LLM_RECORDINGS: LlmRecording[] = [
  {
    id: 'rec-731',
    model: 'NEXUS Auto',
    agentId: 'main',
    startedAt: todayAgo(7),
    promptTokens: 1842,
    completionTokens: 412,
    latencyMs: 2380,
    status: 'completed',
    temperature: 0.2,
    maxTokens: 2048,
    finishReason: 'stop',
    systemPrompt:
      'You are the NEXUS Main agent. Plan first, use tools deliberately, cite workspace state, and prefer the smallest safe fix.',
    userPrompt:
      'Audit tool execution permissions for the local workspace. Flag anything that bypasses the approval gate, then recommend the smallest safe fix.',
    response:
      'I reviewed the active tool policy against the runtime registry. Two gaps can bypass the approval gate: shell.exec batch mode and MCP database queries inheriting auto-allow.\n\nSmallest safe fix: match shell.exec on any argument shape and mark mcp:* tools as require_approval.',
  },
  {
    id: 'rec-730',
    model: 'Qwen2.5 Coder 7B',
    agentId: 'coding',
    startedAt: todayAgo(15),
    promptTokens: 964,
    completionTokens: 286,
    latencyMs: 1180,
    status: 'completed',
    temperature: 0.1,
    maxTokens: 1024,
    finishReason: 'stop',
    systemPrompt:
      'You are the NEXUS Coding agent. Read before writing, keep patches minimal, and verify with focused tests.',
    userPrompt:
      'Refactor the provider routing fallback so local-tier failures retry on the primary model without duplicating the request.',
    response:
      'Wrap the local completion in try/except LocalTierError and delegate to the primary provider only in the handler. Verified with tests/unit/test_routing_provider.py — 12 passed.',
  },
  {
    id: 'rec-729',
    model: 'Qwen 3.5 9B',
    agentId: 'ops',
    startedAt: todayAgo(41),
    promptTokens: 712,
    completionTokens: 154,
    latencyMs: 940,
    status: 'completed',
    temperature: 0.2,
    maxTokens: 1024,
    finishReason: 'stop',
    systemPrompt:
      'You are the NEXUS Ops agent. Summarize system health, CI, and traffic anomalies with clear owners.',
    userPrompt: 'Summarize the failing CI checks on main and tell me who owns each one.',
    response:
      'Two checks are failing on main: test (py3.11) times out in test_plan_gate (owner: Tron) and lint reports 2 unused imports in executor.py (owner: Xenom). 11 checks passed.',
  },
  {
    id: 'rec-728',
    model: 'NEXUS Auto',
    agentId: 'research',
    startedAt: todayAgo(78),
    promptTokens: 2210,
    completionTokens: 538,
    latencyMs: 3120,
    status: 'completed',
    temperature: 0.3,
    maxTokens: 2048,
    finishReason: 'stop',
    systemPrompt:
      'You are the NEXUS Research agent. Cross-check sources, separate evidence from inference, and cite where claims came from.',
    userPrompt:
      'Memory recall feels slow on large workspaces. Where is the time going and what should we tune first?',
    response:
      'Concept graph traversal accounts for ~56% of recall latency on workspaces above 2k memories. Cap traversal at 2 hops and prefetch memory IDs only; p50 should drop from 1.28s to ~640ms.',
  },
  {
    id: 'rec-727',
    model: 'Qwen2.5 Coder 7B',
    agentId: 'coding',
    startedAt: todayAgo(140),
    promptTokens: 480,
    completionTokens: 0,
    latencyMs: 15_000,
    status: 'failed',
    temperature: 0.1,
    maxTokens: 2048,
    finishReason: 'timeout',
    systemPrompt:
      'You are the NEXUS Coding agent. Read before writing, keep patches minimal, and verify with focused tests.',
    userPrompt: 'Generate a full migration plan for all project schemas.',
    response: '',
  },
  {
    id: 'rec-726',
    model: 'DeepSeek V4.1 Flash',
    agentId: 'main',
    startedAt: yesterdayAt(17, 25),
    promptTokens: 1330,
    completionTokens: 298,
    latencyMs: 1620,
    status: 'completed',
    temperature: 0.2,
    maxTokens: 2048,
    finishReason: 'stop',
    systemPrompt:
      'You are the NEXUS Main agent. Plan first, use tools deliberately, cite workspace state, and prefer the smallest safe fix.',
    userPrompt: 'Plan a safe asset sync for the Qdrant snapshot archive and tell me what could break.',
    response:
      'Freeze writes, snapshot nexus_memory, stage to the primary object store with checksum verification, then replicate to the archive. The archive has ~12 GB free — enough for one snapshot, not two.',
  },
  {
    id: 'rec-725',
    model: 'NEXUS Auto',
    agentId: 'research',
    startedAt: yesterdayAt(9, 40),
    promptTokens: 1755,
    completionTokens: 420,
    latencyMs: 2460,
    status: 'completed',
    temperature: 0.3,
    maxTokens: 2048,
    finishReason: 'stop',
    systemPrompt:
      'You are the NEXUS Research agent. Cross-check sources, separate evidence from inference, and cite where claims came from.',
    userPrompt: 'Extract the required fields from the skill manifest schema and show a minimal valid example.',
    response:
      'Required fields: name, description, triggers, and version. A minimal valid manifest contains just those four keys; optional tools and instructions can be added later.',
  },
];

/* ── Logs ─────────────────────────────────────────────────────────────────── */

export type LogLevel = 'error' | 'warn' | 'info' | 'debug';
export type LogSource = 'api' | 'scheduler' | 'agent-runtime' | 'tool-executor' | 'memory' | 'system';

export interface LogEntry {
  id: string;
  timestamp: string;
  level: LogLevel;
  source: LogSource;
  message: string;
  meta: string;
}

export const SEED_LOGS: LogEntry[] = [
  {
    id: 'log-01',
    timestamp: todayAgo(2),
    level: 'error',
    source: 'tool-executor',
    message: 'Tool execution failed: write_file blocked by plan gate',
    meta: '{"tool":"write_file","agent":"coding","code":"PLAN_GATE"}',
  },
  {
    id: 'log-02',
    timestamp: todayAgo(4),
    level: 'info',
    source: 'api',
    message: 'POST /v1/chat/completions 200 1.42s',
    meta: '{"model":"nexus-auto","stream":true,"tokens":412}',
  },
  {
    id: 'log-03',
    timestamp: todayAgo(7),
    level: 'warn',
    source: 'api',
    message: 'Rate limit approaching for tenant local (82% of 600 rpm)',
    meta: '{"tenant":"local","window":"60s","used":492,"limit":600}',
  },
  {
    id: 'log-04',
    timestamp: todayAgo(12),
    level: 'info',
    source: 'tool-executor',
    message: 'read_file completed for coding agent',
    meta: '{"path":"src/nexus/infrastructure/adapters/swarm/executor.py","ms":64}',
  },
  {
    id: 'log-05',
    timestamp: todayAgo(18),
    level: 'info',
    source: 'scheduler',
    message: 'Asset sync job sync-2201 completed (4 assets, 18.4 MB)',
    meta: '{"job":"sync-2201","target":"s3://nexus-assets-prod","duration_ms":2400}',
  },
  {
    id: 'log-06',
    timestamp: todayAgo(24),
    level: 'warn',
    source: 'tool-executor',
    message: 'shell.exec requires approval; queued request apr-101',
    meta: '{"request":"apr-101","agent":"main","risk":"high"}',
  },
  {
    id: 'log-07',
    timestamp: todayAgo(31),
    level: 'error',
    source: 'api',
    message: 'POST /webhooks/partner-sync 401 signature mismatch',
    meta: '{"source":"partner-sync","status":401,"count_window":38}',
  },
  {
    id: 'log-08',
    timestamp: todayAgo(38),
    level: 'warn',
    source: 'agent-runtime',
    message: 'Context compacted: folded 12 messages into 1 summary',
    meta: '{"session":"conv-audit-permissions","kept":8,"dropped":12,"elapsed_ms":640}',
  },
  {
    id: 'log-09',
    timestamp: todayAgo(52),
    level: 'info',
    source: 'scheduler',
    message: 'Workspace backup completed: nexus_memory + Neo4j dump',
    meta: '{"collections":["nexus_memory"],"duration_ms":14200}',
  },
  {
    id: 'log-10',
    timestamp: todayAgo(64),
    level: 'debug',
    source: 'memory',
    message: 'Recall query finished in 128ms (8 matches)',
    meta: '{"k":8,"scoring_ms":72,"graph_ms":56,"top_score":0.87}',
  },
  {
    id: 'log-11',
    timestamp: todayAgo(78),
    level: 'info',
    source: 'agent-runtime',
    message: 'Session conv-audit-permissions resumed by Main agent',
    meta: '{"agent":"main","model":"nexus-auto"}',
  },
  {
    id: 'log-12',
    timestamp: todayAgo(96),
    level: 'error',
    source: 'memory',
    message: 'Qdrant scroll retry 2/3 after timeout',
    meta: '{"collection":"nexus_memory","attempt":2,"timeout_ms":2000}',
  },
  {
    id: 'log-13',
    timestamp: todayAgo(128),
    level: 'info',
    source: 'api',
    message: 'GET /v1/system/health 200 4ms',
    meta: '{"tools_loaded":107,"status":"healthy"}',
  },
  {
    id: 'log-14',
    timestamp: todayAgo(180),
    level: 'debug',
    source: 'api',
    message: 'SSE stream closed cleanly after 412 tokens',
    meta: '{"session":"conv-release-notes","finish_reason":"stop"}',
  },
  {
    id: 'log-15',
    timestamp: yesterdayAt(22, 12),
    level: 'info',
    source: 'system',
    message: 'Server started on 127.0.0.1:8000 (tools loaded: 107)',
    meta: '{"env":"local","auth":"fail-closed","sandbox":"docker"}',
  },
];

/* ── Assets ───────────────────────────────────────────────────────────────── */

export type AssetType = 'model' | 'dataset' | 'prompt' | 'skill' | 'artifact';
export type AssetStatus = 'synced' | 'out_of_sync' | 'error';

export interface AssetItem {
  id: string;
  name: string;
  type: AssetType;
  version: string;
  size: number;
  status: AssetStatus;
  source: string;
  updatedAt: string;
  checksum: string;
  tags: string[];
  description: string;
}

export const SEED_ASSETS: AssetItem[] = [
  {
    id: 'ast-01',
    name: 'Qwen2.5 Coder 7B Instruct',
    type: 'model',
    version: 'q4_k_m',
    size: 4_680_000_000,
    status: 'synced',
    source: 'LM Studio',
    updatedAt: daysAgoAt(1, 8, 15),
    checksum: 'sha256:4f9c…a1d2',
    tags: ['local', 'code'],
    description: 'Quantized coding model served by LM Studio for routing low-complexity work.',
  },
  {
    id: 'ast-02',
    name: 'Qwen 3.5 9B',
    type: 'model',
    version: 'q4_k_m',
    size: 5_900_000_000,
    status: 'synced',
    source: 'LM Studio',
    updatedAt: daysAgoAt(1, 8, 12),
    checksum: 'sha256:8bd1…77e0',
    tags: ['local', 'reasoning'],
    description: 'Reasoning model for the local tier; uses reasoning_content for chain-of-thought.',
  },
  {
    id: 'ast-03',
    name: 'nexus_memory snapshot',
    type: 'dataset',
    version: 'v2.4-rc1',
    size: 312_000_000,
    status: 'out_of_sync',
    source: 'Qdrant',
    updatedAt: todayAgo(52),
    checksum: 'sha256:1e77…c9b4',
    tags: ['vector', 'memory'],
    description: 'Snapshot of the nexus_memory collection captured before the recall tuning pass.',
  },
  {
    id: 'ast-04',
    name: 'Release notes skill',
    type: 'skill',
    version: '1.2.0',
    size: 18_000,
    status: 'synced',
    source: 'Workspace',
    updatedAt: daysAgoAt(2, 17, 40),
    checksum: 'sha256:5a02…e8f1',
    tags: ['release', 'writing'],
    description: 'Turns merged pull requests into concise, grouped release notes.',
  },
  {
    id: 'ast-05',
    name: 'Tool policy prompt',
    type: 'prompt',
    version: 'v3',
    size: 6_200,
    status: 'synced',
    source: 'Workspace',
    updatedAt: todayAgo(44),
    checksum: 'sha256:0c6d…b3a9',
    tags: ['system', 'policy'],
    description: 'System prompt fragment describing approval rules and tool safety boundaries.',
  },
  {
    id: 'ast-06',
    name: 'Seed corpus (training-coding)',
    type: 'dataset',
    version: '2026-12-14',
    size: 84_000_000,
    status: 'synced',
    source: 'Workspace',
    updatedAt: daysAgoAt(2, 6, 30),
    checksum: 'sha256:d3f8…9a41',
    tags: ['training', 'corpus'],
    description: 'Imported coding scenarios used by the import-seed training CLI.',
  },
  {
    id: 'ast-07',
    name: 'Evaluation golden set',
    type: 'dataset',
    version: '1.1.0',
    size: 96_000,
    status: 'out_of_sync',
    source: 'Workspace',
    updatedAt: daysAgoAt(1, 19, 5),
    checksum: 'sha256:6b2e…f7c3',
    tags: ['evals', 'golden'],
    description: 'Golden questions and expected checks used by `nexus eval` against the live LLM.',
  },
  {
    id: 'ast-08',
    name: 'Sandbox runner image',
    type: 'artifact',
    version: 'sha-9c1e',
    size: 1_200_000_000,
    status: 'error',
    source: 'Docker',
    updatedAt: daysAgoAt(1, 21, 10),
    checksum: 'sha256:9c1e…f04a',
    tags: ['sandbox', 'runtime'],
    description: 'Docker sandbox image for tool execution. Last replication failed checksum verification.',
  },
];

/* ── Asset sync ───────────────────────────────────────────────────────────── */

export type SyncTargetStatus = 'connected' | 'degraded' | 'offline';

export interface SyncTarget {
  id: string;
  name: string;
  kind: string;
  endpoint: string;
  status: SyncTargetStatus;
  latencyMs: number;
  lastSyncAt: string;
  assets: number;
  enabled: boolean;
  iconKey: 'cloud' | 'database' | 'server' | 'hard-drive';
  note?: string;
}

export const SEED_SYNC_TARGETS: SyncTarget[] = [
  {
    id: 'tgt-01',
    name: 'Primary object store',
    kind: 'S3-compatible',
    endpoint: 's3://nexus-assets-prod',
    status: 'connected',
    latencyMs: 38,
    lastSyncAt: todayAgo(14),
    assets: 8,
    enabled: true,
    iconKey: 'cloud',
  },
  {
    id: 'tgt-02',
    name: 'Qdrant vector index',
    kind: 'Vector store',
    endpoint: 'http://127.0.0.1:6333',
    status: 'connected',
    latencyMs: 12,
    lastSyncAt: todayAgo(9),
    assets: 3,
    enabled: true,
    iconKey: 'database',
  },
  {
    id: 'tgt-03',
    name: 'Postgres metadata mirror',
    kind: 'PostgreSQL 16',
    endpoint: 'postgres://localhost:5432/nexus',
    status: 'connected',
    latencyMs: 21,
    lastSyncAt: todayAgo(9),
    assets: 8,
    enabled: true,
    iconKey: 'server',
  },
  {
    id: 'tgt-04',
    name: 'Local snapshot archive',
    kind: 'Filesystem',
    endpoint: 'backups/asset-snapshots',
    status: 'degraded',
    latencyMs: 4,
    lastSyncAt: todayAgo(210),
    assets: 6,
    enabled: true,
    iconKey: 'hard-drive',
    note: 'Low disk headroom (12% free)',
  },
];

export interface SyncJob {
  id: string;
  targetName: string;
  assets: number;
  size: string;
  duration: string;
  status: 'success' | 'failed' | 'warning' | 'running';
  startedAt: string;
  note?: string;
}

export const SEED_SYNC_JOBS: SyncJob[] = [
  {
    id: 'sync-2201',
    targetName: 'Primary object store',
    assets: 4,
    size: '18.4 MB',
    duration: '2.4 s',
    status: 'success',
    startedAt: todayAgo(14),
  },
  {
    id: 'sync-2200',
    targetName: 'Qdrant vector index',
    assets: 2,
    size: '6.1 MB',
    duration: '0.9 s',
    status: 'success',
    startedAt: todayAgo(9),
  },
  {
    id: 'sync-2199',
    targetName: 'Local snapshot archive',
    assets: 1,
    size: '312 MB',
    duration: '18.2 s',
    status: 'warning',
    startedAt: todayAgo(210),
    note: 'Checksum retried 2× · disk headroom low',
  },
  {
    id: 'sync-2198',
    targetName: 'Postgres metadata mirror',
    assets: 8,
    size: '1.2 MB',
    duration: '1.1 s',
    status: 'success',
    startedAt: yesterdayAt(23, 5),
  },
  {
    id: 'sync-2197',
    targetName: 'Primary object store',
    assets: 3,
    size: '14.2 MB',
    duration: '2.0 s',
    status: 'failed',
    startedAt: yesterdayAt(18, 30),
    note: 'Connection reset by peer',
  },
];

/* ── MCP servers ──────────────────────────────────────────────────────────── */

export interface McpServer {
  id: string;
  name: string;
  transport: 'stdio' | 'http';
  endpoint: string;
  status: 'connected' | 'disconnected' | 'error';
  enabled: boolean;
  description: string;
  tools: string[];
  resources: string[];
}

export const SEED_MCP_SERVERS: McpServer[] = [
  {
    id: 'mcp-01',
    name: 'nexus-mcp',
    transport: 'stdio',
    endpoint: 'python scripts/nexus_mcp.py',
    status: 'connected',
    enabled: true,
    description: 'Blackboard bridge exposing NEXUS swarm coordination as native MCP tools and resources.',
    tools: [
      'next_task',
      'claim_task',
      'resolve_task',
      'plan_create',
      'plan_begin',
      'plan_step',
      'plan_finish',
      'plan_check_file',
      'memory_put',
      'memory_query',
      'consensus_propose',
      'consensus_review',
      'consensus_vote',
      'git_status',
      'heartbeat',
      'check_inbox',
      'progress',
      'ask_ceo',
    ],
    resources: [
      'nexus://tasks/pending',
      'nexus://state/current',
      'nexus://board/plans',
      'nexus://board/consensus',
      'nexus://memory/recent',
    ],
  },
  {
    id: 'mcp-02',
    name: 'filesystem',
    transport: 'stdio',
    endpoint: 'npx -y @modelcontextprotocol/server-filesystem ./workspace',
    status: 'connected',
    enabled: true,
    description: 'Read-only access to the local workspace tree for research and review tasks.',
    tools: ['read_file', 'list_directory', 'search_files'],
    resources: ['file://workspace'],
  },
  {
    id: 'mcp-03',
    name: 'github',
    transport: 'http',
    endpoint: 'https://mcp.github.local/sse',
    status: 'disconnected',
    enabled: false,
    description: 'Pull requests, checks, and issue comments. Needs a personal access token before it can connect.',
    tools: ['list_prs', 'get_issue', 'create_comment', 'list_checks'],
    resources: ['repo://nexus/main'],
  },
  {
    id: 'mcp-04',
    name: 'postgres',
    transport: 'stdio',
    endpoint: 'uvx mcp-server-postgres postgres://localhost:5432/nexus',
    status: 'disconnected',
    enabled: false,
    description: 'Inspect tables and run read-only queries against the local Postgres mirror.',
    tools: ['query', 'list_tables', 'describe_table'],
    resources: ['db://nexus/public'],
  },
];

/* ── Skills ───────────────────────────────────────────────────────────────── */

export interface SkillItem {
  id: string;
  name: string;
  description: string;
  trigger: string;
  tools: string[];
  version: string;
  enabled: boolean;
  instructions: string;
}

export const SEED_SKILLS: SkillItem[] = [
  {
    id: 'sk-01',
    name: 'Deep research',
    description: 'Plan searches, cross-check sources, and return a cited synthesis.',
    trigger: '/research · “research this”',
    tools: ['web_search', 'read_page', 'search_memory'],
    version: '2.1.0',
    enabled: true,
    instructions:
      '1. Restate the question and list what evidence would change the answer.\n2. Run at least two independent searches and read the primary sources.\n3. Separate verified facts from inference and cite each claim.\n4. End with the strongest counter-point you could not rule out.',
  },
  {
    id: 'sk-02',
    name: 'Code review',
    description: 'Inspect a diff for correctness, security, and missing tests.',
    trigger: 'review PR · /review',
    tools: ['git_diff', 'read_file', 'run_tests'],
    version: '1.4.2',
    enabled: true,
    instructions:
      '1. Read the changed files and their callers before commenting.\n2. Look for behavior regressions, security issues, and missing tests first.\n3. Keep nits separate from blocking findings.\n4. Suggest the smallest patch that fixes each issue.',
  },
  {
    id: 'sk-03',
    name: 'Incident triage',
    description: 'Correlate logs, traffic, and recent changes during an incident.',
    trigger: 'incident · /triage',
    tools: ['query_logs', 'query_traffic', 'git_log'],
    version: '1.1.0',
    enabled: true,
    instructions:
      '1. Establish the impact window and affected endpoints.\n2. Correlate errors in logs with traffic anomalies and recent deploys.\n3. Propose the safest reversible mitigation first.\n4. Record a follow-up finding for anything unexplained.',
  },
  {
    id: 'sk-04',
    name: 'Release notes',
    description: 'Turn merged changes into concise, grouped release notes.',
    trigger: 'release notes · /notes',
    tools: ['git_log', 'read_file'],
    version: '1.2.0',
    enabled: true,
    instructions:
      '1. Collect merged pull requests since the last tag.\n2. Group into Highlights, Fixes, and Upgrade notes.\n3. Lead each bullet with the user-visible effect.\n4. Omit internal chores unless they need operator action.',
  },
  {
    id: 'sk-05',
    name: 'Memory curation',
    description: 'Find duplicate or stale memories and propose merges.',
    trigger: '/curate-memory',
    tools: ['search_memory', 'get_concepts', 'delete_memory'],
    version: '0.9.0',
    enabled: false,
    instructions:
      '1. Cluster memories by concept and cosine similarity.\n2. Flag pairs above 0.92 similarity for review.\n3. Propose a merged summary before deleting anything.\n4. Never delete memories tagged “decision” without approval.',
  },
  {
    id: 'sk-06',
    name: 'Rule author',
    description: 'Draft interception rules from a plain-language policy.',
    trigger: '/rule',
    tools: ['read_file', 'write_file'],
    version: '1.0.0',
    enabled: false,
    instructions:
      '1. Translate the policy into a match pattern plus action.\n2. Show three example requests and how the rule would score them.\n3. Require approval before enabling a blocking rule.\n4. Write the rule in test mode first.',
  },
];

/* ── Tools registry ───────────────────────────────────────────────────────── */

export interface ToolDef {
  id: string;
  name: string;
  description: string;
  category: ToolCategory;
  source: 'Built-in' | 'MCP' | 'Custom';
  enabled: boolean;
  usageCount: number;
  lastUsedAt: string;
  tags?: string[];
  requiresApproval?: boolean;
  inputSchema?: Record<string, unknown> | null;
}

export const SEED_TOOLS: ToolDef[] = [
  {
    id: 'tool-read-file',
    name: 'read_file',
    description: 'Read a UTF-8 file from the workspace or project tree.',
    category: 'Files',
    source: 'Built-in',
    enabled: true,
    usageCount: 412,
    lastUsedAt: todayAgo(3),
  },
  {
    id: 'tool-write-file',
    name: 'write_file',
    description: 'Create or overwrite a workspace file (plan gate enforced).',
    category: 'Files',
    source: 'Built-in',
    enabled: true,
    usageCount: 87,
    lastUsedAt: todayAgo(35),
  },
  {
    id: 'tool-repo-grep',
    name: 'repo_grep',
    description: 'Search repository files with a regular expression.',
    category: 'Code',
    source: 'Built-in',
    enabled: true,
    usageCount: 164,
    lastUsedAt: todayAgo(12),
  },
  {
    id: 'tool-run-tests',
    name: 'run_tests',
    description: 'Run the configured test suite or a targeted test pattern.',
    category: 'Code',
    source: 'Built-in',
    enabled: true,
    usageCount: 73,
    lastUsedAt: todayAgo(19),
  },
  {
    id: 'tool-run-script',
    name: 'run_tool_script',
    description: 'Execute a multi-step plan script in one tool call.',
    category: 'Code',
    source: 'Built-in',
    enabled: true,
    usageCount: 21,
    lastUsedAt: todayAgo(22),
  },
  {
    id: 'tool-web-search',
    name: 'web_search',
    description: 'Search the web via DuckDuckGo and return structured results.',
    category: 'Web',
    source: 'Built-in',
    enabled: true,
    usageCount: 156,
    lastUsedAt: todayAgo(6),
  },
  {
    id: 'tool-fetch-url',
    name: 'fetch_url',
    description: 'Fetch a URL and extract readable text.',
    category: 'Web',
    source: 'Built-in',
    enabled: true,
    usageCount: 48,
    lastUsedAt: todayAgo(410),
  },
  {
    id: 'tool-search-memory',
    name: 'search_memory',
    description: 'Search long-term memory across vector and graph indexes.',
    category: 'Memory',
    source: 'Built-in',
    enabled: true,
    usageCount: 231,
    lastUsedAt: todayAgo(55),
  },
  {
    id: 'tool-shell-exec',
    name: 'shell.exec',
    description: 'Run a sandboxed shell command after approval.',
    category: 'System',
    source: 'Built-in',
    enabled: true,
    usageCount: 34,
    lastUsedAt: todayAgo(27),
  },
  {
    id: 'tool-query-traffic',
    name: 'query_traffic',
    description: 'Aggregate inbound and outbound traffic by route or source.',
    category: 'System',
    source: 'MCP',
    enabled: true,
    usageCount: 29,
    lastUsedAt: todayAgo(80),
  },
  {
    id: 'tool-query-logs',
    name: 'query_logs',
    description: 'Search structured runtime logs by level, source, and text.',
    category: 'System',
    source: 'MCP',
    enabled: true,
    usageCount: 51,
    lastUsedAt: todayAgo(8),
  },
  {
    id: 'tool-next-task',
    name: 'next_task',
    description: 'Claim the next task from the NEXUS blackboard for an agent.',
    category: 'Comms',
    source: 'MCP',
    enabled: true,
    usageCount: 12,
    lastUsedAt: todayAgo(140),
  },
  {
    id: 'tool-create-task',
    name: 'create_task',
    description: 'File a follow-up task on the workspace task board.',
    category: 'Comms',
    source: 'Built-in',
    enabled: true,
    usageCount: 18,
    lastUsedAt: todayAgo(66),
  },
  {
    id: 'tool-send-notification',
    name: 'send_notification',
    description: 'Send a notification to workspace operators.',
    category: 'Comms',
    source: 'Built-in',
    enabled: false,
    usageCount: 6,
    lastUsedAt: daysAgoAt(4, 12, 0),
  },
];

/* ── Notifications ────────────────────────────────────────────────────────── */

export type NotificationTone = 'alert' | 'warning' | 'info' | 'success';

export interface NotificationItem {
  id: string;
  title: string;
  body: string;
  tone: NotificationTone;
  source: string;
  read: boolean;
  createdAt: string;
}

export const SEED_NOTIFICATIONS: NotificationItem[] = [
  {
    id: 'ntf-01',
    title: 'Approval requested: shell.exec',
    body: 'Main agent wants to run `python -m nexus.training.cli import-seed` in the workspace sandbox.',
    tone: 'warning',
    source: 'Main agent',
    read: false,
    createdAt: todayAgo(27),
  },
  {
    id: 'ntf-02',
    title: 'Finding flagged: Shell batch mode bypasses approval gate',
    body: 'Main agent reported a high-severity gap in shell.exec permissions during the tool audit.',
    tone: 'alert',
    source: 'Findings',
    read: false,
    createdAt: todayAgo(22),
  },
  {
    id: 'ntf-03',
    title: 'Asset sync degraded',
    body: 'Local snapshot archive is below 15% disk headroom; 2 assets are out of sync.',
    tone: 'warning',
    source: 'Asset Sync',
    read: false,
    createdAt: todayAgo(52),
  },
  {
    id: 'ntf-04',
    title: 'Partner webhook rejected 38 requests',
    body: 'Signature mismatches started after the 09:14 UTC secret rotation.',
    tone: 'warning',
    source: 'Traffic',
    read: false,
    createdAt: todayAgo(36),
  },
  {
    id: 'ntf-05',
    title: 'Nightly eval run finished',
    body: '78% of golden-set cases passed — 7% below the weekly median.',
    tone: 'success',
    source: 'Evals',
    read: true,
    createdAt: todayAgo(140),
  },
  {
    id: 'ntf-06',
    title: 'Workspace backup completed',
    body: 'Qdrant snapshot nexus_memory and the Neo4j dump finished in 14.2s.',
    tone: 'info',
    source: 'Backups',
    read: true,
    createdAt: yesterdayAt(2, 0),
  },
  {
    id: 'ntf-07',
    title: 'Weekly digest ready',
    body: '3 tasks completed, 2 findings resolved, and 17,320 requests handled this week.',
    tone: 'info',
    source: 'NEXUS',
    read: true,
    createdAt: daysAgoAt(3, 8, 0),
  },
];

export interface NotificationPrefs {
  approvals: boolean;
  taskFailures: boolean;
  syncErrors: boolean;
  trafficAnomalies: boolean;
  weeklyDigest: boolean;
}

export const DEFAULT_NOTIFICATION_PREFS: NotificationPrefs = {
  approvals: true,
  taskFailures: true,
  syncErrors: true,
  trafficAnomalies: true,
  weeklyDigest: false,
};

/* ── Interception rules ───────────────────────────────────────────────────── */

export type RuleAction = 'block' | 'allow' | 'approval' | 'redact';

export interface InterceptionRule {
  id: string;
  name: string;
  description: string;
  pattern: string;
  action: RuleAction;
  enabled: boolean;
  matches24h: number;
}

export const SEED_INTERCEPTION_RULES: InterceptionRule[] = [
  {
    id: 'rule-01',
    name: 'Block prompt injection markers',
    description: 'Reject inbound content that tries to override system instructions.',
    pattern: 'body matches /ignore (all|previous) instructions/i',
    action: 'block',
    enabled: true,
    matches24h: 14,
  },
  {
    id: 'rule-02',
    name: 'Redact API keys and tokens',
    description: 'Strip credentials from prompts before they reach a model provider.',
    pattern: 'body matches /(sk-[a-z0-9]{16,}|ghp_[A-Za-z0-9]{20,})/',
    action: 'redact',
    enabled: true,
    matches24h: 3,
  },
  {
    id: 'rule-03',
    name: 'Approve shell execution',
    description: 'Hold shell commands until an operator approves them.',
    pattern: 'tool == "shell.exec"',
    action: 'approval',
    enabled: true,
    matches24h: 34,
  },
  {
    id: 'rule-04',
    name: 'Allow workspace reads',
    description: 'Low-risk read operations skip approval and logging noise.',
    pattern: 'tool in ["read_file", "repo_grep", "search_memory"]',
    action: 'allow',
    enabled: true,
    matches24h: 812,
  },
  {
    id: 'rule-05',
    name: 'Block outbound non-allowlisted hosts',
    description: 'Prevent tool calls from reaching unapproved external hosts.',
    pattern: 'host not in allowlist("api.openai.com", "127.0.0.1")',
    action: 'block',
    enabled: false,
    matches24h: 0,
  },
  {
    id: 'rule-06',
    name: 'Approve MCP server mutations',
    description: 'Require human review before MCP servers change external state.',
    pattern: 'source == "mcp" and method != "read"',
    action: 'approval',
    enabled: true,
    matches24h: 9,
  },
];

/* ── Asset interception ───────────────────────────────────────────────────── */

export type AssetPolicyAction = 'quarantine' | 'redact' | 'approval' | 'flag' | 'block';
export type AssetPolicyMode = 'active' | 'monitor';

export interface AssetPolicy {
  id: string;
  name: string;
  description: string;
  assetTypes: string[];
  action: AssetPolicyAction;
  mode: AssetPolicyMode;
  enabled: boolean;
  scans24h: number;
  condition: string;
}

export const SEED_ASSET_POLICIES: AssetPolicy[] = [
  {
    id: 'pol-01',
    name: 'Quarantine documents containing secrets',
    description:
      'Hold uploaded documents with detected credentials or private keys for operator review.',
    assetTypes: ['Documents'],
    action: 'quarantine',
    mode: 'active',
    enabled: true,
    scans24h: 128,
    condition: 'type == "document" and contains(secrets)',
  },
  {
    id: 'pol-02',
    name: 'Redact PII from datasets',
    description: 'Mask emails, phone numbers, and government IDs before datasets sync.',
    assetTypes: ['Datasets'],
    action: 'redact',
    mode: 'active',
    enabled: true,
    scans24h: 42,
    condition: 'type == "dataset" and contains(pii)',
  },
  {
    id: 'pol-03',
    name: 'Require approval for large model downloads',
    description: 'Models above 1 GB need an operator decision before entering the workspace.',
    assetTypes: ['Models'],
    action: 'approval',
    mode: 'active',
    enabled: true,
    scans24h: 6,
    condition: 'type == "model" and size > 1 GB',
  },
  {
    id: 'pol-04',
    name: 'Scan prompts for injected instructions',
    description: 'Flag instruction-override patterns in prompts and skill manifests.',
    assetTypes: ['Prompts', 'Skills'],
    action: 'flag',
    mode: 'monitor',
    enabled: true,
    scans24h: 87,
    condition: 'type in ["prompt", "skill"] and matches(injection_pattern)',
  },
  {
    id: 'pol-05',
    name: 'Block unsigned artifacts',
    description: 'Reject artifacts without a matching checksum signature.',
    assetTypes: ['Artifacts'],
    action: 'block',
    mode: 'active',
    enabled: false,
    scans24h: 0,
    condition: 'type == "artifact" and missing(signature)',
  },
];

export type QuarantineStatus = 'pending' | 'released' | 'blocked';

export interface QuarantineItem {
  id: string;
  name: string;
  type: string;
  reason: string;
  policyId: string;
  interceptedAt: string;
  status: QuarantineStatus;
  size: string;
}

export const SEED_QUARANTINE: QuarantineItem[] = [
  {
    id: 'quar-01',
    name: 'partner-onboarding-notes.pdf',
    type: 'Document',
    reason: 'Contains 2 credential-like tokens (applied: Quarantine documents containing secrets)',
    policyId: 'pol-01',
    interceptedAt: todayAgo(33),
    status: 'pending',
    size: '1.4 MB',
  },
  {
    id: 'quar-02',
    name: 'customer-export-2026-12.csv',
    type: 'Dataset',
    reason: 'PII detected: 418 emails, 37 phone numbers (auto-redaction requires review)',
    policyId: 'pol-02',
    interceptedAt: todayAgo(64),
    status: 'pending',
    size: '22.6 MB',
  },
  {
    id: 'quar-03',
    name: 'llama-3.3-70b-instruct-q4.gguf',
    type: 'Model',
    reason: 'Download size 39.6 GB exceeds the 1 GB approval threshold',
    policyId: 'pol-03',
    interceptedAt: yesterdayAt(14, 5),
    status: 'pending',
    size: '39.6 GB',
  },
  {
    id: 'quar-04',
    name: 'internal-runbook.md',
    type: 'Document',
    reason: 'Released after operator review — no credentials found',
    policyId: 'pol-01',
    interceptedAt: yesterdayAt(11, 40),
    status: 'released',
    size: '88 KB',
  },
  {
    id: 'quar-05',
    name: 'tool-wrapper-unsigned.bin',
    type: 'Artifact',
    reason: 'Missing signature manifest',
    policyId: 'pol-05',
    interceptedAt: daysAgoAt(2, 15, 20),
    status: 'blocked',
    size: '4.2 MB',
  },
];

/* ── Approval records ─────────────────────────────────────────────────────── */

export type ApprovalStatus = 'pending' | 'approved' | 'denied';

export interface ApprovalRecord {
  id: string;
  action: string;
  agentId: AgentId;
  risk: Priority;
  status: ApprovalStatus;
  requestedAt: string;
  decidedAt?: string;
  decidedBy?: string;
  reason: string;
  args: string;
  conversationTitle: string;
}

export const SEED_APPROVALS: ApprovalRecord[] = [
  {
    id: 'apr-101',
    action: 'shell.exec',
    agentId: 'main',
    risk: 'high',
    status: 'pending',
    requestedAt: todayAgo(27),
    reason: 'Run the seed importer in the workspace sandbox to refresh the training corpus.',
    args: '{\n  "command": "python -m nexus.training.cli import-seed",\n  "cwd": "C:\\\\Users\\\\ashut\\\\Nexus"\n}',
    conversationTitle: 'Audit tool execution permissions',
  },
  {
    id: 'apr-102',
    action: 'mcp:postgres.query',
    agentId: 'ops',
    risk: 'high',
    status: 'pending',
    requestedAt: todayAgo(31),
    reason: 'Count sessions updated in the last day for the ops digest.',
    args: "{\n  \"sql\": \"select count(*) from sessions where updated_at > now() - interval '1 day'\"\n}",
    conversationTitle: 'Summarize failing CI checks on main',
  },
  {
    id: 'apr-103',
    action: 'webhook.replay',
    agentId: 'ops',
    risk: 'medium',
    status: 'pending',
    requestedAt: todayAgo(74),
    reason: 'Replay 3 failed partner-sync webhooks after the signing secret rotation.',
    args: '{\n  "source": "partner-sync",\n  "limit": 3,\n  "dry_run": false\n}',
    conversationTitle: 'Map inbound webhook traffic anomalies',
  },
  {
    id: 'apr-104',
    action: 'write_file',
    agentId: 'coding',
    risk: 'medium',
    status: 'approved',
    requestedAt: todayAgo(96),
    decidedAt: todayAgo(93),
    decidedBy: 'Local operator',
    reason: 'Patch the provider routing fallback so local failures retry on the primary model.',
    args: '{\n  "path": "src/nexus/infrastructure/adapters/llm/routing_provider.py"\n}',
    conversationTitle: 'Refactor provider routing fallback',
  },
  {
    id: 'apr-105',
    action: 'shell.exec',
    agentId: 'main',
    risk: 'high',
    status: 'denied',
    requestedAt: yesterdayAt(16, 20),
    decidedAt: yesterdayAt(16, 12),
    decidedBy: 'Local operator',
    reason: 'Delete the temporary build cache directory.',
    args: '{\n  "command": "rm -rf .cache/build",\n  "batch": true\n}',
    conversationTitle: 'Release build troubleshooting',
  },
  {
    id: 'apr-106',
    action: 'create_project',
    agentId: 'main',
    risk: 'low',
    status: 'approved',
    requestedAt: yesterdayAt(10, 5),
    decidedAt: yesterdayAt(10, 4),
    decidedBy: 'Local operator',
    reason: 'Create the v2.4 release checklist project.',
    args: '{\n  "name": "release-v2.4",\n  "description": "Release checklist and rollout notes"\n}',
    conversationTitle: 'Draft release notes for v2.4',
  },
  {
    id: 'apr-107',
    action: 'mcp:github.create_comment',
    agentId: 'ops',
    risk: 'low',
    status: 'denied',
    requestedAt: daysAgoAt(2, 13, 0),
    decidedAt: daysAgoAt(2, 12, 50),
    decidedBy: 'Local operator',
    reason: 'Post the release summary to issue #418.',
    args: '{\n  "issue": 418,\n  "body": "Release v2.4 highlights..."\n}',
    conversationTitle: 'Release readiness review',
  },
];

/* ── LLM providers + settings ─────────────────────────────────────────────── */

export interface LlmProvider {
  id: string;
  name: string;
  kind: string;
  endpoint: string;
  status: 'healthy' | 'degraded' | 'offline';
  enabled: boolean;
  models: number;
  latencyMs: number;
  description: string;
}

export const SEED_LLM_PROVIDERS: LlmProvider[] = [
  {
    id: 'nexus-cortex',
    name: 'NEXUS Cortex',
    kind: 'Primary router',
    endpoint: 'local://nexus-cortex',
    status: 'healthy',
    enabled: true,
    models: 4,
    latencyMs: 184,
    description: 'Routes high-complexity turns to the configured cloud model and falls back to local tiers.',
  },
  {
    id: 'lmstudio',
    name: 'LM Studio',
    kind: 'Local tier',
    endpoint: 'http://127.0.0.1:1234/v1',
    status: 'healthy',
    enabled: true,
    models: 3,
    latencyMs: 62,
    description: 'OpenAI-compatible local server for Qwen 3.5 9B and Qwen2.5 Coder 7B.',
  },
  {
    id: 'ollama',
    name: 'Ollama',
    kind: 'Local fallback',
    endpoint: 'http://127.0.0.1:11434',
    status: 'offline',
    enabled: false,
    models: 0,
    latencyMs: 0,
    description: 'Optional secondary local runtime; not detected in this environment.',
  },
];

export interface LlmSettings {
  routingEnabled: boolean;
  localFallback: boolean;
  defaultModelId: string;
  temperature: number;
  maxTokens: number;
}

export const DEFAULT_LLM_SETTINGS: LlmSettings = {
  routingEnabled: true,
  localFallback: true,
  defaultModelId: 'nexus-auto',
  temperature: 0.2,
  maxTokens: 2048,
};

/* ── System settings ──────────────────────────────────────────────────────── */

export interface SystemSettings {
  workspaceName: string;
  landingView: 'dashboard' | 'chat';
  density: 'comfortable' | 'compact';
  reduceMotion: boolean;
  requireApprovalHighRisk: boolean;
  autoDenyMinutes: number;
  auditRetentionDays: number;
  maxSteps: number;
  dailyTokenBudget: number;
  sandboxBackend: 'docker' | 'subprocess';
  streamResponses: boolean;
}

export const DEFAULT_SYSTEM_SETTINGS: SystemSettings = {
  workspaceName: 'Local workspace',
  landingView: 'dashboard',
  density: 'comfortable',
  reduceMotion: false,
  requireApprovalHighRisk: true,
  autoDenyMinutes: 60,
  auditRetentionDays: 90,
  maxSteps: 24,
  dailyTokenBudget: 250_000,
  sandboxBackend: 'docker',
  streamResponses: true,
};

/* ── Small shared helpers ─────────────────────────────────────────────────── */

export function countBy<T, K extends string>(items: T[], key: (item: T) => K): Record<K, number> {
  return items.reduce(
    (acc, item) => {
      const k = key(item);
      acc[k] = (acc[k] ?? 0) + 1;
      return acc;
    },
    {} as Record<K, number>,
  );
}

export function normalizeStoredConversations(value: unknown): Conversation[] | null {
  if (!Array.isArray(value)) return null;
  const conversations = value.filter(
    (item): item is Conversation =>
      Boolean(item) &&
      typeof item === 'object' &&
      typeof (item as Conversation).id === 'string' &&
      Array.isArray((item as Conversation).messages),
  );
  if (conversations.length === 0) return null;
  return conversations;
}
