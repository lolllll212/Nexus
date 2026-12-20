/**
 * Operations sidebar views: Tasks, Findings, Traffic, Tool Execution,
 * LLM Recording, and Logs.
 *
 * Every view is self-contained and interactive: filters, search, detail
 * drawers, editable records, simulated runs, and exports. All state persists
 * under the workspace's `nexus_aw_*` storage keys.
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  AudioLines,
  Ban,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Circle,
  CircleAlert,
  CircleCheck,
  CircleDot,
  CircleX,
  Clock,
  Copy,
  Download,
  Eye,
  FileText,
  Gauge,
  Info,
  Lightbulb,
  ListChecks,
  Loader2,
  Pause,
  Play,
  Plus,
  Radio,
  RefreshCw,
  ScrollText,
  Search,
  ShieldAlert,
  Sparkles,
  Square,
  Tag,
  Terminal,
  Trash2,
  TrendingUp,
  X,
  XCircle,
  Zap,
  type LucideIcon,
} from 'lucide-react';
import {
  SEED_AGENTS,
  SEED_FINDINGS,
  SEED_LLM_RECORDINGS,
  SEED_LOGS,
  SEED_TASKS,
  SEED_TOOL_EXECUTIONS,
  STORAGE_KEYS,
  TRAFFIC_RANGES,
  TRAFFIC_ROUTES,
  TRAFFIC_SOURCES,
  TRAFFIC_SUMMARIES,
  agentById,
  buildTrafficSeries,
  formatClock,
  formatDuration,
  formatFullDateTime,
  formatListTime,
  formatNumber,
  nowIso,
  relativeTime,
  titleCase,
  uid,
  type AgentConfig,
  type AgentId,
  type Finding,
  type FindingSeverity,
  type FindingStatus,
  type LlmRecording,
  type LogEntry,
  type LogLevel,
  type LogSource,
  type Priority,
  type TaskItem,
  type TaskStatus,
  type ToolCategory,
  type ToolExecStatus,
  type ToolExecutionRecord,
  type TrafficPoint,
  type TrafficRange,
} from './workspaceData';
import {
  LLM_RECORDINGS_STORAGE_KEY,
  LOGS_LIVE_STORAGE_KEY,
  TRAFFIC_LIVE_STORAGE_KEY,
  useWorkspaceLiveValue,
} from '../../services/workspaceLive';
import {
  api,
  type DashboardToolExecutions,
  type DashboardWorkspaceTraffic,
} from '../../services/api';
import {
  AgentMark,
  Badge,
  Button,
  Drawer,
  EmptyBlock,
  FilterChips,
  FormField,
  IconButton,
  Modal,
  SearchField,
  Sparkline,
  StatCard,
  Toggle,
  ViewHeader,
  copyText,
  downloadTextFile,
  useStoredState,
  useToast,
  type BadgeTone,
} from './ViewPrimitives';

/* ── Shared badges / helpers ──────────────────────────────────────────────── */

const TASK_STATUS_ORDER: TaskStatus[] = ['queued', 'in_progress', 'blocked', 'done'];
const TASK_STATUS_LABEL: Record<TaskStatus, string> = {
  queued: 'Queued',
  in_progress: 'In progress',
  blocked: 'Blocked',
  done: 'Done',
};
const TASK_STATUS_TONE: Record<TaskStatus, BadgeTone> = {
  queued: 'neutral',
  in_progress: 'info',
  blocked: 'danger',
  done: 'success',
};
const PRIORITY_TONE: Record<Priority, BadgeTone> = {
  high: 'danger',
  medium: 'warning',
  low: 'neutral',
};
const NEXT_TASK_STATUS: Record<TaskStatus, { label: string; next: TaskStatus }> = {
  queued: { label: 'Start', next: 'in_progress' },
  in_progress: { label: 'Complete', next: 'done' },
  blocked: { label: 'Unblock', next: 'in_progress' },
  done: { label: 'Reopen', next: 'queued' },
};

const SEVERITY_ORDER: FindingSeverity[] = ['critical', 'high', 'medium', 'low'];
const SEVERITY_TONE: Record<FindingSeverity, BadgeTone> = {
  critical: 'danger',
  high: 'danger',
  medium: 'warning',
  low: 'neutral',
};
const FINDING_STATUS_ORDER: FindingStatus[] = ['open', 'acknowledged', 'resolved', 'dismissed'];
const FINDING_STATUS_TONE: Record<FindingStatus, BadgeTone> = {
  open: 'warning',
  acknowledged: 'info',
  resolved: 'success',
  dismissed: 'neutral',
};

const TOOL_STATUS_ORDER: ToolExecStatus[] = ['success', 'error', 'awaiting', 'denied'];
const TOOL_STATUS_LABEL: Record<ToolExecStatus, string> = {
  success: 'Success',
  error: 'Error',
  awaiting: 'Awaiting approval',
  denied: 'Denied',
};
const TOOL_STATUS_TONE: Record<ToolExecStatus, BadgeTone> = {
  success: 'success',
  error: 'danger',
  awaiting: 'warning',
  denied: 'danger',
};
const TOOL_CATEGORIES: ToolCategory[] = ['Web', 'Code', 'Memory', 'Files', 'System', 'Comms'];

const LOG_LEVEL_ORDER: LogLevel[] = ['error', 'warn', 'info', 'debug'];
const LOG_LEVEL_TONE: Record<LogLevel, BadgeTone> = {
  error: 'danger',
  warn: 'warning',
  info: 'info',
  debug: 'neutral',
};
const LOG_SOURCES: LogSource[] = [
  'api',
  'agent-runtime',
  'tool-executor',
  'scheduler',
  'memory',
  'system',
];

function formatPercent(value: number): string {
  if (!Number.isFinite(value)) return '0%';
  return value < 1 ? `${value.toFixed(1)}%` : `${value.toFixed(0)}%`;
}

function truncate(value: string, max: number): string {
  const flat = value.replace(/\s+/g, ' ').trim();
  if (flat.length <= max) return flat;
  return `${flat.slice(0, max - 1)}…`;
}

function parseArgsPreview(args: string): string {
  const flat = args.replace(/\s+/g, ' ').trim();
  return truncate(flat, 110);
}

/* ═══════════════════════════════════════════════════════════════════════════
   TASKS
   ═══════════════════════════════════════════════════════════════════════════ */

interface NewTaskDraft {
  title: string;
  description: string;
  agentId: AgentId;
  priority: Priority;
  tags: string;
}

const EMPTY_TASK_DRAFT: NewTaskDraft = {
  title: '',
  description: '',
  agentId: 'main',
  priority: 'medium',
  tags: '',
};

export const TasksView: React.FC = () => {
  const toast = useToast();
  const [agents] = useStoredState<AgentConfig[]>(STORAGE_KEYS.agents, SEED_AGENTS);
  const [tasks, setTasks] = useStoredState<TaskItem[]>(STORAGE_KEYS.tasks, SEED_TASKS);
  const [statusFilter, setStatusFilter] = useState<'all' | TaskStatus>('all');
  const [agentFilter, setAgentFilter] = useState<'all' | string>('all');
  const [query, setQuery] = useState('');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [newOpen, setNewOpen] = useState(false);
  const [draft, setDraft] = useState<NewTaskDraft>(EMPTY_TASK_DRAFT);

  const safeTasks = Array.isArray(tasks) ? tasks : SEED_TASKS;

  const counts = useMemo(() => {
    const base: Record<string, number> = { all: safeTasks.length };
    for (const status of TASK_STATUS_ORDER) base[status] = 0;
    for (const task of safeTasks) base[task.status] = (base[task.status] ?? 0) + 1;
    return base;
  }, [safeTasks]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return safeTasks.filter((task) => {
      if (statusFilter !== 'all' && task.status !== statusFilter) return false;
      if (agentFilter !== 'all' && task.agentId !== agentFilter) return false;
      if (q) {
        const haystack = `${task.title} ${task.description} ${task.tags.join(' ')} ${task.id}`;
        if (!haystack.toLowerCase().includes(q)) return false;
      }
      return true;
    });
  }, [safeTasks, statusFilter, agentFilter, query]);

  const selected = selectedId ? safeTasks.find((task) => task.id === selectedId) ?? null : null;
  const filtersActive = statusFilter !== 'all' || agentFilter !== 'all' || query.trim().length > 0;

  const statusChips = [
    { id: 'all', label: 'All', count: counts.all },
    ...TASK_STATUS_ORDER.map((status) => ({
      id: status,
      label: TASK_STATUS_LABEL[status],
      count: counts[status] ?? 0,
    })),
  ];

  const updateTask = (id: string, patch: Partial<TaskItem>, announce?: string) => {
    setTasks((prev) =>
      (Array.isArray(prev) ? prev : SEED_TASKS).map((task) =>
        task.id === id ? { ...task, ...patch, updatedAt: nowIso() } : task,
      ),
    );
    if (announce) toast(announce, 'success');
  };

  const advanceTask = (task: TaskItem) => {
    const step = NEXT_TASK_STATUS[task.status];
    updateTask(task.id, { status: step.next }, `${task.id} moved to ${TASK_STATUS_LABEL[step.next]}`);
  };

  const deleteTask = (task: TaskItem) => {
    setTasks((prev) =>
      (Array.isArray(prev) ? prev : SEED_TASKS).filter((item) => item.id !== task.id),
    );
    setSelectedId(null);
    toast(`Deleted ${task.id}`, 'info');
  };

  const createTask = () => {
    const title = draft.title.trim();
    if (!title) return;
    const task: TaskItem = {
      id: uid('task'),
      title,
      description: draft.description.trim() || 'No description provided yet.',
      agentId: draft.agentId,
      priority: draft.priority,
      status: 'queued',
      updatedAt: nowIso(),
      tags: draft.tags
        .split(',')
        .map((tag) => tag.trim())
        .filter(Boolean),
    };
    setTasks((prev) => [task, ...(Array.isArray(prev) ? prev : SEED_TASKS)]);
    setDraft(EMPTY_TASK_DRAFT);
    setNewOpen(false);
    setStatusFilter('all');
    setAgentFilter('all');
    setQuery('');
    toast('Task created', 'success');
  };

  const clearFilters = () => {
    setStatusFilter('all');
    setAgentFilter('all');
    setQuery('');
  };

  return (
    <div className="aw-view">
      <ViewHeader
        eyebrow="Operations"
        title="Tasks"
        description="Work queue across the workspace agents. Open a task to inspect or update its status, priority, and owner."
        actions={
          <Button variant="primary" icon={Plus} onClick={() => setNewOpen(true)}>
            New task
          </Button>
        }
      />

      <div className="aw-stats-grid">
        <StatCard label="Total tasks" value={formatNumber(safeTasks.length)} icon={ListChecks} hint="Across all agents" />
        <StatCard
          label="In progress"
          value={formatNumber((counts.queued ?? 0) + (counts.in_progress ?? 0))}
          icon={Activity}
          hint={`${counts.in_progress ?? 0} active · ${counts.queued ?? 0} queued`}
        />
        <StatCard
          label="Blocked"
          value={formatNumber(counts.blocked ?? 0)}
          icon={CircleAlert}
          hint="Needs operator attention"
          deltaTone="down"
        />
        <StatCard
          label="Completed"
          value={formatNumber(counts.done ?? 0)}
          icon={CircleCheck}
          hint="Closed this cycle"
        />
      </div>

      <div className="aw-card aw-toolbar-card">
        <div className="aw-toolbar">
          <FilterChips
            options={statusChips}
            value={statusFilter}
            onChange={(id) => setStatusFilter(id as 'all' | TaskStatus)}
            label="Filter tasks by status"
          />
          <div className="aw-toolbar-spacer" />
          <div className="aw-toolbar-group">
            <select
              className="aw-select"
              aria-label="Filter tasks by agent"
              value={agentFilter}
              onChange={(event) => setAgentFilter(event.target.value)}
            >
              <option value="all">All agents</option>
              {agents.map((agent) => (
                <option key={agent.id} value={agent.id}>
                  {agent.name}
                </option>
              ))}
            </select>
            <SearchField
              value={query}
              onChange={setQuery}
              placeholder="Search tasks…"
              label="Search tasks"
              className="aw-search-compact"
            />
          </div>
        </div>
        {filtersActive ? (
          <div className="aw-filter-summary">
            <span>
              Showing <strong>{filtered.length}</strong> of {safeTasks.length} tasks
            </span>
            <button type="button" className="aw-text-btn" onClick={clearFilters}>
              Clear filters
            </button>
          </div>
        ) : null}
      </div>

      {filtered.length === 0 ? (
        <EmptyBlock
          icon={ListChecks}
          title={safeTasks.length === 0 ? 'No tasks yet' : 'No tasks match these filters'}
          body={
            safeTasks.length === 0
              ? 'Create a task to place work on the agent queue.'
              : 'Adjust the status, agent, or search text to see more work.'
          }
          action={
            safeTasks.length === 0 ? (
              <Button variant="primary" icon={Plus} onClick={() => setNewOpen(true)}>
                New task
              </Button>
            ) : (
              <Button variant="secondary" icon={RotateIcon} onClick={clearFilters}>
                Clear filters
              </Button>
            )
          }
        />
      ) : (
        <div className="aw-item-list">
          {filtered.map((task) => {
            const agent = agentById(agents, task.agentId);
            const step = NEXT_TASK_STATUS[task.status];
            return (
              <article className="aw-item-card aw-task-card" key={task.id}>
                <button
                  type="button"
                  className="aw-item-main"
                  onClick={() => setSelectedId(task.id)}
                  aria-label={`Open task ${task.title}`}
                >
                  <span className="aw-item-topline">
                    <span className="aw-item-id">{task.id}</span>
                    <Badge tone={TASK_STATUS_TONE[task.status]} dot>
                      {TASK_STATUS_LABEL[task.status]}
                    </Badge>
                    <Badge tone={PRIORITY_TONE[task.priority]}>{titleCase(task.priority)} priority</Badge>
                    {task.tags.map((tag) => (
                      <span className="aw-tag" key={tag}>
                        <Tag size={10} aria-hidden="true" />
                        {tag}
                      </span>
                    ))}
                  </span>
                  <span className="aw-item-title">{task.title}</span>
                  <span className="aw-item-desc">{task.description}</span>
                  <span className="aw-item-meta">
                    <span className="aw-agent-inline">
                      <AgentMark agentId={agent.id} agents={agents} size="xs" />
                      {agent.name}
                    </span>
                    <span className="aw-meta-dot" aria-hidden="true" />
                    <span>Updated {relativeTime(task.updatedAt)}</span>
                  </span>
                </button>
                <div className="aw-item-side">
                  <Button variant="secondary" size="sm" icon={ArrowUpRight} onClick={() => advanceTask(task)}>
                    {step.label}
                  </Button>
                  <IconButton
                    label={`Open details for ${task.title}`}
                    icon={Eye}
                    onClick={() => setSelectedId(task.id)}
                  />
                </div>
              </article>
            );
          })}
        </div>
      )}

      <Drawer
        open={Boolean(selected)}
        onClose={() => setSelectedId(null)}
        eyebrow={selected ? selected.id : 'Task'}
        title={selected ? selected.title : 'Task details'}
        subtitle={selected ? `Updated ${formatFullDateTime(selected.updatedAt)}` : undefined}
        footer={
          selected ? (
            <>
              <Button variant="danger" icon={Trash2} onClick={() => deleteTask(selected)}>
                Delete task
              </Button>
              <Button variant="primary" onClick={() => setSelectedId(null)}>
                Done
              </Button>
            </>
          ) : undefined
        }
      >
        {selected ? (
          <div className="aw-detail-stack">
            <span className="aw-agent-inline aw-agent-inline-lg">
              <AgentMark agentId={selected.agentId} agents={agents} size="sm" />
              {agentById(agents, selected.agentId).name}
            </span>
            <p className="aw-detail-text">{selected.description}</p>
            <div className="aw-detail-grid">
              <FormField label="Status">
                <select
                  className="aw-select"
                  value={selected.status}
                  onChange={(event) => {
                    const next = event.target.value as TaskStatus;
                    updateTask(selected.id, { status: next }, `Status set to ${TASK_STATUS_LABEL[next]}`);
                  }}
                >
                  {TASK_STATUS_ORDER.map((status) => (
                    <option key={status} value={status}>
                      {TASK_STATUS_LABEL[status]}
                    </option>
                  ))}
                </select>
              </FormField>
              <FormField label="Priority">
                <select
                  className="aw-select"
                  value={selected.priority}
                  onChange={(event) =>
                    updateTask(selected.id, { priority: event.target.value as Priority })
                  }
                >
                  {(['high', 'medium', 'low'] as Priority[]).map((priority) => (
                    <option key={priority} value={priority}>
                      {titleCase(priority)}
                    </option>
                  ))}
                </select>
              </FormField>
              <FormField label="Owner agent">
                <select
                  className="aw-select"
                  value={selected.agentId}
                  onChange={(event) =>
                    updateTask(selected.id, { agentId: event.target.value as AgentId })
                  }
                >
                  {agents.map((agent) => (
                    <option key={agent.id} value={agent.id}>
                      {agent.name}
                    </option>
                  ))}
                </select>
              </FormField>
            </div>
            <div className="aw-chip-row">
              {selected.tags.length > 0 ? (
                selected.tags.map((tag) => (
                  <span className="aw-tag" key={tag}>
                    <Tag size={10} aria-hidden="true" />
                    {tag}
                  </span>
                ))
              ) : (
                <span className="aw-muted">No tags</span>
              )}
            </div>
            <div className="aw-kv">
              <div className="aw-kv-row">
                <span className="aw-kv-key">Task ID</span>
                <span className="aw-kv-val aw-mono">{selected.id}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Last updated</span>
                <span className="aw-kv-val">{formatFullDateTime(selected.updatedAt)}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Next quick action</span>
                <span className="aw-kv-val">{NEXT_TASK_STATUS[selected.status].label}</span>
              </div>
            </div>
            <div className="aw-detail-actions">
              <Button
                variant="secondary"
                icon={ArrowUpRight}
                onClick={() => advanceTask(selected)}
              >
                {NEXT_TASK_STATUS[selected.status].label} task
              </Button>
            </div>
          </div>
        ) : null}
      </Drawer>

      <Modal
        open={newOpen}
        onClose={() => setNewOpen(false)}
        title="New task"
        description="Queue a unit of work for one of the workspace agents."
        eyebrow="Tasks"
        footer={
          <>
            <Button variant="secondary" onClick={() => setNewOpen(false)}>
              Cancel
            </Button>
            <Button variant="primary" icon={Plus} disabled={!draft.title.trim()} onClick={createTask}>
              Create task
            </Button>
          </>
        }
      >
        <div className="aw-form-grid">
          <FormField label="Title">
            <input
              className="aw-input"
              value={draft.title}
              onChange={(event) => setDraft((prev) => ({ ...prev, title: event.target.value }))}
              placeholder="e.g. Verify approval gate on MCP tools"
              autoFocus
            />
          </FormField>
          <FormField label="Description">
            <textarea
              className="aw-textarea"
              rows={3}
              value={draft.description}
              onChange={(event) =>
                setDraft((prev) => ({ ...prev, description: event.target.value }))
              }
              placeholder="What needs to happen, and how will we verify it?"
            />
          </FormField>
          <div className="aw-detail-grid">
            <FormField label="Owner agent">
              <select
                className="aw-select"
                value={draft.agentId}
                onChange={(event) =>
                  setDraft((prev) => ({ ...prev, agentId: event.target.value as AgentId }))
                }
              >
                {agents.map((agent) => (
                  <option key={agent.id} value={agent.id}>
                    {agent.name}
                  </option>
                ))}
              </select>
            </FormField>
            <FormField label="Priority">
              <select
                className="aw-select"
                value={draft.priority}
                onChange={(event) =>
                  setDraft((prev) => ({ ...prev, priority: event.target.value as Priority }))
                }
              >
                <option value="high">High</option>
                <option value="medium">Medium</option>
                <option value="low">Low</option>
              </select>
            </FormField>
          </div>
          <FormField label="Tags" hint="Comma separated, e.g. security, approvals">
            <input
              className="aw-input"
              value={draft.tags}
              onChange={(event) => setDraft((prev) => ({ ...prev, tags: event.target.value }))}
              placeholder="security, approvals"
            />
          </FormField>
        </div>
      </Modal>
    </div>
  );
};

/* Small alias so the empty-state button keeps an accessible rotate icon. */
const RotateIcon = RefreshCw;

/* ═══════════════════════════════════════════════════════════════════════════
   FINDINGS
   ═══════════════════════════════════════════════════════════════════════════ */

interface NewFindingDraft {
  title: string;
  description: string;
  severity: FindingSeverity;
  target: string;
  evidence: string;
  agentId: AgentId;
}

const EMPTY_FINDING_DRAFT: NewFindingDraft = {
  title: '',
  description: '',
  severity: 'medium',
  target: '',
  evidence: '',
  agentId: 'main',
};

export const FindingsView: React.FC = () => {
  const toast = useToast();
  const [agents] = useStoredState<AgentConfig[]>(STORAGE_KEYS.agents, SEED_AGENTS);
  const [findings, setFindings] = useStoredState<Finding[]>(STORAGE_KEYS.findings, SEED_FINDINGS);
  const [severityFilter, setSeverityFilter] = useState<'all' | FindingSeverity>('all');
  const [statusFilter, setStatusFilter] = useState<'all' | FindingStatus>('all');
  const [query, setQuery] = useState('');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [newOpen, setNewOpen] = useState(false);
  const [draft, setDraft] = useState<NewFindingDraft>(EMPTY_FINDING_DRAFT);

  const safeFindings = Array.isArray(findings) ? findings : SEED_FINDINGS;

  const severityCounts = useMemo(() => {
    const base: Record<string, number> = { all: safeFindings.length };
    for (const severity of SEVERITY_ORDER) base[severity] = 0;
    for (const finding of safeFindings) base[finding.severity] = (base[finding.severity] ?? 0) + 1;
    return base;
  }, [safeFindings]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return safeFindings.filter((finding) => {
      if (severityFilter !== 'all' && finding.severity !== severityFilter) return false;
      if (statusFilter !== 'all' && finding.status !== statusFilter) return false;
      if (q) {
        const haystack = `${finding.title} ${finding.description} ${finding.target} ${finding.agentId}`;
        if (!haystack.toLowerCase().includes(q)) return false;
      }
      return true;
    });
  }, [safeFindings, severityFilter, statusFilter, query]);

  const selected = selectedId
    ? safeFindings.find((finding) => finding.id === selectedId) ?? null
    : null;
  const filtersActive =
    severityFilter !== 'all' || statusFilter !== 'all' || query.trim().length > 0;

  const stats = useMemo(() => {
    const open = safeFindings.filter((finding) => finding.status === 'open').length;
    const high = safeFindings.filter(
      (finding) =>
        (finding.severity === 'high' || finding.severity === 'critical') &&
        finding.status !== 'resolved' &&
        finding.status !== 'dismissed',
    ).length;
    const acknowledged = safeFindings.filter(
      (finding) => finding.status === 'acknowledged',
    ).length;
    const closed = safeFindings.filter(
      (finding) => finding.status === 'resolved' || finding.status === 'dismissed',
    ).length;
    return { open, high, acknowledged, closed };
  }, [safeFindings]);

  const severityChips = [
    { id: 'all', label: 'All', count: severityCounts.all },
    ...SEVERITY_ORDER.map((severity) => ({
      id: severity,
      label: titleCase(severity),
      count: severityCounts[severity] ?? 0,
    })),
  ];

  const updateFinding = (id: string, patch: Partial<Finding>, announce?: string) => {
    setFindings((prev) =>
      (Array.isArray(prev) ? prev : SEED_FINDINGS).map((finding) =>
        finding.id === id ? { ...finding, ...patch } : finding,
      ),
    );
    if (announce) toast(announce, 'success');
  };

  const setStatus = (finding: Finding, status: FindingStatus) => {
    updateFinding(finding.id, { status }, `${finding.id} marked ${titleCase(status)}`);
  };

  const deleteFinding = (finding: Finding) => {
    setFindings((prev) =>
      (Array.isArray(prev) ? prev : SEED_FINDINGS).filter((item) => item.id !== finding.id),
    );
    setSelectedId(null);
    toast(`Deleted ${finding.id}`, 'info');
  };

  const createFinding = () => {
    const title = draft.title.trim();
    if (!title) return;
    const evidence = draft.evidence
      .split('\n')
      .map((line) => line.replace(/^[-•]\s*/, '').trim())
      .filter(Boolean);
    const finding: Finding = {
      id: uid('find'),
      title,
      description: draft.description.trim() || 'No description provided yet.',
      severity: draft.severity,
      status: 'open',
      agentId: draft.agentId,
      target: draft.target.trim() || 'workspace',
      createdAt: nowIso(),
      evidence: evidence.length > 0 ? evidence : ['Reported from the workspace findings panel.'],
    };
    setFindings((prev) => [finding, ...(Array.isArray(prev) ? prev : SEED_FINDINGS)]);
    setDraft(EMPTY_FINDING_DRAFT);
    setNewOpen(false);
    setSeverityFilter('all');
    setStatusFilter('all');
    setQuery('');
    toast('Finding recorded', 'success');
  };

  const clearFilters = () => {
    setSeverityFilter('all');
    setStatusFilter('all');
    setQuery('');
  };

  return (
    <div className="aw-view">
      <ViewHeader
        eyebrow="Operations"
        title="Findings"
        description="Risks, latency tails, and observations raised by agents while working. Acknowledge or resolve each finding with its evidence attached."
        actions={
          <Button variant="primary" icon={Plus} onClick={() => setNewOpen(true)}>
            New finding
          </Button>
        }
      />

      <div className="aw-stats-grid">
        <StatCard label="Open" value={formatNumber(stats.open)} icon={CircleAlert} hint="Not yet acknowledged" />
        <StatCard
          label="High severity"
          value={formatNumber(stats.high)}
          icon={AlertTriangle}
          hint="High or critical, still active"
        />
        <StatCard label="Acknowledged" value={formatNumber(stats.acknowledged)} icon={Eye} hint="Being investigated" />
        <StatCard label="Resolved / dismissed" value={formatNumber(stats.closed)} icon={CircleCheck} hint="Closed findings" />
      </div>

      <div className="aw-card aw-toolbar-card">
        <div className="aw-toolbar">
          <FilterChips
            options={severityChips}
            value={severityFilter}
            onChange={(id) => setSeverityFilter(id as 'all' | FindingSeverity)}
            label="Filter findings by severity"
          />
          <div className="aw-toolbar-spacer" />
          <div className="aw-toolbar-group">
            <select
              className="aw-select"
              aria-label="Filter findings by status"
              value={statusFilter}
              onChange={(event) => setStatusFilter(event.target.value as 'all' | FindingStatus)}
            >
              <option value="all">All statuses</option>
              {FINDING_STATUS_ORDER.map((status) => (
                <option key={status} value={status}>
                  {titleCase(status)}
                </option>
              ))}
            </select>
            <SearchField
              value={query}
              onChange={setQuery}
              placeholder="Search findings…"
              label="Search findings"
              className="aw-search-compact"
            />
          </div>
        </div>
        {filtersActive ? (
          <div className="aw-filter-summary">
            <span>
              Showing <strong>{filtered.length}</strong> of {safeFindings.length} findings
            </span>
            <button type="button" className="aw-text-btn" onClick={clearFilters}>
              Clear filters
            </button>
          </div>
        ) : null}
      </div>

      {filtered.length === 0 ? (
        <EmptyBlock
          icon={Lightbulb}
          title={safeFindings.length === 0 ? 'No findings recorded' : 'No findings match these filters'}
          body={
            safeFindings.length === 0
              ? 'Findings raised by agents will appear here with their supporting evidence.'
              : 'Try another severity or status, or clear the search text.'
          }
          action={
            safeFindings.length === 0 ? (
              <Button variant="primary" icon={Plus} onClick={() => setNewOpen(true)}>
                New finding
              </Button>
            ) : (
              <Button variant="secondary" icon={RefreshCw} onClick={clearFilters}>
                Clear filters
              </Button>
            )
          }
        />
      ) : (
        <div className="aw-item-list">
          {filtered.map((finding) => {
            const agent = agentById(agents, finding.agentId);
            return (
              <article
                className={`aw-item-card aw-finding-card is-sev-${finding.severity}`}
                key={finding.id}
              >
                <button
                  type="button"
                  className="aw-item-main"
                  onClick={() => setSelectedId(finding.id)}
                  aria-label={`Open finding ${finding.title}`}
                >
                  <span className="aw-item-topline">
                    <span className="aw-item-id">{finding.id}</span>
                    <Badge tone={SEVERITY_TONE[finding.severity]} dot>
                      {titleCase(finding.severity)}
                    </Badge>
                    <Badge tone={FINDING_STATUS_TONE[finding.status]}>{titleCase(finding.status)}</Badge>
                    <span className="aw-tag aw-mono">{finding.target}</span>
                  </span>
                  <span className="aw-item-title">{finding.title}</span>
                  <span className="aw-item-desc">{finding.description}</span>
                  <span className="aw-item-meta">
                    <span className="aw-agent-inline">
                      <AgentMark agentId={agent.id} agents={agents} size="xs" />
                      {agent.name}
                    </span>
                    <span className="aw-meta-dot" aria-hidden="true" />
                    <span>{finding.evidence.length} evidence items</span>
                    <span className="aw-meta-dot" aria-hidden="true" />
                    <span>Raised {relativeTime(finding.createdAt)}</span>
                  </span>
                </button>
                <div className="aw-item-side aw-item-side-wrap">
                  {finding.status === 'open' ? (
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => setStatus(finding, 'acknowledged')}
                    >
                      Acknowledge
                    </Button>
                  ) : null}
                  {finding.status === 'open' || finding.status === 'acknowledged' ? (
                    <>
                      <Button
                        variant="primary"
                        size="sm"
                        icon={Check}
                        onClick={() => setStatus(finding, 'resolved')}
                      >
                        Resolve
                      </Button>
                      <IconButton
                        label={`Dismiss ${finding.title}`}
                        icon={Ban}
                        onClick={() => setStatus(finding, 'dismissed')}
                      />
                    </>
                  ) : (
                    <Button
                      variant="secondary"
                      size="sm"
                      icon={RefreshCw}
                      onClick={() => setStatus(finding, 'open')}
                    >
                      Reopen
                    </Button>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}

      <Drawer
        open={Boolean(selected)}
        onClose={() => setSelectedId(null)}
        eyebrow={selected ? `${selected.id} · ${selected.target}` : 'Finding'}
        title={selected ? selected.title : 'Finding details'}
        subtitle={selected ? `Raised ${formatFullDateTime(selected.createdAt)}` : undefined}
        footer={
          selected ? (
            <>
              <Button variant="danger" icon={Trash2} onClick={() => deleteFinding(selected)}>
                Delete
              </Button>
              <Button variant="primary" onClick={() => setSelectedId(null)}>
                Done
              </Button>
            </>
          ) : undefined
        }
      >
        {selected ? (
          <div className="aw-detail-stack">
            <div className="aw-chip-row">
              <Badge tone={SEVERITY_TONE[selected.severity]} dot>
                {titleCase(selected.severity)} severity
              </Badge>
              <Badge tone={FINDING_STATUS_TONE[selected.status]}>{titleCase(selected.status)}</Badge>
              <span className="aw-agent-inline">
                <AgentMark agentId={selected.agentId} agents={agents} size="xs" />
                {agentById(agents, selected.agentId).name}
              </span>
            </div>
            <p className="aw-detail-text">{selected.description}</p>
            <div className="aw-detail-grid">
              <FormField label="Status">
                <select
                  className="aw-select"
                  value={selected.status}
                  onChange={(event) => setStatus(selected, event.target.value as FindingStatus)}
                >
                  {FINDING_STATUS_ORDER.map((status) => (
                    <option key={status} value={status}>
                      {titleCase(status)}
                    </option>
                  ))}
                </select>
              </FormField>
              <FormField label="Severity">
                <select
                  className="aw-select"
                  value={selected.severity}
                  onChange={(event) =>
                    updateFinding(selected.id, {
                      severity: event.target.value as FindingSeverity,
                    })
                  }
                >
                  {SEVERITY_ORDER.map((severity) => (
                    <option key={severity} value={severity}>
                      {titleCase(severity)}
                    </option>
                  ))}
                </select>
              </FormField>
            </div>
            <div className="aw-evidence">
              <h3>Evidence</h3>
              <ul>
                {selected.evidence.map((item, index) => (
                  <li key={index}>{item}</li>
                ))}
              </ul>
            </div>
            <div className="aw-kv">
              <div className="aw-kv-row">
                <span className="aw-kv-key">Target</span>
                <span className="aw-kv-val aw-mono">{selected.target}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Finding ID</span>
                <span className="aw-kv-val aw-mono">{selected.id}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Created</span>
                <span className="aw-kv-val">{formatFullDateTime(selected.createdAt)}</span>
              </div>
            </div>
          </div>
        ) : null}
      </Drawer>

      <Modal
        open={newOpen}
        onClose={() => setNewOpen(false)}
        title="New finding"
        description="Record an observation with the evidence needed to act on it."
        eyebrow="Findings"
        footer={
          <>
            <Button variant="secondary" onClick={() => setNewOpen(false)}>
              Cancel
            </Button>
            <Button variant="primary" icon={Plus} disabled={!draft.title.trim()} onClick={createFinding}>
              Record finding
            </Button>
          </>
        }
      >
        <div className="aw-form-grid">
          <FormField label="Title">
            <input
              className="aw-input"
              value={draft.title}
              onChange={(event) => setDraft((prev) => ({ ...prev, title: event.target.value }))}
              placeholder="e.g. MCP query inherits auto-allow"
              autoFocus
            />
          </FormField>
          <FormField label="Description">
            <textarea
              className="aw-textarea"
              rows={3}
              value={draft.description}
              onChange={(event) =>
                setDraft((prev) => ({ ...prev, description: event.target.value }))
              }
              placeholder="What did you observe and why does it matter?"
            />
          </FormField>
          <div className="aw-detail-grid">
            <FormField label="Severity">
              <select
                className="aw-select"
                value={draft.severity}
                onChange={(event) =>
                  setDraft((prev) => ({ ...prev, severity: event.target.value as FindingSeverity }))
                }
              >
                {SEVERITY_ORDER.map((severity) => (
                  <option key={severity} value={severity}>
                    {titleCase(severity)}
                  </option>
                ))}
              </select>
            </FormField>
            <FormField label="Raised by">
              <select
                className="aw-select"
                value={draft.agentId}
                onChange={(event) =>
                  setDraft((prev) => ({ ...prev, agentId: event.target.value as AgentId }))
                }
              >
                {agents.map((agent) => (
                  <option key={agent.id} value={agent.id}>
                    {agent.name}
                  </option>
                ))}
              </select>
            </FormField>
          </div>
          <FormField label="Target" hint="Route, tool, asset, or system component">
            <input
              className="aw-input"
              value={draft.target}
              onChange={(event) => setDraft((prev) => ({ ...prev, target: event.target.value }))}
              placeholder="e.g. tool:shell.exec"
            />
          </FormField>
          <FormField label="Evidence" hint="One item per line">
            <textarea
              className="aw-textarea"
              rows={4}
              value={draft.evidence}
              onChange={(event) => setDraft((prev) => ({ ...prev, evidence: event.target.value }))}
              placeholder="Tool policy output…&#10;Trace excerpt…"
            />
          </FormField>
        </div>
      </Modal>
    </div>
  );
};

/* ═══════════════════════════════════════════════════════════════════════════
   TRAFFIC
   ═══════════════════════════════════════════════════════════════════════════ */

type RouteSortKey = 'calls' | 'p50' | 'errorRate';

const TrafficChart: React.FC<{ series: TrafficPoint[] }> = ({ series }) => {
  const width = 720;
  const height = 232;
  const padL = 44;
  const padR = 16;
  const padT = 16;
  const padB = 30;
  const innerW = width - padL - padR;
  const innerH = height - padT - padB;
  const maxRequests = Math.max(...series.map((point) => point.requests), 1);
  const maxBlocked = Math.max(...series.map((point) => point.blocked), 1);
  const slot = innerW / Math.max(series.length, 1);
  const barW = Math.min(30, Math.max(6, slot * 0.52));
  const baseline = padT + innerH;
  const yReq = (value: number) => baseline - (value / maxRequests) * innerH;
  const yBlocked = (value: number) =>
    baseline - (value / maxBlocked) * innerH * 0.5 - 4;
  const linePoints = series
    .map((point, index) => {
      const x = padL + index * slot + slot / 2;
      return `${x.toFixed(1)},${yBlocked(point.blocked).toFixed(1)}`;
    })
    .join(' ');
  const ticks = [0, 0.25, 0.5, 0.75, 1];
  const labelStep = series.length > 9 ? 2 : 1;

  return (
    <div className="aw-chart-wrap">
      <div className="aw-chart-legend">
        <span className="aw-chart-legend-item">
          <i className="aw-legend-bar" aria-hidden="true" />
          Requests
        </span>
        <span className="aw-chart-legend-item">
          <i className="aw-legend-line" aria-hidden="true" />
          Blocked
        </span>
      </div>
      <svg
        className="aw-chart"
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label="Traffic requests and blocked counts over time"
      >
        {ticks.map((tick) => {
          const y = padT + innerH - tick * innerH;
          return (
            <g key={tick}>
              <line
                x1={padL}
                x2={width - padR}
                y1={y}
                y2={y}
                className="aw-chart-grid"
              />
              <text x={padL - 8} y={y + 4} textAnchor="end" className="aw-chart-axis">
                {formatNumber(Math.round(maxRequests * tick))}
              </text>
            </g>
          );
        })}

        {series.map((point, index) => {
          const x = padL + index * slot + (slot - barW) / 2;
          const y = yReq(point.requests);
          return (
            <rect
              key={`bar-${point.label}-${index}`}
              x={x}
              y={y}
              width={barW}
              height={Math.max(1, baseline - y)}
              rx={Math.min(4, barW / 2)}
              className="aw-chart-bar"
            >
              <title>
                {point.label}: {formatNumber(point.requests)} requests, {point.blocked} blocked
              </title>
            </rect>
          );
        })}

        <polyline points={linePoints} className="aw-chart-line" />

        {series.map((point, index) => {
          const x = padL + index * slot + slot / 2;
          return (
            <circle
              key={`dot-${point.label}-${index}`}
              cx={x}
              cy={yBlocked(point.blocked)}
              r={2.6}
              className="aw-chart-dot"
            />
          );
        })}

        {series.map((point, index) =>
          index % labelStep === 0 || index === series.length - 1 ? (
            <text
              key={`label-${point.label}-${index}`}
              x={padL + index * slot + slot / 2}
              y={height - 8}
              textAnchor="middle"
              className="aw-chart-axis"
            >
              {point.label}
            </text>
          ) : null,
        )}
      </svg>
    </div>
  );
};

export const TrafficView: React.FC = () => {
  const toast = useToast();
  const [range, setRange] = useState<TrafficRange>('24h');
  const [query, setQuery] = useState('');
  const [sortKey, setSortKey] = useState<RouteSortKey>('calls');

  const liveTraffic = useWorkspaceLiveValue<DashboardWorkspaceTraffic | null>(
    TRAFFIC_LIVE_STORAGE_KEY,
    null,
  );
  const series = useMemo(
    () => liveTraffic?.series?.[range] ?? buildTrafficSeries(range),
    [liveTraffic, range],
  );
  const summary = liveTraffic?.summaries?.[range] ?? TRAFFIC_SUMMARIES[range];
  const blockedShare = summary.requests > 0 ? (summary.blocked / summary.requests) * 100 : 0;

  const sortedRoutes = useMemo(() => {
    const q = query.trim().toLowerCase();
    const rows = TRAFFIC_ROUTES.filter(
      (route) =>
        !q ||
        route.path.toLowerCase().includes(q) ||
        route.method.toLowerCase().includes(q) ||
        (q === 'shown' ? true : false),
    );
    return [...rows].sort((a, b) => {
      if (sortKey === 'calls') return b.calls - a.calls;
      if (sortKey === 'p50') return b.p50 - a.p50;
      return b.errorRate - a.errorRate;
    });
  }, [query, sortKey]);

  const sparkFor = (key: 'requests' | 'blocked') => series.map((point) => point[key]);

  const exportRoutes = () => {
    const header = 'method,path,calls,p50_ms,error_rate_percent';
    const lines = sortedRoutes.map(
      (route) => `${route.method},${route.path},${route.calls},${route.p50},${route.errorRate}`,
    );
    const ok = downloadTextFile(
      `nexus-traffic-routes-${range}.csv`,
      [header, ...lines].join('\n'),
      'text/csv;charset=utf-8',
    );
    toast(ok ? 'Traffic routes exported' : 'Export is unavailable in this browser', ok ? 'success' : 'error');
  };

  return (
    <div className="aw-view">
      <ViewHeader
        eyebrow="Operations"
        title="Traffic"
        description="Inbound and outbound request volume, blocked calls, route latency, and traffic sources across the workspace."
        actions={
          <>
            <Button variant="secondary" icon={Download} onClick={exportRoutes}>
              Export routes
            </Button>
            <span className="aw-live-pill">
              <i aria-hidden="true" />
              Live · sampled
            </span>
          </>
        }
      />

      <div className="aw-toolbar aw-toolbar-bare">
        <FilterChips
          options={TRAFFIC_RANGES.map((item) => ({ id: item.id, label: item.label }))}
          value={range}
          onChange={(id) => setRange(id as TrafficRange)}
          label="Traffic time range"
        />
        <div className="aw-toolbar-spacer" />
        <span className="aw-muted">
          {liveTraffic
            ? 'Window totals are derived from recorded workspace activity.'
            : 'Window totals are deterministic samples for this workspace view.'}
        </span>
      </div>

      <div className="aw-stats-grid">
        <StatCard
          label="Requests"
          value={formatNumber(summary.requests)}
          icon={Activity}
          hint={`over the last ${range}`}
          delta={`${series.length} intervals`}
          deltaTone="neutral"
        />
        <StatCard
          label="Blocked"
          value={formatNumber(summary.blocked)}
          icon={Ban}
          hint={`${blockedShare.toFixed(1)}% of requests`}
          delta="policy enforced"
          deltaTone="down"
        />
        <StatCard
          label="Error rate"
          value={`${summary.errorRate.toFixed(1)}%`}
          icon={CircleAlert}
          hint="Non-2xx responses"
          delta={summary.errorRate > 1 ? 'above baseline' : 'within SLO'}
          deltaTone={summary.errorRate > 1 ? 'up' : 'neutral'}
        />
        <StatCard
          label="Avg latency"
          value={`${summary.avgLatencyMs} ms`}
          icon={Gauge}
          hint="Across all routes"
          delta={summary.avgLatencyMs < 220 ? 'healthy' : 'watch'}
          deltaTone={summary.avgLatencyMs < 220 ? 'neutral' : 'up'}
        />
      </div>

      <div className="aw-card aw-traffic-card">
        <div className="aw-card-head">
          <div>
            <h2 className="aw-card-title">Request volume</h2>
            <p className="aw-card-desc">
              Requests per interval with blocked calls overlaid — last {range}.
            </p>
          </div>
          <div className="aw-chart-side-stats">
            <div>
              <span>Peak interval</span>
              <strong>{formatNumber(Math.max(...series.map((point) => point.requests)))}</strong>
            </div>
            <div>
              <span>Most recent</span>
              <strong>{formatNumber(series[series.length - 1]?.requests ?? 0)}</strong>
            </div>
          </div>
        </div>
        <TrafficChart series={series} />
      </div>

      <div className="aw-grid-2 aw-traffic-lower">
        <div className="aw-card">
          <div className="aw-card-head">
            <div>
              <h2 className="aw-card-title">Routes</h2>
              <p className="aw-card-desc">Endpoint breakdown for the current sample window.</p>
            </div>
            <select
              className="aw-select aw-select-sm"
              aria-label="Sort routes by"
              value={sortKey}
              onChange={(event) => setSortKey(event.target.value as RouteSortKey)}
            >
              <option value="calls">Sort: calls</option>
              <option value="p50">Sort: p50 latency</option>
              <option value="errorRate">Sort: error rate</option>
            </select>
          </div>
          <div className="aw-table-toolbar">
            <SearchField
              value={query}
              onChange={setQuery}
              placeholder="Filter routes by path or method…"
              label="Filter routes"
            />
          </div>
          {sortedRoutes.length === 0 ? (
            <EmptyBlock
              icon={Search}
              title="No routes match"
              body="Try a path fragment such as /v1 or a method such as POST."
              action={
                <Button variant="secondary" size="sm" onClick={() => setQuery('')}>
                  Clear search
                </Button>
              }
            />
          ) : (
            <div className="aw-table-wrap">
              <table className="aw-table">
                <thead>
                  <tr>
                    <th>Endpoint</th>
                    <th className="aw-num">Calls</th>
                    <th className="aw-num">p50</th>
                    <th className="aw-num">Errors</th>
                  </tr>
                </thead>
                <tbody>
                  {sortedRoutes.map((route) => (
                    <tr key={`${route.method}-${route.path}`}>
                      <td>
                        <span className="aw-route-cell">
                          <Badge tone={route.method === 'POST' ? 'info' : 'neutral'}>
                            {route.method}
                          </Badge>
                          <code className="aw-mono">{route.path}</code>
                        </span>
                      </td>
                      <td className="aw-num">{formatNumber(route.calls)}</td>
                      <td className="aw-num">{route.p50} ms</td>
                      <td className="aw-num">
                        <Badge tone={route.errorRate > 5 ? 'danger' : route.errorRate > 0 ? 'warning' : 'success'}>
                          {route.errorRate.toFixed(1)}%
                        </Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="aw-card">
          <div className="aw-card-head">
            <div>
              <h2 className="aw-card-title">Traffic sources</h2>
              <p className="aw-card-desc">Share of requests by agent or inbound origin.</p>
            </div>
          </div>
          <ul className="aw-source-list">
            {TRAFFIC_SOURCES.map((source, index) => (
              <li key={source.name} className="aw-source-row">
                <div className="aw-source-top">
                  <span className="aw-source-name">
                    <i
                      className={`aw-source-dot aw-source-dot-${(index % 4) + 1}`}
                      aria-hidden="true"
                    />
                    {source.name}
                  </span>
                  <span className="aw-source-stat">
                    {formatNumber(source.requests)} · {source.share}%
                  </span>
                </div>
                <div className="aw-meter" aria-hidden="true">
                  <span
                    className={`aw-meter-fill aw-meter-fill-${(index % 4) + 1}`}
                    style={{ width: `${Math.min(100, source.share * 2)}%` }}
                  />
                </div>
              </li>
            ))}
          </ul>
          <div className="aw-card-foot aw-traffic-mini">
            <div>
              <span className="aw-muted">Requests trend</span>
              <Sparkline data={sparkFor('requests')} width={130} height={32} className="aw-spark-ink" />
            </div>
            <div>
              <span className="aw-muted">Blocked trend</span>
              <Sparkline data={sparkFor('blocked')} width={130} height={32} className="aw-spark-warn" />
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};

/* ═══════════════════════════════════════════════════════════════════════════
   TOOL EXECUTION
   ═══════════════════════════════════════════════════════════════════════════ */

export const ToolExecutionView: React.FC = () => {
  const toast = useToast();
  const [agents] = useStoredState<AgentConfig[]>(STORAGE_KEYS.agents, SEED_AGENTS);
  const [executions, setExecutions] = useStoredState<ToolExecutionRecord[]>(
    STORAGE_KEYS.toolExecutions,
    SEED_TOOL_EXECUTIONS,
  );
  const [liveData, setLiveData] = useState<DashboardToolExecutions | null>(null);
  const [syncing, setSyncing] = useState(false);
  const [statusFilter, setStatusFilter] = useState<'all' | ToolExecStatus>('all');
  const [categoryFilter, setCategoryFilter] = useState<'all' | ToolCategory>('all');
  const [query, setQuery] = useState('');
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const loadLive = useCallback(async () => {
    const surface = api as unknown as {
      getDashboardToolExecutions?: (limit?: number) => Promise<DashboardToolExecutions>;
    };
    if (typeof surface.getDashboardToolExecutions !== 'function') return;
    setSyncing(true);
    try {
      const payload = await surface.getDashboardToolExecutions(100);
      setLiveData(payload ?? null);
      if (payload?.live && payload.executions.length > 0) {
        const inferCategory = (toolId: string): ToolCategory => {
          const id = toolId.toLowerCase();
          if (/(write|read|edit|delete|list_dir|move|copy|archive|find_files|tree)/.test(id)) return 'Files';
          if (/(web|http|fetch|search|research)/.test(id)) return 'Web';
          if (/(memory|ledger|graph|blueprint)/.test(id)) return 'Memory';
          if (/(code|python|pytest|shell|git|script|grep|symbol|diff)/.test(id)) return 'Code';
          return 'System';
        };
        const mapped: ToolExecutionRecord[] = payload.executions.map((item) => ({
          id: item.id,
          tool: item.tool_id,
          category: inferCategory(item.tool_id),
          agentId: 'main',
          status:
            item.status === 'awaiting'
              ? 'awaiting'
              : item.status === 'error'
                ? 'error'
                : 'success',
          args: item.params_preview || '{}',
          output: [
            item.error_kind ? `[${item.error_kind}]` : '',
            item.error || 'Completed successfully',
            item.suggested_fix ? `Fix: ${item.suggested_fix}` : '',
          ]
            .filter(Boolean)
            .join(' · '),
          durationMs: Math.round(item.duration_ms ?? 0),
          startedAt: item.ts || nowIso(),
        }));
        setExecutions(mapped);
      }
    } catch {
      /* offline — keep stored/seeded executions */
    } finally {
      setSyncing(false);
    }
  }, [setExecutions]);

  useEffect(() => {
    void loadLive();
  }, [loadLive]);

  const safeExecutions = Array.isArray(executions) ? executions : SEED_TOOL_EXECUTIONS;

  const counts = useMemo(() => {
    const base: Record<string, number> = { all: safeExecutions.length };
    for (const status of TOOL_STATUS_ORDER) base[status] = 0;
    for (const item of safeExecutions) base[item.status] = (base[item.status] ?? 0) + 1;
    return base;
  }, [safeExecutions]);

  const stats = useMemo(() => {
    const done = safeExecutions.filter((item) => item.status === 'success' || item.status === 'error');
    const successes = safeExecutions.filter((item) => item.status === 'success').length;
    const successRate = done.length > 0 ? (successes / done.length) * 100 : 0;
    const durations = safeExecutions
      .map((item) => item.durationMs)
      .filter((value): value is number => typeof value === 'number' && value > 0);
    const avgDuration =
      durations.length > 0 ? durations.reduce((sum, value) => sum + value, 0) / durations.length : 0;
    return {
      successRate,
      avgDuration,
      awaiting: safeExecutions.filter((item) => item.status === 'awaiting').length,
      total: safeExecutions.length,
    };
  }, [safeExecutions]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return safeExecutions.filter((item) => {
      if (statusFilter !== 'all' && item.status !== statusFilter) return false;
      if (categoryFilter !== 'all' && item.category !== categoryFilter) return false;
      if (q) {
        const haystack = `${item.tool} ${item.args} ${item.output} ${item.id} ${item.agentId}`;
        if (!haystack.toLowerCase().includes(q)) return false;
      }
      return true;
    });
  }, [safeExecutions, statusFilter, categoryFilter, query]);

  const selected = selectedId
    ? safeExecutions.find((item) => item.id === selectedId) ?? null
    : null;
  const filtersActive =
    statusFilter !== 'all' || categoryFilter !== 'all' || query.trim().length > 0;

  const statusChips = [
    { id: 'all', label: 'All', count: counts.all },
    ...TOOL_STATUS_ORDER.map((status) => ({
      id: status,
      label: status === 'awaiting' ? 'Awaiting' : TOOL_STATUS_LABEL[status],
      count: counts[status] ?? 0,
    })),
  ];

  const decide = (execution: ToolExecutionRecord, approve: boolean) => {
    setExecutions((prev) =>
      (Array.isArray(prev) ? prev : SEED_TOOL_EXECUTIONS).map((item) => {
        if (item.id !== execution.id) return item;
        return approve
          ? {
              ...item,
              status: 'success' as const,
              durationMs: 642,
              output: `Approved by Local operator · executed successfully · ${truncate(item.output, 64)}`,
            }
          : {
              ...item,
              status: 'denied' as const,
              output: 'Denied by Local operator · request not executed',
            };
      }),
    );
    toast(
      approve ? `Approved ${execution.tool}` : `Denied ${execution.tool}`,
      approve ? 'success' : 'info',
    );
  };

  const clearFilters = () => {
    setStatusFilter('all');
    setCategoryFilter('all');
    setQuery('');
  };

  const copyOutput = async (execution: ToolExecutionRecord) => {
    const ok = await copyText(execution.output);
    toast(ok ? 'Output copied' : 'Could not copy output', ok ? 'success' : 'error');
  };

  return (
    <div className="aw-view">
      <ViewHeader
        eyebrow="Operations"
        title="Tool Execution"
        description="History of every tool call run by workspace agents, including argument payloads, outputs, error-kind breakdown, and calls waiting on operator approval."
        actions={
          <Button
            variant="secondary"
            icon={syncing ? Loader2 : RefreshCw}
            disabled={syncing}
            onClick={() => void loadLive()}
          >
            {syncing ? 'Syncing…' : 'Sync live'}
          </Button>
        }
      />

      {liveData?.stats && Object.keys(liveData.stats.by_error_kind).length > 0 ? (
        <section className="aw-card">
          <div className="aw-card-head">
            <div>
              <h2 className="aw-card-title">Live failure breakdown</h2>
              <p className="aw-card-desc">
                {liveData.stats.failed} failed of {liveData.stats.total} buffered backend call(s) classified by root cause.
              </p>
            </div>
            <Badge tone="warning" dot>
              Live telemetry
            </Badge>
          </div>
          <div className="aw-chip-row">
            {Object.entries(liveData.stats.by_error_kind).map(([kind, count]) => (
              <Badge key={kind} tone={kind === 'plan_gate' || kind === 'approval_required' ? 'warning' : 'danger'}>
                {kind}: {count}
              </Badge>
            ))}
          </div>
        </section>
      ) : null}

      <div className="aw-stats-grid">
        <StatCard label="Tool calls" value={formatNumber(stats.total)} icon={Terminal} hint="Recorded in this workspace" />
        <StatCard
          label="Success rate"
          value={`${stats.successRate.toFixed(0)}%`}
          icon={CheckCircle2}
          hint="Of completed executions"
          delta={stats.successRate >= 90 ? 'healthy' : 'needs review'}
          deltaTone={stats.successRate >= 90 ? 'neutral' : 'down'}
        />
        <StatCard
          label="Awaiting approval"
          value={formatNumber(stats.awaiting)}
          icon={ShieldAlert}
          hint="Paused before execution"
          deltaTone="up"
        />
        <StatCard
          label="Avg duration"
          value={stats.avgDuration >= 1000 ? `${(stats.avgDuration / 1000).toFixed(2)} s` : `${Math.round(stats.avgDuration)} ms`}
          icon={Clock}
          hint="For completed calls"
        />
      </div>

      <div className="aw-card aw-toolbar-card">
        <div className="aw-toolbar">
          <FilterChips
            options={statusChips}
            value={statusFilter}
            onChange={(id) => setStatusFilter(id as 'all' | ToolExecStatus)}
            label="Filter tool executions by status"
          />
          <div className="aw-toolbar-spacer" />
          <div className="aw-toolbar-group">
            <select
              className="aw-select"
              aria-label="Filter tool executions by category"
              value={categoryFilter}
              onChange={(event) => setCategoryFilter(event.target.value as 'all' | ToolCategory)}
            >
              <option value="all">All categories</option>
              {TOOL_CATEGORIES.map((category) => (
                <option key={category} value={category}>
                  {category}
                </option>
              ))}
            </select>
            <SearchField
              value={query}
              onChange={setQuery}
              placeholder="Search tool, args, output…"
              label="Search tool executions"
              className="aw-search-compact"
            />
          </div>
        </div>
        {filtersActive ? (
          <div className="aw-filter-summary">
            <span>
              Showing <strong>{filtered.length}</strong> of {safeExecutions.length} executions
            </span>
            <button type="button" className="aw-text-btn" onClick={clearFilters}>
              Clear filters
            </button>
          </div>
        ) : null}
      </div>

      {filtered.length === 0 ? (
        <EmptyBlock
          icon={Terminal}
          title="No executions match"
          body="Try a different status, category, or search term."
          action={
            <Button variant="secondary" icon={RefreshCw} onClick={clearFilters}>
              Clear filters
            </Button>
          }
        />
      ) : (
        <div className="aw-item-list">
          {filtered.map((execution) => {
            const agent = agentById(agents, execution.agentId);
            return (
              <article className="aw-item-card aw-tool-exec-card" key={execution.id}>
                <button
                  type="button"
                  className="aw-item-main"
                  onClick={() => setSelectedId(execution.id)}
                  aria-label={`Open execution ${execution.tool}`}
                >
                  <span className="aw-item-topline">
                    <span className="aw-item-id">{execution.id}</span>
                    <Badge tone={TOOL_STATUS_TONE[execution.status]} dot>
                      {TOOL_STATUS_LABEL[execution.status]}
                    </Badge>
                    <Badge tone="outline">{execution.category}</Badge>
                    <span className="aw-tag">
                      <span className="aw-agent-inline">
                        <AgentMark agentId={agent.id} agents={agents} size="xs" />
                        {agent.name}
                      </span>
                    </span>
                  </span>
                  <span className="aw-item-title aw-mono">{execution.tool}</span>
                  <code className="aw-args-preview">{parseArgsPreview(execution.args)}</code>
                  <span className="aw-item-meta">
                    <span>{formatListTime(execution.startedAt)}</span>
                    <span className="aw-meta-dot" aria-hidden="true" />
                    <span>
                      {execution.durationMs !== undefined
                        ? formatDuration(execution.durationMs)
                        : 'no duration'}
                    </span>
                    <span className="aw-meta-dot" aria-hidden="true" />
                    <span className="aw-truncate">{truncate(execution.output, 70)}</span>
                  </span>
                </button>
                <div className="aw-item-side">
                  {execution.status === 'awaiting' ? (
                    <>
                      <Button
                        variant="primary"
                        size="sm"
                        icon={Check}
                        onClick={() => decide(execution, true)}
                      >
                        Approve
                      </Button>
                      <Button
                        variant="danger"
                        size="sm"
                        icon={Ban}
                        onClick={() => decide(execution, false)}
                      >
                        Deny
                      </Button>
                    </>
                  ) : (
                    <IconButton
                      label={`View ${execution.tool} execution details`}
                      icon={Eye}
                      onClick={() => setSelectedId(execution.id)}
                    />
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}

      <Drawer
        open={Boolean(selected)}
        onClose={() => setSelectedId(null)}
        eyebrow={selected ? `${selected.id} · ${selected.category}` : 'Execution'}
        title={selected ? selected.tool : 'Tool execution'}
        subtitle={selected ? `Started ${formatFullDateTime(selected.startedAt)}` : undefined}
        footer={
          selected ? (
            selected.status === 'awaiting' ? (
              <>
                <Button variant="danger" icon={Ban} onClick={() => decide(selected, false)}>
                  Deny request
                </Button>
                <Button variant="primary" icon={Check} onClick={() => decide(selected, true)}>
                  Approve and run
                </Button>
              </>
            ) : (
              <>
                <Button variant="secondary" icon={Copy} onClick={() => copyOutput(selected)}>
                  Copy output
                </Button>
                <Button variant="primary" onClick={() => setSelectedId(null)}>
                  Done
                </Button>
              </>
            )
          ) : undefined
        }
      >
        {selected ? (
          <div className="aw-detail-stack">
            <div className="aw-chip-row">
              <Badge tone={TOOL_STATUS_TONE[selected.status]} dot>
                {TOOL_STATUS_LABEL[selected.status]}
              </Badge>
              <Badge tone="outline">{selected.category}</Badge>
              <span className="aw-agent-inline">
                <AgentMark agentId={selected.agentId} agents={agents} size="xs" />
                {agentById(agents, selected.agentId).name}
              </span>
            </div>

            {selected.status === 'awaiting' ? (
              <div className="aw-banner is-warning">
                <ShieldAlert size={15} aria-hidden="true" />
                <div>
                  <strong>Waiting for operator approval</strong>
                  <span>This tool call will not run until you approve it in this panel.</span>
                </div>
              </div>
            ) : null}

            <div className="aw-kv">
              <div className="aw-kv-row">
                <span className="aw-kv-key">Execution ID</span>
                <span className="aw-kv-val aw-mono">{selected.id}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Duration</span>
                <span className="aw-kv-val">
                  {selected.durationMs !== undefined ? formatDuration(selected.durationMs) : 'Not completed'}
                </span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Started</span>
                <span className="aw-kv-val">{formatFullDateTime(selected.startedAt)}</span>
              </div>
            </div>

            <div>
              <h3 className="aw-section-title">Arguments</h3>
              <pre className="aw-code">{selected.args}</pre>
            </div>
            <div>
              <div className="aw-section-head">
                <h3 className="aw-section-title">Output</h3>
                <button type="button" className="aw-text-btn" onClick={() => copyOutput(selected)}>
                  <Copy size={12} aria-hidden="true" /> Copy
                </button>
              </div>
              <pre className="aw-code">{selected.output}</pre>
            </div>
          </div>
        ) : null}
      </Drawer>
    </div>
  );
};

/* ═══════════════════════════════════════════════════════════════════════════
   LLM RECORDING
   ═══════════════════════════════════════════════════════════════════════════ */

const RECORDINGS_KEY = LLM_RECORDINGS_STORAGE_KEY;

export const LlmRecordingView: React.FC = () => {
  const toast = useToast();
  const [agents] = useStoredState<AgentConfig[]>(STORAGE_KEYS.agents, SEED_AGENTS);
  const [recordings, setRecordings] = useStoredState<LlmRecording[]>(
    RECORDINGS_KEY,
    SEED_LLM_RECORDINGS,
  );
  const [statusFilter, setStatusFilter] = useState<'all' | 'completed' | 'failed'>('all');
  const [agentFilter, setAgentFilter] = useState<'all' | string>('all');
  const [query, setQuery] = useState('');
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const safeRecordings = Array.isArray(recordings) ? recordings : SEED_LLM_RECORDINGS;

  const stats = useMemo(() => {
    const completed = safeRecordings.filter((item) => item.status === 'completed');
    const failed = safeRecordings.filter((item) => item.status === 'failed').length;
    const avgLatency =
      safeRecordings.length > 0
        ? safeRecordings.reduce((sum, item) => sum + item.latencyMs, 0) / safeRecordings.length
        : 0;
    const totalTokens = safeRecordings.reduce(
      (sum, item) => sum + item.promptTokens + item.completionTokens,
      0,
    );
    return { completed: completed.length, failed, avgLatency, totalTokens };
  }, [safeRecordings]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return safeRecordings.filter((item) => {
      if (statusFilter !== 'all' && item.status !== statusFilter) return false;
      if (agentFilter !== 'all' && item.agentId !== agentFilter) return false;
      if (q) {
        const haystack = `${item.model} ${item.userPrompt} ${item.response} ${item.id}`;
        if (!haystack.toLowerCase().includes(q)) return false;
      }
      return true;
    });
  }, [safeRecordings, statusFilter, agentFilter, query]);

  const selected = selectedId
    ? safeRecordings.find((item) => item.id === selectedId) ?? null
    : null;

  const statusChips = [
    { id: 'all', label: 'All', count: safeRecordings.length },
    { id: 'completed', label: 'Completed', count: stats.completed },
    { id: 'failed', label: 'Failed', count: stats.failed },
  ];

  const copyRecording = async (recording: LlmRecording, label: string, text: string) => {
    const ok = await copyText(text);
    toast(ok ? `${label} copied` : 'Could not copy', ok ? 'success' : 'error');
  };

  const exportRecording = (recording: LlmRecording) => {
    const ok = downloadTextFile(
      `nexus-recording-${recording.id}.json`,
      JSON.stringify(recording, null, 2),
      'application/json;charset=utf-8',
    );
    toast(ok ? 'Recording exported' : 'Export is unavailable in this browser', ok ? 'success' : 'error');
  };

  const deleteRecording = (recording: LlmRecording) => {
    setRecordings((prev) =>
      (Array.isArray(prev) ? prev : SEED_LLM_RECORDINGS).filter((item) => item.id !== recording.id),
    );
    setSelectedId(null);
    toast(`Deleted recording ${recording.id}`, 'info');
  };

  return (
    <div className="aw-view">
      <ViewHeader
        eyebrow="Operations"
        title="LLM Recording"
        description="Captured model requests and responses for audit and debugging — prompts, sampling settings, token counts, latency, and finish reasons."
        actions={
          <Button
            variant="secondary"
            icon={Download}
            onClick={() => {
              const ok = downloadTextFile(
                'nexus-llm-recordings.json',
                JSON.stringify(filtered, null, 2),
                'application/json;charset=utf-8',
              );
              toast(
                ok ? `Exported ${filtered.length} recordings` : 'Export is unavailable in this browser',
                ok ? 'success' : 'error',
              );
            }}
          >
            Export JSON
          </Button>
        }
      />

      <div className="aw-stats-grid">
        <StatCard label="Recordings" value={formatNumber(safeRecordings.length)} icon={AudioLines} hint="Captured completions" />
        <StatCard label="Completed" value={formatNumber(stats.completed)} icon={CircleCheck} hint={`${stats.failed} failed or timed out`} />
        <StatCard
          label="Avg latency"
          value={stats.avgLatency >= 1000 ? `${(stats.avgLatency / 1000).toFixed(2)} s` : `${Math.round(stats.avgLatency)} ms`}
          icon={TimerIcon}
          hint="End-to-end model call"
        />
        <StatCard label="Total tokens" value={formatNumber(stats.totalTokens)} icon={Sparkles} hint="Prompt + completion" />
      </div>

      <div className="aw-card aw-toolbar-card">
        <div className="aw-toolbar">
          <FilterChips
            options={statusChips}
            value={statusFilter}
            onChange={(id) => setStatusFilter(id as 'all' | 'completed' | 'failed')}
            label="Filter recordings by status"
          />
          <div className="aw-toolbar-spacer" />
          <div className="aw-toolbar-group">
            <select
              className="aw-select"
              aria-label="Filter recordings by agent"
              value={agentFilter}
              onChange={(event) => setAgentFilter(event.target.value)}
            >
              <option value="all">All agents</option>
              {agents.map((agent) => (
                <option key={agent.id} value={agent.id}>
                  {agent.name}
                </option>
              ))}
            </select>
            <SearchField
              value={query}
              onChange={setQuery}
              placeholder="Search prompts or models…"
              label="Search recordings"
              className="aw-search-compact"
            />
          </div>
        </div>
      </div>

      {filtered.length === 0 ? (
        <EmptyBlock
          icon={AudioLines}
          title="No recordings match"
          body="Clear the filters or search text to inspect captured model calls."
          action={
            <Button
              variant="secondary"
              onClick={() => {
                setStatusFilter('all');
                setAgentFilter('all');
                setQuery('');
              }}
            >
              Clear filters
            </Button>
          }
        />
      ) : (
        <div className="aw-item-list">
          {filtered.map((recording) => {
            const agent = agentById(agents, recording.agentId);
            const tokens = recording.promptTokens + recording.completionTokens;
            return (
              <article className="aw-item-card aw-recording-card" key={recording.id}>
                <button
                  type="button"
                  className="aw-item-main"
                  onClick={() => setSelectedId(recording.id)}
                  aria-label={`Open recording ${recording.id}`}
                >
                  <span className="aw-item-topline">
                    <span className="aw-item-id">{recording.id}</span>
                    <Badge tone={recording.status === 'completed' ? 'success' : 'danger'} dot>
                      {titleCase(recording.status)}
                    </Badge>
                    <Badge tone="outline">{recording.model}</Badge>
                    <span className="aw-agent-inline">
                      <AgentMark agentId={agent.id} agents={agents} size="xs" />
                      {agent.name}
                    </span>
                  </span>
                  <span className="aw-item-title aw-recording-prompt">{truncate(recording.userPrompt, 140)}</span>
                  <span className="aw-item-meta">
                    <span>{formatNumber(tokens)} tokens</span>
                    <span className="aw-meta-dot" aria-hidden="true" />
                    <span>{formatDuration(recording.latencyMs)}</span>
                    <span className="aw-meta-dot" aria-hidden="true" />
                    <span>temp {recording.temperature}</span>
                    <span className="aw-meta-dot" aria-hidden="true" />
                    <span>{formatListTime(recording.startedAt)}</span>
                  </span>
                </button>
                <div className="aw-item-side">
                  <IconButton
                    label={`Copy prompt for ${recording.id}`}
                    icon={Copy}
                    onClick={() => copyRecording(recording, 'Prompt', recording.userPrompt)}
                  />
                  <IconButton
                    label={`Inspect recording ${recording.id}`}
                    icon={Eye}
                    onClick={() => setSelectedId(recording.id)}
                  />
                </div>
              </article>
            );
          })}
        </div>
      )}

      <Drawer
        open={Boolean(selected)}
        onClose={() => setSelectedId(null)}
        eyebrow={selected ? selected.id : 'Recording'}
        title={selected ? selected.model : 'LLM recording'}
        subtitle={selected ? `${formatFullDateTime(selected.startedAt)} · ${selected.agentId} agent` : undefined}
        width="min(680px, 100vw)"
        footer={
          selected ? (
            <>
              <Button variant="danger" icon={Trash2} onClick={() => deleteRecording(selected)}>
                Delete
              </Button>
              <Button
                variant="secondary"
                icon={Download}
                onClick={() => exportRecording(selected)}
              >
                Export JSON
              </Button>
              <Button variant="primary" onClick={() => setSelectedId(null)}>
                Done
              </Button>
            </>
          ) : undefined
        }
      >
        {selected ? (
          <div className="aw-detail-stack">
            <div className="aw-chip-row">
              <Badge tone={selected.status === 'completed' ? 'success' : 'danger'} dot>
                {titleCase(selected.status)}
              </Badge>
              <Badge tone="outline">{selected.model}</Badge>
              <span className="aw-agent-inline">
                <AgentMark agentId={selected.agentId} agents={agents} size="xs" />
                {agentById(agents, selected.agentId).name}
              </span>
            </div>

            <div className="aw-kv aw-kv-grid">
              <div className="aw-kv-row">
                <span className="aw-kv-key">Temperature</span>
                <span className="aw-kv-val">{selected.temperature}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Max tokens</span>
                <span className="aw-kv-val">{formatNumber(selected.maxTokens)}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Finish reason</span>
                <span className="aw-kv-val aw-mono">{selected.finishReason}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Latency</span>
                <span className="aw-kv-val">{formatDuration(selected.latencyMs)}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Prompt tokens</span>
                <span className="aw-kv-val">{formatNumber(selected.promptTokens)}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Completion tokens</span>
                <span className="aw-kv-val">{formatNumber(selected.completionTokens)}</span>
              </div>
            </div>

            <div>
              <div className="aw-section-head">
                <h3 className="aw-section-title">System prompt</h3>
                <button
                  type="button"
                  className="aw-text-btn"
                  onClick={() => copyRecording(selected, 'System prompt', selected.systemPrompt)}
                >
                  <Copy size={12} aria-hidden="true" /> Copy
                </button>
              </div>
              <pre className="aw-code aw-code-wrap">{selected.systemPrompt}</pre>
            </div>

            <div>
              <div className="aw-section-head">
                <h3 className="aw-section-title">User prompt</h3>
                <button
                  type="button"
                  className="aw-text-btn"
                  onClick={() => copyRecording(selected, 'User prompt', selected.userPrompt)}
                >
                  <Copy size={12} aria-hidden="true" /> Copy
                </button>
              </div>
              <pre className="aw-code aw-code-wrap">{selected.userPrompt}</pre>
            </div>

            <div>
              <div className="aw-section-head">
                <h3 className="aw-section-title">Response</h3>
                {selected.response ? (
                  <button
                    type="button"
                    className="aw-text-btn"
                    onClick={() => copyRecording(selected, 'Response', selected.response)}
                  >
                    <Copy size={12} aria-hidden="true" /> Copy
                  </button>
                ) : null}
              </div>
              {selected.response ? (
                <pre className="aw-code aw-code-wrap">{selected.response}</pre>
              ) : (
                <div className="aw-banner is-error">
                  <CircleX size={15} aria-hidden="true" />
                  <div>
                    <strong>No response captured</strong>
                    <span>The request ended with finish reason “{selected.finishReason}”.</span>
                  </div>
                </div>
              )}
            </div>
          </div>
        ) : null}
      </Drawer>
    </div>
  );
};

const TimerIcon = Clock;

/* ═══════════════════════════════════════════════════════════════════════════
   LOGS
   ═══════════════════════════════════════════════════════════════════════════ */

interface LiveTemplate {
  level: LogLevel;
  source: LogSource;
  message: string;
  meta: string;
}

const LIVE_LOG_TEMPLATES: LiveTemplate[] = [
  {
    level: 'info',
    source: 'api',
    message: 'GET /v1/system/health 200 5ms',
    meta: '{"tools_loaded":107,"status":"healthy"}',
  },
  {
    level: 'debug',
    source: 'memory',
    message: 'Recall query finished in 96ms (5 matches)',
    meta: '{"k":5,"scoring_ms":54,"graph_ms":38,"top_score":0.81}',
  },
  {
    level: 'warn',
    source: 'scheduler',
    message: 'Asset sync retrying checksum verification (attempt 2)',
    meta: '{"job":"sync-auto","target":"archive","attempt":2}',
  },
  {
    level: 'info',
    source: 'agent-runtime',
    message: 'Heartbeat acknowledged for ops agent',
    meta: '{"agent":"ops","queue_depth":2,"status":"idle"}',
  },
  {
    level: 'error',
    source: 'tool-executor',
    message: 'Tool execution timed out: web_search after 8000ms',
    meta: '{"tool":"web_search","agent":"research","code":"TIMEOUT"}',
  },
  {
    level: 'info',
    source: 'tool-executor',
    message: 'read_file completed for research agent',
    meta: '{"path":"docs/AGENT_COORDINATION.md","ms":38}',
  },
];

export const LogsView: React.FC = () => {
  const toast = useToast();
  const liveLogs = useWorkspaceLiveValue<LogEntry[]>(LOGS_LIVE_STORAGE_KEY, SEED_LOGS);
  const [logs, setLogs] = useState<LogEntry[]>(liveLogs);
  const [levelFilter, setLevelFilter] = useState<'all' | LogLevel>('all');
  const [sourceFilter, setSourceFilter] = useState<'all' | LogSource>('all');
  const [query, setQuery] = useState('');
  const [expanded, setExpanded] = useState<string[]>([]);
  const [liveTail, setLiveTail] = useState(false);
  const [paused, setPaused] = useState(false);
  const liveIndexRef = useRef(0);

  useEffect(() => {
    setLogs(liveLogs);
  }, [liveLogs]);

  const counts = useMemo(() => {
    const base: Record<string, number> = { all: logs.length };
    for (const level of LOG_LEVEL_ORDER) base[level] = 0;
    for (const entry of logs) base[entry.level] = (base[entry.level] ?? 0) + 1;
    return base;
  }, [logs]);

  const sources = useMemo(() => {
    const unique = new Set(logs.map((entry) => entry.source));
    return Array.from(unique);
  }, [logs]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return logs.filter((entry) => {
      if (levelFilter !== 'all' && entry.level !== levelFilter) return false;
      if (sourceFilter !== 'all' && entry.source !== sourceFilter) return false;
      if (q) {
        const haystack = `${entry.message} ${entry.source} ${entry.meta} ${entry.level}`;
        if (!haystack.toLowerCase().includes(q)) return false;
      }
      return true;
    });
  }, [logs, levelFilter, sourceFilter, query]);

  useEffect(() => {
    if (!liveTail || paused) return undefined;
    const interval = window.setInterval(() => {
      const template = LIVE_LOG_TEMPLATES[liveIndexRef.current % LIVE_LOG_TEMPLATES.length];
      liveIndexRef.current += 1;
      const entry: LogEntry = {
        id: uid('log-live'),
        timestamp: nowIso(),
        level: template.level,
        source: template.source,
        message: template.message,
        meta: template.meta,
      };
      setLogs((prev) => [entry, ...prev].slice(0, 80));
    }, 1800);
    return () => window.clearInterval(interval);
  }, [liveTail, paused]);

  const stats = useMemo(() => {
    const errors = logs.filter((entry) => entry.level === 'error').length;
    const warnings = logs.filter((entry) => entry.level === 'warn').length;
    return { errors, warnings, sources: sources.length };
  }, [logs, sources]);

  const levelChips = [
    { id: 'all', label: 'All', count: counts.all },
    ...LOG_LEVEL_ORDER.map((level) => ({
      id: level,
      label: level === 'warn' ? 'Warn' : titleCase(level),
      count: counts[level] ?? 0,
    })),
  ];

  const toggleExpanded = (id: string) => {
    setExpanded((prev) => (prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]));
  };

  const copyLine = async (entry: LogEntry) => {
    const line = `${entry.timestamp} [${entry.level.toUpperCase()}] [${entry.source}] ${entry.message} ${entry.meta}`;
    const ok = await copyText(line);
    toast(ok ? 'Log line copied' : 'Could not copy log line', ok ? 'success' : 'error');
  };

  const exportLogs = () => {
    const ok = downloadTextFile(
      'nexus-logs.json',
      JSON.stringify(filtered, null, 2),
      'application/json;charset=utf-8',
    );
    toast(
      ok ? `Exported ${filtered.length} log entries` : 'Export is unavailable in this browser',
      ok ? 'success' : 'error',
    );
  };

  const clearFilters = () => {
    setLevelFilter('all');
    setSourceFilter('all');
    setQuery('');
  };

  const filtersActive =
    levelFilter !== 'all' || sourceFilter !== 'all' || query.trim().length > 0;

  return (
    <div className="aw-view">
      <ViewHeader
        eyebrow="System"
        title="Logs"
        description="Structured runtime logs across the API, scheduler, agent runtime, tool executor, memory, and system components."
        actions={
          <>
            <Button
              variant={liveTail ? 'primary' : 'secondary'}
              icon={liveTail && !paused ? Radio : Play}
              onClick={() => {
                if (liveTail) {
                  setLiveTail(false);
                  setPaused(false);
                } else {
                  setLiveTail(true);
                  setPaused(false);
                }
              }}
              aria-pressed={liveTail}
            >
              {liveTail ? 'Stop live tail' : 'Live tail'}
            </Button>
            {liveTail ? (
              <Button
                variant="secondary"
                icon={paused ? Play : Pause}
                onClick={() => setPaused((prev) => !prev)}
              >
                {paused ? 'Resume' : 'Pause'}
              </Button>
            ) : null}
            <Button variant="secondary" icon={Download} onClick={exportLogs}>
              Export JSON
            </Button>
          </>
        }
      />

      <div className="aw-stats-grid">
        <StatCard label="Log entries" value={formatNumber(logs.length)} icon={ScrollText} hint={`${filtered.length} shown after filters`} />
        <StatCard label="Errors" value={formatNumber(stats.errors)} icon={CircleX} hint="Requires attention" deltaTone="down" />
        <StatCard label="Warnings" value={formatNumber(stats.warnings)} icon={AlertTriangle} hint="Rate limits and approvals" />
        <StatCard
          label="Active sources"
          value={formatNumber(stats.sources)}
          icon={Activity}
          hint={liveTail ? (paused ? 'Live tail paused' : 'Live tail streaming') : 'Static sample loaded'}
        />
      </div>

      <div className="aw-card aw-toolbar-card">
        <div className="aw-toolbar">
          <FilterChips
            options={levelChips}
            value={levelFilter}
            onChange={(id) => setLevelFilter(id as 'all' | LogLevel)}
            label="Filter logs by level"
          />
          <div className="aw-toolbar-spacer" />
          <div className="aw-toolbar-group">
            <select
              className="aw-select"
              aria-label="Filter logs by source"
              value={sourceFilter}
              onChange={(event) => setSourceFilter(event.target.value as 'all' | LogSource)}
            >
              <option value="all">All sources</option>
              {sources.map((source) => (
                <option key={source} value={source}>
                  {titleCase(source)}
                </option>
              ))}
            </select>
            <SearchField
              value={query}
              onChange={setQuery}
              placeholder="Search messages or metadata…"
              label="Search logs"
              className="aw-search-compact"
            />
          </div>
        </div>
        {filtersActive || liveTail ? (
          <div className="aw-filter-summary">
            <span>
              Showing <strong>{filtered.length}</strong> of {logs.length} log entries
              {liveTail ? (
                <span className="aw-live-inline">
                  <i aria-hidden="true" />
                  {paused ? 'paused' : 'live'}
                </span>
              ) : null}
            </span>
            {filtersActive ? (
              <button type="button" className="aw-text-btn" onClick={clearFilters}>
                Clear filters
              </button>
            ) : null}
          </div>
        ) : null}
      </div>

      {filtered.length === 0 ? (
        <EmptyBlock
          icon={ScrollText}
          title="No log entries match"
          body="Try another level, source, or search term."
          action={
            <Button variant="secondary" icon={RefreshCw} onClick={clearFilters}>
              Clear filters
            </Button>
          }
        />
      ) : (
        <div className="aw-log-list">
          {filtered.map((entry) => {
            const open = expanded.includes(entry.id);
            return (
              <article
                key={entry.id}
                className={`aw-log-row is-${entry.level}${open ? ' is-open' : ''}`}
              >
                <button
                  type="button"
                  className="aw-log-main"
                  aria-expanded={open}
                  onClick={() => toggleExpanded(entry.id)}
                >
                  <ChevronRight size={14} className="aw-log-chevron" aria-hidden="true" />
                  <Badge tone={LOG_LEVEL_TONE[entry.level]}>{entry.level.toUpperCase()}</Badge>
                  <span className="aw-log-source">{titleCase(entry.source)}</span>
                  <span className="aw-log-message">{entry.message}</span>
                  <time
                    className="aw-log-time"
                    dateTime={entry.timestamp}
                    title={formatFullDateTime(entry.timestamp)}
                  >
                    {formatClock(entry.timestamp)}
                  </time>
                </button>
                {open ? (
                  <div className="aw-log-detail">
                    <div className="aw-log-detail-meta">
                      <span>{formatFullDateTime(entry.timestamp)}</span>
                      <span className="aw-mono">{entry.id}</span>
                      <button
                        type="button"
                        className="aw-text-btn"
                        onClick={() => copyLine(entry)}
                      >
                        <Copy size={12} aria-hidden="true" /> Copy line
                      </button>
                    </div>
                    <pre className="aw-code">{entry.meta}</pre>
                  </div>
                ) : null}
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
};

export default TasksView;
