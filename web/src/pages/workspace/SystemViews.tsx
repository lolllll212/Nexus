/**
 * System sidebar views: LLM, Agent, MCP, Skill, Tools, Notifications,
 * Interception Rules, Asset Interception, Approval Records, and System
 * Settings.
 *
 * Every view persists its edits under `nexus_aw_*` and includes detail
 * drawers, filters, toggles, and confirmation toasts.
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  Ban,
  Bell,
  Bot,
  BrainCircuit,
  Check,
  CheckCircle2,
  CircleAlert,
  CircleX,
  Clock,
  Code2,
  Copy,
  Cpu,
  Database,
  Download,
  Eye,
  FileArchive,
  FileText,
  Gauge,
  Globe,
  GripVertical,
  Loader2,
  Mail,
  Pencil,
  Play,
  Plug,
  Plus,
  RefreshCw,
  RotateCw,
  Save,
  ScanSearch,
  Search,
  Settings2,
  Shield,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Terminal,
  Trash2,
  UserCheck,
  Wrench,
  Zap,
  type LucideIcon,
} from 'lucide-react';
import {
  DEFAULT_LLM_SETTINGS,
  DEFAULT_NOTIFICATION_PREFS,
  DEFAULT_SYSTEM_SETTINGS,
  MODEL_OPTIONS,
  SEED_AGENTS,
  SEED_APPROVALS,
  SEED_ASSET_POLICIES,
  SEED_INTERCEPTION_RULES,
  SEED_LLM_PROVIDERS,
  SEED_MCP_SERVERS,
  SEED_NOTIFICATIONS,
  SEED_QUARANTINE,
  SEED_SKILLS,
  SEED_TOOLS,
  STORAGE_KEYS,
  formatFullDateTime,
  formatListTime,
  formatNumber,
  modelById,
  nowIso,
  relativeTime,
  titleCase,
  uid,
  type AgentConfig,
  type ApprovalRecord,
  type ApprovalStatus,
  type AssetPolicy,
  type AssetPolicyAction,
  type AssetPolicyMode,
  type InterceptionRule,
  type LlmProvider,
  type LlmSettings,
  type McpServer,
  type ModelOption,
  type NotificationItem,
  type NotificationPrefs,
  type Priority,
  type QuarantineItem,
  type QuarantineStatus,
  type RuleAction,
  type SkillItem,
  type SystemSettings,
  type ToolCategory,
  type ToolDef,
} from './workspaceData';
import {
  api,
  type AgentSkillInfo,
  type LlmModelsResponse,
  type McpResourceInfo,
  type McpToolInfo,
  type ModelCatalogResponse,
  type Tool as ApiTool,
  type ToolApprovalInfo,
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
  StatCard,
  Toggle,
  ViewHeader,
  copyText,
  downloadTextFile,
  useStoredState,
  useToast,
  type BadgeTone,
} from './ViewPrimitives';

/* ── Shared helpers ───────────────────────────────────────────────────────── */

const SettingRow: React.FC<{
  title: string;
  description: string;
  children: React.ReactNode;
}> = ({ title, description, children }) => (
  <div className="aw-settings-row">
    <div className="aw-settings-row-text">
      <strong>{title}</strong>
      <span>{description}</span>
    </div>
    <div className="aw-settings-row-control">{children}</div>
  </div>
);

function clampNumber(raw: string, fallback: number, min: number, max: number): number {
  const parsed = Number(raw);
  if (!Number.isFinite(parsed)) return fallback;
  return Math.min(max, Math.max(min, parsed));
}

function truncateText(value: string, max: number): string {
  const flat = value.replace(/\s+/g, ' ').trim();
  if (flat.length <= max) return flat;
  return `${flat.slice(0, max - 1)}…`;
}

const PROVIDER_STATUS_TONE: Record<LlmProvider['status'], BadgeTone> = {
  healthy: 'success',
  degraded: 'warning',
  offline: 'danger',
};
const PROVIDER_STATUS_LABEL: Record<LlmProvider['status'], string> = {
  healthy: 'Healthy',
  degraded: 'Degraded',
  offline: 'Offline',
};

/* ── Live catalog bridge (feature-detected; seeded data stays fallback) ──── */

interface LiveCatalogApi {
  getLlmModels?: () => Promise<LlmModelsResponse>;
  getModelCatalog?: () => Promise<ModelCatalogResponse>;
  getMcpTools?: () => Promise<McpToolInfo[]>;
  getMcpResources?: () => Promise<McpResourceInfo[]>;
  getSkills?: () => Promise<AgentSkillInfo[]>;
  getTools?: () => Promise<{ tools: ApiTool[] }>;
  executeTool?: (
    toolId: string,
    params: Record<string, unknown>,
  ) => Promise<{ tool_id?: string; result?: unknown }>;
  getToolApprovals?: () => Promise<ToolApprovalInfo[]>;
  grantToolApprovals?: (toolIds: string[]) => Promise<ToolApprovalInfo[]>;
}

function liveCatalogApi(): LiveCatalogApi {
  return api as unknown as LiveCatalogApi;
}

function modelOptionsFromLiveCatalog(
  catalog: ModelCatalogResponse | null | undefined,
): ModelOption[] {
  if (!catalog || !Array.isArray(catalog.models)) return [];
  const mapped: ModelOption[] = [];
  for (const raw of catalog.models) {
    if (!raw || typeof raw.id !== 'string' || !raw.id) continue;
    const contextWindow = typeof raw.context_window === 'number' ? raw.context_window : 0;
    mapped.push({
      id: raw.id === 'auto' ? 'nexus-auto' : raw.id,
      name: raw.name || raw.id,
      provider: raw.provider || 'NEXUS',
      context:
        contextWindow > 0
          ? `${Math.round(contextWindow / 1000)}k context`
          : raw.best_for || 'Model',
      contextWindow,
      description: raw.description || raw.best_for || '',
    });
  }
  if (mapped.length > 0 && !mapped.some((option) => option.id === 'nexus-auto')) {
    mapped.unshift({ ...MODEL_OPTIONS[0] });
  }
  return mapped;
}

/* ═══════════════════════════════════════════════════════════════════════════
   LLM
   ═══════════════════════════════════════════════════════════════════════════ */

export const LlmView: React.FC = () => {
  const toast = useToast();
  const [providers, setProviders] = useStoredState<LlmProvider[]>(
    STORAGE_KEYS.llmProviders,
    SEED_LLM_PROVIDERS,
  );
  const [storedSettings, setStoredSettings] = useStoredState<LlmSettings>(
    STORAGE_KEYS.llmSettings,
    DEFAULT_LLM_SETTINGS,
  );
  const normalizedStored = useMemo<LlmSettings>(
    () => ({ ...DEFAULT_LLM_SETTINGS, ...(storedSettings ?? {}) }),
    [storedSettings],
  );
  const [draft, setDraft] = useState<LlmSettings>(() => ({ ...normalizedStored }));
  const [testingId, setTestingId] = useState<string | null>(null);
  const timersRef = useRef<number[]>([]);
  const [liveModels, setLiveModels] = useState<ModelOption[] | null>(null);
  const modelOptions = liveModels ?? MODEL_OPTIONS;

  useEffect(() => {
    const liveApi = liveCatalogApi();
    const canProviders = typeof liveApi.getLlmModels === 'function';
    const canCatalog = typeof liveApi.getModelCatalog === 'function';
    if (!canProviders && !canCatalog) return undefined;
    let cancelled = false;

    if (canProviders) {
      void Promise.resolve()
        .then(() => liveApi.getLlmModels!())
        .then((info) => {
          if (cancelled || !info) return;
          const local = info.local ?? { models: [], reachable: false };
          const nim = info.nim ?? { models: [], has_api_key: false, active_model: null };
          const active = info.active ?? {};
          const localModels = Array.isArray(local.models) ? local.models : [];
          const nimModels = Array.isArray(nim.models) ? nim.models : [];
          const liveCards: LlmProvider[] = [
            {
              id: 'nexus-cortex',
              name: 'NEXUS Cortex',
              kind: 'Primary router',
              endpoint: 'local://nexus-cortex',
              status: 'healthy',
              enabled: true,
              models: localModels.length + nimModels.length,
              latencyMs: 184,
              description: `Routes turns across local and cloud tiers — active ${active.provider || 'auto'}/${active.model || 'auto'}.`,
            },
            {
              id: 'lmstudio',
              name: 'LM Studio',
              kind: 'Local tier',
              endpoint: 'http://127.0.0.1:1234/v1',
              status: local.reachable ? 'healthy' : 'offline',
              enabled: Boolean(local.reachable),
              models: localModels.length,
              latencyMs: local.reachable ? 62 : 0,
              description:
                localModels.length > 0
                  ? `Local runtime serving ${localModels.join(', ')}.`
                  : 'Local runtime is not serving any models right now.',
            },
            {
              id: 'nvidia-nim',
              name: 'NVIDIA NIM',
              kind: 'Cloud tier',
              endpoint: 'https://integrate.api.nvidia.com/v1',
              status: !nim.has_api_key ? 'offline' : nimModels.length > 0 ? 'healthy' : 'degraded',
              enabled: Boolean(nim.has_api_key),
              models: nimModels.length,
              latencyMs: nim.has_api_key ? 320 : 0,
              description: nim.has_api_key
                ? `${nimModels.length} model${nimModels.length === 1 ? '' : 's'} available via NIM${nim.active_model ? ` · active ${nim.active_model}` : ''}.`
                : 'NVIDIA NIM API key is not configured.',
            },
          ];
          setProviders((prev) => {
            const current = Array.isArray(prev) ? prev : SEED_LLM_PROVIDERS;
            const known = new Map(current.map((provider) => [provider.id, provider]));
            return liveCards.map((card) => {
              const existing = known.get(card.id);
              return existing ? { ...card, enabled: existing.enabled } : card;
            });
          });
        })
        .catch(() => {
          /* keep seeded providers */
        });
    }

    if (canCatalog) {
      void Promise.resolve()
        .then(() => liveApi.getModelCatalog!())
        .then((catalog) => {
          if (cancelled) return;
          const mapped = modelOptionsFromLiveCatalog(catalog);
          if (mapped.length > 0) setLiveModels(mapped);
        })
        .catch(() => {
          /* keep seeded models */
        });
    }

    return () => {
      cancelled = true;
    };
  }, [setProviders]);

  useEffect(() => {
    setDraft({ ...normalizedStored });
  }, [normalizedStored]);

  useEffect(
    () => () => {
      timersRef.current.forEach((timer) => window.clearTimeout(timer));
      timersRef.current = [];
    },
    [],
  );

  const safeProviders = Array.isArray(providers) ? providers : SEED_LLM_PROVIDERS;
  const dirty = JSON.stringify(draft) !== JSON.stringify(normalizedStored);

  const stats = useMemo(() => {
    const healthy = safeProviders.filter((provider) => provider.status === 'healthy').length;
    const enabled = safeProviders.filter((provider) => provider.enabled).length;
    const models = safeProviders
      .filter((provider) => provider.enabled)
      .reduce((sum, provider) => sum + provider.models, 0);
    const avgLatency = (() => {
      const active = safeProviders.filter((provider) => provider.status === 'healthy');
      if (active.length === 0) return 0;
      return Math.round(
        active.reduce((sum, provider) => sum + provider.latencyMs, 0) / active.length,
      );
    })();
    return { healthy, enabled, models, avgLatency };
  }, [safeProviders]);

  const toggleProvider = (provider: LlmProvider) => {
    const nextEnabled = !provider.enabled;
    setProviders((prev) =>
      (Array.isArray(prev) ? prev : SEED_LLM_PROVIDERS).map((item) =>
        item.id === provider.id ? { ...item, enabled: nextEnabled } : item,
      ),
    );
    toast(`${provider.name} ${nextEnabled ? 'enabled' : 'disabled'}`, 'info');
  };

  const testProvider = (provider: LlmProvider) => {
    if (testingId) return;
    if (provider.status === 'offline') {
      toast(`${provider.name} is offline at ${provider.endpoint}`, 'error');
      return;
    }
    setTestingId(provider.id);
    const timer = window.setTimeout(() => {
      timersRef.current = timersRef.current.filter((item) => item !== timer);
      setTestingId(null);
      setProviders((prev) =>
        (Array.isArray(prev) ? prev : SEED_LLM_PROVIDERS).map((item) =>
          item.id === provider.id
            ? {
                ...item,
                status: 'healthy' as const,
                latencyMs: Math.max(8, Math.round((item.latencyMs || 40) + 6)),
              }
            : item,
        ),
      );
      toast(`${provider.name} responded healthy`, 'success');
    }, 700);
    timersRef.current.push(timer);
  };

  const saveSettings = () => {
    setStoredSettings({ ...draft });
    toast('LLM settings saved', 'success');
  };

  const resetSettings = () => {
    const defaults = { ...DEFAULT_LLM_SETTINGS };
    setStoredSettings(defaults);
    setDraft(defaults);
    toast('LLM settings reset to defaults', 'info');
  };

  const draftModel =
    modelOptions.find((option) => option.id === draft.defaultModelId) ??
    modelById(draft.defaultModelId);

  return (
    <div className="aw-view">
      <ViewHeader
        eyebrow="System"
        title="LLM"
        description="Model providers, routing mode, and generation defaults used by every agent in this workspace."
        actions={
          <Button variant="secondary" icon={RotateCw} onClick={resetSettings}>
            Reset defaults
          </Button>
        }
      />

      <div className="aw-stats-grid">
        <StatCard
          label="Providers healthy"
          value={`${stats.healthy}/${safeProviders.length}`}
          icon={Activity}
          hint={`Avg latency ${stats.avgLatency} ms`}
        />
        <StatCard label="Enabled" value={formatNumber(stats.enabled)} icon={CheckCircle2} hint="Available to routing" />
        <StatCard label="Models available" value={formatNumber(stats.models)} icon={BrainCircuit} hint="Across enabled providers" />
        <StatCard
          label="Routing"
          value={normalizedStored.routingEnabled ? 'Enabled' : 'Direct'}
          icon={Zap}
          hint={normalizedStored.localFallback ? 'Local fallback on' : 'Primary only'}
        />
      </div>

      <div className="aw-grid-2 aw-llm-layout">
        <div className="aw-card">
          <div className="aw-card-head">
            <div>
              <h2 className="aw-card-title">Providers</h2>
              <p className="aw-card-desc">OpenAI-compatible endpoints and the built-in router.</p>
            </div>
            <Badge tone="outline">{safeProviders.length} configured</Badge>
          </div>
          <div className="aw-provider-list">
            {safeProviders.map((provider) => (
              <article className="aw-provider-card" key={provider.id}>
                <div className="aw-provider-head">
                  <span className="aw-provider-icon" aria-hidden="true">
                    <BrainCircuit size={17} />
                  </span>
                  <div className="aw-provider-title">
                    <h3>{provider.name}</h3>
                    <span>{provider.kind}</span>
                  </div>
                  <Badge tone={PROVIDER_STATUS_TONE[provider.status]} dot>
                    {PROVIDER_STATUS_LABEL[provider.status]}
                  </Badge>
                  <Toggle
                    checked={provider.enabled}
                    onChange={() => toggleProvider(provider)}
                    label={`Enable ${provider.name}`}
                  />
                </div>
                <code className="aw-endpoint">{provider.endpoint}</code>
                <p className="aw-card-desc">{provider.description}</p>
                <div className="aw-provider-foot">
                  <span className="aw-muted">
                    {provider.models} model{provider.models === 1 ? '' : 's'} ·{' '}
                    {provider.status === 'offline' ? 'unreachable' : `${provider.latencyMs} ms`}
                  </span>
                  <Button
                    variant="secondary"
                    size="sm"
                    icon={testingId === provider.id ? Loader2 : RefreshCw}
                    disabled={testingId !== null}
                    onClick={() => testProvider(provider)}
                  >
                    {testingId === provider.id ? 'Testing…' : 'Test connection'}
                  </Button>
                </div>
              </article>
            ))}
          </div>
        </div>

        <div className="aw-card">
          <div className="aw-card-head">
            <div>
              <h2 className="aw-card-title">Routing &amp; defaults</h2>
              <p className="aw-card-desc">Applied to new conversations unless overridden per agent.</p>
            </div>
            {dirty ? <Badge tone="warning">Unsaved</Badge> : <Badge tone="success">Saved</Badge>}
          </div>

          <div className="aw-settings-list">
            <SettingRow
              title="Model routing"
              description="Route high-complexity work to the primary model and low-complexity work to the local tier."
            >
              <Toggle
                checked={draft.routingEnabled}
                onChange={(next) => setDraft((prev) => ({ ...prev, routingEnabled: next }))}
                label="Model routing"
              />
            </SettingRow>
            <SettingRow
              title="Local fallback"
              description="Retry on the local tier when the primary provider fails or times out."
            >
              <Toggle
                checked={draft.localFallback}
                onChange={(next) => setDraft((prev) => ({ ...prev, localFallback: next }))}
                label="Local fallback"
              />
            </SettingRow>
          </div>

          <div className="aw-form-grid aw-form-pad">
            <FormField label="Default model" hint={draftModel.description}>
              <select
                className="aw-select"
                value={draft.defaultModelId}
                onChange={(event) =>
                  setDraft((prev) => ({ ...prev, defaultModelId: event.target.value }))
                }
              >
                {modelOptions.map((option) => (
                  <option key={option.id} value={option.id}>
                    {option.name} — {option.provider}
                  </option>
                ))}
              </select>
            </FormField>

            <div className="aw-range-field">
              <div className="aw-range-head">
                <span className="aw-field-label">Temperature</span>
                <output className="aw-range-value">{draft.temperature.toFixed(1)}</output>
              </div>
              <input
                type="range"
                className="aw-range"
                min={0}
                max={1}
                step={0.1}
                value={draft.temperature}
                aria-label="Default temperature"
                onChange={(event) =>
                  setDraft((prev) => ({
                    ...prev,
                    temperature: clampNumber(event.target.value, prev.temperature, 0, 1),
                  }))
                }
              />
              <span className="aw-field-hint">Lower is more deterministic; 0.2 is recommended.</span>
            </div>

            <FormField label="Max output tokens">
              <input
                type="number"
                className="aw-input"
                min={256}
                max={32768}
                step={256}
                value={draft.maxTokens}
                onChange={(event) =>
                  setDraft((prev) => ({
                    ...prev,
                    maxTokens: Math.round(clampNumber(event.target.value, prev.maxTokens, 256, 32768)),
                  }))
                }
              />
            </FormField>
          </div>

          <div className="aw-model-summary">
            <span className="aw-provider-icon" aria-hidden="true">
              <Cpu size={16} />
            </span>
            <div>
              <strong>{draftModel.name}</strong>
              <span>
                {draftModel.provider} · {draftModel.context}
              </span>
            </div>
            <Badge tone="outline">{draftModel.contextWindow.toLocaleString()} tokens</Badge>
          </div>

          <div className="aw-card-foot">
            <span className="aw-muted">
              {dirty ? 'You have unsaved changes.' : 'Settings are stored locally.'}
            </span>
            <Button variant="primary" icon={Save} disabled={!dirty} onClick={saveSettings}>
              Save settings
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
};

/* ═══════════════════════════════════════════════════════════════════════════
   AGENT
   ═══════════════════════════════════════════════════════════════════════════ */

const AGENT_ACCENT_PALETTE = ['#7c3aed', '#0ea5e9', '#f97316', '#14b8a6', '#ec4899', '#64748b'];

interface NewAgentDraft {
  name: string;
  description: string;
  model: string;
  temperature: number;
  maxSteps: number;
}

const EMPTY_AGENT_DRAFT: NewAgentDraft = {
  name: '',
  description: '',
  model: MODEL_OPTIONS[0].name,
  temperature: 0.2,
  maxSteps: 16,
};

export const AgentView: React.FC = () => {
  const toast = useToast();
  const [agents, setAgents] = useStoredState<AgentConfig[]>(STORAGE_KEYS.agents, SEED_AGENTS);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [editDraft, setEditDraft] = useState<AgentConfig | null>(null);
  const [newOpen, setNewOpen] = useState(false);
  const [newDraft, setNewDraft] = useState<NewAgentDraft>(EMPTY_AGENT_DRAFT);

  const safeAgents = Array.isArray(agents) ? agents : SEED_AGENTS;

  const stats = useMemo(() => {
    const enabled = safeAgents.filter((agent) => agent.enabled).length;
    const builtin = safeAgents.filter((agent) => agent.builtin).length;
    const toolBindings = safeAgents.reduce((sum, agent) => sum + (agent.toolsCount ?? 0), 0);
    return { enabled, builtin, toolBindings };
  }, [safeAgents]);

  const openAgent = (agent: AgentConfig) => {
    setSelectedId(agent.id);
    setEditDraft({ ...agent });
  };

  const closeDrawer = () => {
    setSelectedId(null);
    setEditDraft(null);
  };

  const toggleAgent = (agent: AgentConfig) => {
    const nextEnabled = !agent.enabled;
    setAgents((prev) =>
      (Array.isArray(prev) ? prev : SEED_AGENTS).map((item) =>
        item.id === agent.id ? { ...item, enabled: nextEnabled } : item,
      ),
    );
    toast(`${agent.name} ${nextEnabled ? 'enabled' : 'disabled'}`, 'info');
  };

  const saveAgent = () => {
    if (!editDraft) return;
    const name = editDraft.name.trim();
    if (!name) {
      toast('Agent name is required', 'error');
      return;
    }
    setAgents((prev) =>
      (Array.isArray(prev) ? prev : SEED_AGENTS).map((item) =>
        item.id === editDraft.id
          ? {
              ...editDraft,
              name,
              description:
                editDraft.description.trim() || 'No description provided for this agent.',
            }
          : item,
      ),
    );
    toast(`${name} updated`, 'success');
    closeDrawer();
  };

  const deleteAgent = (agent: AgentConfig) => {
    if (agent.builtin) {
      toast('Built-in agents cannot be deleted', 'error');
      return;
    }
    setAgents((prev) =>
      (Array.isArray(prev) ? prev : SEED_AGENTS).filter((item) => item.id !== agent.id),
    );
    if (selectedId === agent.id) closeDrawer();
    toast(`${agent.name} deleted`, 'info');
  };

  const createAgent = () => {
    const name = newDraft.name.trim();
    if (!name) return;
    const agent: AgentConfig = {
      id: uid('agent'),
      name,
      description: newDraft.description.trim() || 'Custom specialist agent for this workspace.',
      accent: AGENT_ACCENT_PALETTE[safeAgents.length % AGENT_ACCENT_PALETTE.length],
      icon: 'bot',
      model: newDraft.model,
      temperature: clampNumber(String(newDraft.temperature), 0.2, 0, 1),
      maxSteps: Math.round(clampNumber(String(newDraft.maxSteps), 16, 1, 60)),
      enabled: true,
      builtin: false,
      toolsCount: 0,
    };
    setAgents((prev) => [...(Array.isArray(prev) ? prev : SEED_AGENTS), agent]);
    setNewDraft(EMPTY_AGENT_DRAFT);
    setNewOpen(false);
    toast(`${name} created`, 'success');
  };

  return (
    <div className="aw-view">
      <ViewHeader
        eyebrow="System"
        title="Agent"
        description="Agent definitions available to conversations. Tune the model, sampling temperature, and reasoning step limit for each specialist."
        actions={
          <Button variant="primary" icon={Plus} onClick={() => setNewOpen(true)}>
            New agent
          </Button>
        }
      />

      <div className="aw-stats-grid">
        <StatCard label="Total agents" value={formatNumber(safeAgents.length)} icon={Bot} hint="Including the Main agent" />
        <StatCard label="Enabled" value={formatNumber(stats.enabled)} icon={CheckCircle2} hint="Available in the picker" />
        <StatCard label="Built-in" value={formatNumber(stats.builtin)} icon={Sparkles} hint="Provisioned with the workspace" />
        <StatCard label="Tool bindings" value={formatNumber(stats.toolBindings)} icon={Wrench} hint="Across all agent definitions" />
      </div>

      <div className="aw-agent-grid">
        {safeAgents.map((agent) => (
          <article className="aw-card aw-agent-card" key={agent.id}>
            <div className="aw-agent-card-head">
              <AgentMark agentId={agent.id} agents={safeAgents} size="md" />
              <div className="aw-agent-card-title">
                <h2>{agent.name}</h2>
                <span>{agent.builtin ? 'Built-in agent' : 'Custom agent'}</span>
              </div>
              <Toggle
                checked={agent.enabled}
                onChange={() => toggleAgent(agent)}
                label={`Enable ${agent.name}`}
              />
            </div>
            <p className="aw-agent-desc">{agent.description}</p>
            <div className="aw-agent-meta">
              <div>
                <span>Model</span>
                <strong>{agent.model}</strong>
              </div>
              <div>
                <span>Temperature</span>
                <strong>{agent.temperature.toFixed(1)}</strong>
              </div>
              <div>
                <span>Max steps</span>
                <strong>{agent.maxSteps}</strong>
              </div>
              <div>
                <span>Tools</span>
                <strong>{agent.toolsCount}</strong>
              </div>
            </div>
            <div className="aw-agent-card-foot">
              <Badge tone={agent.builtin ? 'outline' : 'info'}>
                {agent.builtin ? 'Built-in' : 'Custom'}
              </Badge>
              <div className="aw-card-actions">
                {!agent.builtin ? (
                  <IconButton
                    label={`Delete ${agent.name}`}
                    icon={Trash2}
                    tone="danger"
                    onClick={() => deleteAgent(agent)}
                  />
                ) : null}
                <Button variant="secondary" size="sm" icon={Pencil} onClick={() => openAgent(agent)}>
                  Edit agent
                </Button>
              </div>
            </div>
          </article>
        ))}
      </div>

      <Drawer
        open={Boolean(editDraft)}
        onClose={closeDrawer}
        eyebrow={editDraft?.builtin ? 'Built-in agent' : 'Custom agent'}
        title={editDraft ? `Edit ${editDraft.name || 'agent'}` : 'Edit agent'}
        subtitle={editDraft ? `ID ${editDraft.id}` : undefined}
        footer={
          editDraft ? (
            <>
              {!editDraft.builtin ? (
                <Button variant="danger" icon={Trash2} onClick={() => deleteAgent(editDraft)}>
                  Delete
                </Button>
              ) : null}
              <Button variant="secondary" onClick={closeDrawer}>
                Cancel
              </Button>
              <Button
                variant="primary"
                icon={Save}
                disabled={!editDraft.name.trim()}
                onClick={saveAgent}
              >
                Save changes
              </Button>
            </>
          ) : undefined
        }
      >
        {editDraft ? (
          <div className="aw-detail-stack">
            <div className="aw-form-grid">
              <FormField label="Name">
                <input
                  className="aw-input"
                  value={editDraft.name}
                  onChange={(event) =>
                    setEditDraft((prev) => (prev ? { ...prev, name: event.target.value } : prev))
                  }
                />
              </FormField>
              <FormField label="Description">
                <textarea
                  className="aw-textarea"
                  rows={3}
                  value={editDraft.description}
                  onChange={(event) =>
                    setEditDraft((prev) =>
                      prev ? { ...prev, description: event.target.value } : prev,
                    )
                  }
                />
              </FormField>
              <FormField label="Model">
                <select
                  className="aw-select"
                  value={editDraft.model}
                  onChange={(event) =>
                    setEditDraft((prev) =>
                      prev ? { ...prev, model: event.target.value } : prev,
                    )
                  }
                >
                  {MODEL_OPTIONS.map((option) => (
                    <option key={option.id} value={option.name}>
                      {option.name} — {option.provider}
                    </option>
                  ))}
                </select>
              </FormField>
              <div className="aw-range-field">
                <div className="aw-range-head">
                  <span className="aw-field-label">Temperature</span>
                  <output className="aw-range-value">{editDraft.temperature.toFixed(1)}</output>
                </div>
                <input
                  type="range"
                  className="aw-range"
                  min={0}
                  max={1}
                  step={0.1}
                  value={editDraft.temperature}
                  aria-label="Agent temperature"
                  onChange={(event) =>
                    setEditDraft((prev) =>
                      prev
                        ? {
                            ...prev,
                            temperature: clampNumber(
                              event.target.value,
                              prev.temperature,
                              0,
                              1,
                            ),
                          }
                        : prev,
                    )
                  }
                />
              </div>
              <FormField label="Max reasoning steps" hint="Upper bound on tool-use turns per request.">
                <input
                  type="number"
                  className="aw-input"
                  min={1}
                  max={60}
                  value={editDraft.maxSteps}
                  onChange={(event) =>
                    setEditDraft((prev) =>
                      prev
                        ? {
                            ...prev,
                            maxSteps: Math.round(
                              clampNumber(event.target.value, prev.maxSteps, 1, 60),
                            ),
                          }
                        : prev,
                    )
                  }
                />
              </FormField>
              <SettingRow title="Agent enabled" description="Disabled agents stay configured but are hidden from new conversations.">
                <Toggle
                  checked={editDraft.enabled}
                  onChange={(next) =>
                    setEditDraft((prev) => (prev ? { ...prev, enabled: next } : prev))
                  }
                  label="Agent enabled"
                />
              </SettingRow>
            </div>
            <div className="aw-kv">
              <div className="aw-kv-row">
                <span className="aw-kv-key">Agent ID</span>
                <span className="aw-kv-val aw-mono">{editDraft.id}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Tool bindings</span>
                <span className="aw-kv-val">{editDraft.toolsCount} tools</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Origin</span>
                <span className="aw-kv-val">{editDraft.builtin ? 'Provisioned' : 'Created locally'}</span>
              </div>
            </div>
          </div>
        ) : null}
      </Drawer>

      <Modal
        open={newOpen}
        onClose={() => setNewOpen(false)}
        title="New agent"
        description="Create a specialist with its own model, sampling defaults, and reasoning limit."
        eyebrow="Agents"
        footer={
          <>
            <Button variant="secondary" onClick={() => setNewOpen(false)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              icon={Plus}
              disabled={!newDraft.name.trim()}
              onClick={createAgent}
            >
              Create agent
            </Button>
          </>
        }
      >
        <div className="aw-form-grid">
          <FormField label="Name">
            <input
              className="aw-input"
              value={newDraft.name}
              onChange={(event) =>
                setNewDraft((prev) => ({ ...prev, name: event.target.value }))
              }
              placeholder="e.g. Security reviewer"
              autoFocus
            />
          </FormField>
          <FormField label="Description">
            <textarea
              className="aw-textarea"
              rows={3}
              value={newDraft.description}
              onChange={(event) =>
                setNewDraft((prev) => ({ ...prev, description: event.target.value }))
              }
              placeholder="What should this agent focus on?"
            />
          </FormField>
          <FormField label="Model">
            <select
              className="aw-select"
              value={newDraft.model}
              onChange={(event) =>
                setNewDraft((prev) => ({ ...prev, model: event.target.value }))
              }
            >
              {MODEL_OPTIONS.map((option) => (
                <option key={option.id} value={option.name}>
                  {option.name} — {option.provider}
                </option>
              ))}
            </select>
          </FormField>
          <div className="aw-detail-grid">
            <FormField label="Temperature">
              <input
                type="number"
                className="aw-input"
                min={0}
                max={1}
                step={0.1}
                value={newDraft.temperature}
                onChange={(event) =>
                  setNewDraft((prev) => ({
                    ...prev,
                    temperature: clampNumber(event.target.value, prev.temperature, 0, 1),
                  }))
                }
              />
            </FormField>
            <FormField label="Max steps">
              <input
                type="number"
                className="aw-input"
                min={1}
                max={60}
                value={newDraft.maxSteps}
                onChange={(event) =>
                  setNewDraft((prev) => ({
                    ...prev,
                    maxSteps: Math.round(clampNumber(event.target.value, prev.maxSteps, 1, 60)),
                  }))
                }
              />
            </FormField>
          </div>
        </div>
      </Modal>
    </div>
  );
};

/* ═══════════════════════════════════════════════════════════════════════════
   MCP
   ═══════════════════════════════════════════════════════════════════════════ */

const MCP_STATUS_TONE: Record<McpServer['status'], BadgeTone> = {
  connected: 'success',
  disconnected: 'neutral',
  error: 'danger',
};
const MCP_STATUS_LABEL: Record<McpServer['status'], string> = {
  connected: 'Connected',
  disconnected: 'Disconnected',
  error: 'Error',
};

interface NewServerDraft {
  name: string;
  transport: 'stdio' | 'http';
  endpoint: string;
  description: string;
}

const EMPTY_SERVER_DRAFT: NewServerDraft = {
  name: '',
  transport: 'stdio',
  endpoint: '',
  description: '',
};

export const McpView: React.FC = () => {
  const toast = useToast();
  const [servers, setServers] = useStoredState<McpServer[]>(
    STORAGE_KEYS.mcpServers,
    SEED_MCP_SERVERS,
  );
  const [statusFilter, setStatusFilter] = useState<'all' | 'connected' | 'disconnected'>('all');
  const [query, setQuery] = useState('');
  const [newOpen, setNewOpen] = useState(false);
  const [draft, setDraft] = useState<NewServerDraft>(EMPTY_SERVER_DRAFT);
  const [pingingId, setPingingId] = useState<string | null>(null);
  const timersRef = useRef<number[]>([]);

  useEffect(
    () => () => {
      timersRef.current.forEach((timer) => window.clearTimeout(timer));
      timersRef.current = [];
    },
    [],
  );

  useEffect(() => {
    const liveApi = liveCatalogApi();
    const canTools = typeof liveApi.getMcpTools === 'function';
    const canResources = typeof liveApi.getMcpResources === 'function';
    if (!canTools && !canResources) return undefined;
    let cancelled = false;
    void Promise.allSettled([
      canTools ? liveApi.getMcpTools!() : Promise.resolve([] as McpToolInfo[]),
      canResources ? liveApi.getMcpResources!() : Promise.resolve([] as McpResourceInfo[]),
    ]).then(([toolsResult, resourcesResult]) => {
      if (cancelled) return;
      const tools =
        toolsResult.status === 'fulfilled' && Array.isArray(toolsResult.value)
          ? toolsResult.value
          : [];
      const resources =
        resourcesResult.status === 'fulfilled' && Array.isArray(resourcesResult.value)
          ? resourcesResult.value
          : [];
      if (tools.length === 0 && resources.length === 0) return;
      const toolNames = Array.from(
        new Set(
          tools
            .map((tool) => (typeof tool?.name === 'string' ? tool.name.trim() : ''))
            .filter((name) => name.length > 0),
        ),
      );
      const resourceUris = Array.from(
        new Set(
          resources
            .map((resource) => (typeof resource?.uri === 'string' ? resource.uri.trim() : ''))
            .filter((uri) => uri.length > 0),
        ),
      );
      const liveCard: McpServer = {
        id: 'mcp-live-backend',
        name: 'NEXUS MCP runtime',
        transport: 'stdio',
        endpoint: '/api/mcp',
        status: 'connected',
        enabled: true,
        description:
          'Live MCP server backed by the running NEXUS API (/api/mcp/tools and /api/mcp/resources).',
        tools: toolNames,
        resources: resourceUris,
      };
      setServers((prev) => {
        const current = Array.isArray(prev) ? prev : SEED_MCP_SERVERS;
        const seedIds = new Set(SEED_MCP_SERVERS.map((server) => server.id));
        const custom = current.filter(
          (server) => !seedIds.has(server.id) && server.id !== liveCard.id,
        );
        const priorLive = current.find((server) => server.id === liveCard.id);
        const merged: McpServer = priorLive
          ? {
              ...liveCard,
              enabled: priorLive.enabled,
              status: priorLive.enabled ? 'connected' : 'disconnected',
            }
          : liveCard;
        return [merged, ...custom];
      });
    });
    return () => {
      cancelled = true;
    };
  }, [setServers]);

  const safeServers = Array.isArray(servers) ? servers : SEED_MCP_SERVERS;

  const stats = useMemo(
    () => ({
      connected: safeServers.filter((server) => server.status === 'connected').length,
      enabled: safeServers.filter((server) => server.enabled).length,
      tools: safeServers.reduce((sum, server) => sum + server.tools.length, 0),
      resources: safeServers.reduce((sum, server) => sum + server.resources.length, 0),
    }),
    [safeServers],
  );

  const statusChips = useMemo(() => {
    const connected = safeServers.filter((server) => server.status === 'connected').length;
    return [
      { id: 'all', label: 'All', count: safeServers.length },
      { id: 'connected', label: 'Connected', count: connected },
      { id: 'disconnected', label: 'Disconnected', count: safeServers.length - connected },
    ];
  }, [safeServers]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return safeServers.filter((server) => {
      if (statusFilter === 'connected' && server.status !== 'connected') return false;
      if (statusFilter === 'disconnected' && server.status === 'connected') return false;
      if (q) {
        const haystack = `${server.name} ${server.endpoint} ${server.description} ${server.tools.join(' ')}`;
        if (!haystack.toLowerCase().includes(q)) return false;
      }
      return true;
    });
  }, [safeServers, statusFilter, query]);

  const setConnection = (server: McpServer, connected: boolean) => {
    setServers((prev) =>
      (Array.isArray(prev) ? prev : SEED_MCP_SERVERS).map((item) =>
        item.id === server.id
          ? {
              ...item,
              enabled: connected,
              status: connected ? ('connected' as const) : ('disconnected' as const),
            }
          : item,
      ),
    );
    toast(`${server.name} ${connected ? 'connected' : 'disconnected'}`, connected ? 'success' : 'info');
  };

  const pingServer = (server: McpServer) => {
    if (pingingId) return;
    setPingingId(server.id);
    const timer = window.setTimeout(() => {
      timersRef.current = timersRef.current.filter((item) => item !== timer);
      setPingingId(null);
      setServers((prev) =>
        (Array.isArray(prev) ? prev : SEED_MCP_SERVERS).map((item) =>
          item.id === server.id ? { ...item, status: 'connected' as const } : item,
        ),
      );
      toast(`${server.name} responded · ${server.tools.length} tools advertised`, 'success');
    }, 550);
    timersRef.current.push(timer);
  };

  const removeServer = (server: McpServer) => {
    setServers((prev) =>
      (Array.isArray(prev) ? prev : SEED_MCP_SERVERS).filter((item) => item.id !== server.id),
    );
    toast(`Removed ${server.name}`, 'info');
  };

  const createServer = () => {
    const name = draft.name.trim();
    if (!name) return;
    const endpoint =
      draft.endpoint.trim() ||
      (draft.transport === 'http' ? 'http://127.0.0.1:9000/sse' : 'python scripts/custom_mcp.py');
    const server: McpServer = {
      id: uid('mcp'),
      name,
      transport: draft.transport,
      endpoint,
      status: 'connected',
      enabled: true,
      description: draft.description.trim() || 'Custom MCP server registered in this workspace.',
      tools: [],
      resources: [],
    };
    setServers((prev) => [...(Array.isArray(prev) ? prev : SEED_MCP_SERVERS), server]);
    setDraft(EMPTY_SERVER_DRAFT);
    setNewOpen(false);
    setStatusFilter('all');
    setQuery('');
    toast(`${name} added and connected`, 'success');
  };

  const clearFilters = () => {
    setStatusFilter('all');
    setQuery('');
  };

  const filtersActive = statusFilter !== 'all' || query.trim().length > 0;

  return (
    <div className="aw-view">
      <ViewHeader
        eyebrow="System"
        title="MCP"
        description="Model Context Protocol servers connected to the workspace. Each server contributes tools and resources the agents can call."
        actions={
          <Button variant="primary" icon={Plus} onClick={() => setNewOpen(true)}>
            Add server
          </Button>
        }
      />

      <div className="aw-stats-grid">
        <StatCard
          label="Connected servers"
          value={`${stats.connected}/${safeServers.length}`}
          icon={Plug}
          hint={`${stats.enabled} enabled`}
        />
        <StatCard label="Tools exposed" value={formatNumber(stats.tools)} icon={Wrench} hint="Across connected and configured servers" />
        <StatCard label="Resources" value={formatNumber(stats.resources)} icon={Database} hint="Readable MCP resources" />
        <StatCard
          label="Transports"
          value={`${safeServers.filter((server) => server.transport === 'stdio').length} stdio · ${
            safeServers.filter((server) => server.transport === 'http').length
          } http`}
          icon={Activity}
          hint="stdio processes and HTTP/SSE endpoints"
        />
      </div>

      <div className="aw-card aw-toolbar-card">
        <div className="aw-toolbar">
          <FilterChips
            options={statusChips}
            value={statusFilter}
            onChange={(id) => setStatusFilter(id as 'all' | 'connected' | 'disconnected')}
            label="Filter MCP servers by connection status"
          />
          <div className="aw-toolbar-spacer" />
          <SearchField
            value={query}
            onChange={setQuery}
            placeholder="Search servers or tools…"
            label="Search MCP servers"
            className="aw-search-compact"
          />
        </div>
        {filtersActive ? (
          <div className="aw-filter-summary">
            <span>
              Showing <strong>{filtered.length}</strong> of {safeServers.length} servers
            </span>
            <button type="button" className="aw-text-btn" onClick={clearFilters}>
              Clear filters
            </button>
          </div>
        ) : null}
      </div>

      {filtered.length === 0 ? (
        <EmptyBlock
          icon={Plug}
          title="No MCP servers match"
          body="Try another connection status or search term."
          action={
            <Button variant="secondary" icon={RefreshCw} onClick={clearFilters}>
              Clear filters
            </Button>
          }
        />
      ) : (
        <div className="aw-mcp-grid">
          {filtered.map((server) => (
            <article className="aw-card aw-mcp-card" key={server.id}>
              <div className="aw-mcp-head">
                <span className="aw-provider-icon" aria-hidden="true">
                  <Plug size={17} />
                </span>
                <div className="aw-provider-title">
                  <h3>{server.name}</h3>
                  <span>{server.transport} transport</span>
                </div>
                <Badge tone={MCP_STATUS_TONE[server.status]} dot>
                  {MCP_STATUS_LABEL[server.status]}
                </Badge>
                <Toggle
                  checked={server.enabled}
                  onChange={() => setConnection(server, !server.enabled)}
                  label={`Enable ${server.name}`}
                />
              </div>
              <code className="aw-endpoint">{server.endpoint}</code>
              <p className="aw-card-desc">{server.description}</p>

              <div className="aw-mcp-section">
                <span className="aw-section-label">
                  Tools ({server.tools.length})
                </span>
                <div className="aw-chip-row">
                  {server.tools.length === 0 ? (
                    <span className="aw-muted">No tools advertised yet</span>
                  ) : (
                    <>
                      {server.tools.slice(0, 8).map((tool) => (
                        <span className="aw-tag aw-mono" key={tool}>
                          {tool}
                        </span>
                      ))}
                      {server.tools.length > 8 ? (
                        <span className="aw-tag aw-tag-more">
                          +{server.tools.length - 8} more
                        </span>
                      ) : null}
                    </>
                  )}
                </div>
              </div>

              <div className="aw-mcp-section">
                <span className="aw-section-label">
                  Resources ({server.resources.length})
                </span>
                <div className="aw-chip-row">
                  {server.resources.length === 0 ? (
                    <span className="aw-muted">No resources advertised</span>
                  ) : (
                    server.resources.map((resource) => (
                      <span className="aw-tag aw-mono" key={resource}>
                        {resource}
                      </span>
                    ))
                  )}
                </div>
              </div>

              <div className="aw-card-foot">
                <span className="aw-muted aw-mono">{server.id}</span>
                <div className="aw-card-actions">
                  <IconButton
                    label={`Remove ${server.name}`}
                    icon={Trash2}
                    tone="danger"
                    onClick={() => removeServer(server)}
                  />
                  {server.status === 'connected' ? (
                    <Button
                      variant="secondary"
                      size="sm"
                      icon={pingingId === server.id ? Loader2 : RefreshCw}
                      disabled={pingingId !== null}
                      onClick={() => pingServer(server)}
                    >
                      {pingingId === server.id ? 'Pinging…' : 'Ping'}
                    </Button>
                  ) : (
                    <Button
                      variant="primary"
                      size="sm"
                      icon={Plug}
                      onClick={() => setConnection(server, true)}
                    >
                      Connect
                    </Button>
                  )}
                  {server.enabled ? (
                    <Button
                      variant="secondary"
                      size="sm"
                      icon={Ban}
                      onClick={() => setConnection(server, false)}
                    >
                      Disconnect
                    </Button>
                  ) : null}
                </div>
              </div>
            </article>
          ))}
        </div>
      )}

      <Modal
        open={newOpen}
        onClose={() => setNewOpen(false)}
        title="Add MCP server"
        description="Register a stdio process or HTTP/SSE endpoint as a tool and resource provider."
        eyebrow="MCP"
        footer={
          <>
            <Button variant="secondary" onClick={() => setNewOpen(false)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              icon={Plus}
              disabled={!draft.name.trim()}
              onClick={createServer}
            >
              Add server
            </Button>
          </>
        }
      >
        <div className="aw-form-grid">
          <FormField label="Server name">
            <input
              className="aw-input"
              value={draft.name}
              onChange={(event) => setDraft((prev) => ({ ...prev, name: event.target.value }))}
              placeholder="e.g. linear"
              autoFocus
            />
          </FormField>
          <div className="aw-detail-grid">
            <FormField label="Transport">
              <select
                className="aw-select"
                value={draft.transport}
                onChange={(event) =>
                  setDraft((prev) => ({
                    ...prev,
                    transport: event.target.value as 'stdio' | 'http',
                  }))
                }
              >
                <option value="stdio">stdio</option>
                <option value="http">HTTP / SSE</option>
              </select>
            </FormField>
            <FormField label="Endpoint">
              <input
                className="aw-input"
                value={draft.endpoint}
                onChange={(event) =>
                  setDraft((prev) => ({ ...prev, endpoint: event.target.value }))
                }
                placeholder={
                  draft.transport === 'http'
                    ? 'https://mcp.example.com/sse'
                    : 'python scripts/my_mcp.py'
                }
              />
            </FormField>
          </div>
          <FormField label="Description">
            <textarea
              className="aw-textarea"
              rows={3}
              value={draft.description}
              onChange={(event) =>
                setDraft((prev) => ({ ...prev, description: event.target.value }))
              }
              placeholder="What does this server expose to agents?"
            />
          </FormField>
        </div>
      </Modal>
    </div>
  );
};

/* ═══════════════════════════════════════════════════════════════════════════
   SKILL
   ═══════════════════════════════════════════════════════════════════════════ */

interface SkillDraft {
  id?: string;
  name: string;
  description: string;
  trigger: string;
  version: string;
  toolsText: string;
  instructions: string;
  enabled: boolean;
}

const EMPTY_SKILL_DRAFT: SkillDraft = {
  name: '',
  description: '',
  trigger: '',
  version: '1.0.0',
  toolsText: '',
  instructions: '',
  enabled: true,
};

function skillToDraft(skill: SkillItem): SkillDraft {
  return {
    id: skill.id,
    name: skill.name,
    description: skill.description,
    trigger: skill.trigger,
    version: skill.version,
    toolsText: skill.tools.join(', '),
    instructions: skill.instructions,
    enabled: skill.enabled,
  };
}

function draftToTools(text: string): string[] {
  return Array.from(
    new Set(
      text
        .split(',')
        .map((item) => item.trim())
        .filter(Boolean),
    ),
  );
}

const SkillFields: React.FC<{
  value: SkillDraft;
  onChange: (patch: Partial<SkillDraft>) => void;
}> = ({ value, onChange }) => (
  <div className="aw-form-grid">
    <div className="aw-detail-grid">
      <FormField label="Name">
        <input
          className="aw-input"
          value={value.name}
          onChange={(event) => onChange({ name: event.target.value })}
          placeholder="e.g. Deep research"
        />
      </FormField>
      <FormField label="Version">
        <input
          className="aw-input"
          value={value.version}
          onChange={(event) => onChange({ version: event.target.value })}
          placeholder="1.0.0"
        />
      </FormField>
    </div>
    <FormField label="Description">
      <textarea
        className="aw-textarea"
        rows={2}
        value={value.description}
        onChange={(event) => onChange({ description: event.target.value })}
        placeholder="What outcome does this skill produce?"
      />
    </FormField>
    <FormField label="Trigger" hint="Slash command or intent phrase that activates the skill.">
      <input
        className="aw-input"
        value={value.trigger}
        onChange={(event) => onChange({ trigger: event.target.value })}
        placeholder="/research · “research this”"
      />
    </FormField>
    <FormField label="Tools" hint="Comma separated tool names available to the skill.">
      <input
        className="aw-input"
        value={value.toolsText}
        onChange={(event) => onChange({ toolsText: event.target.value })}
        placeholder="web_search, read_page, search_memory"
      />
    </FormField>
    <FormField label="Instructions" hint="Step-by-step guidance the agent follows when the skill is active.">
      <textarea
        className="aw-textarea aw-textarea-code"
        rows={8}
        value={value.instructions}
        onChange={(event) => onChange({ instructions: event.target.value })}
        placeholder="1. Restate the question…"
      />
    </FormField>
  </div>
);

export const SkillView: React.FC = () => {
  const toast = useToast();
  const [skills, setSkills] = useStoredState<SkillItem[]>(STORAGE_KEYS.skills, SEED_SKILLS);
  const [query, setQuery] = useState('');
  const [editDraft, setEditDraft] = useState<SkillDraft | null>(null);
  const [newOpen, setNewOpen] = useState(false);
  const [newDraft, setNewDraft] = useState<SkillDraft>(EMPTY_SKILL_DRAFT);

  const safeSkills = Array.isArray(skills) ? skills : SEED_SKILLS;

  useEffect(() => {
    const liveApi = liveCatalogApi();
    if (typeof liveApi.getSkills !== 'function') return undefined;
    let cancelled = false;
    void Promise.resolve()
      .then(() => liveApi.getSkills!())
      .then((list) => {
        if (cancelled || !Array.isArray(list) || list.length === 0) return;
        const mapped: SkillItem[] = list.map((info, index) => {
          const name = String(info.name || info.id || `Skill ${index + 1}`).trim();
          const id =
            (typeof info.id === 'string' && info.id.trim()) ||
            name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '') ||
            `skill-${index + 1}`;
          const description =
            (typeof info.description === 'string' && info.description.trim()) ||
            'Workspace skill advertised by the NEXUS backend.';
          let tools: string[] = [];
          const schema = info.inputSchema;
          if (schema && typeof schema === 'object' && !Array.isArray(schema)) {
            const properties = (schema as { properties?: unknown }).properties;
            if (properties && typeof properties === 'object' && !Array.isArray(properties)) {
              tools = Object.keys(properties as Record<string, unknown>);
            }
          }
          const slug = name.toLowerCase().replace(/\s+/g, '-');
          return {
            id,
            name,
            description,
            trigger: `/${slug}`,
            tools,
            version: typeof info.version === 'string' && info.version.trim() ? info.version : '1.0.0',
            enabled: true,
            instructions: description,
          };
        });
        setSkills(mapped);
      })
      .catch(() => {
        /* keep seeded skills */
      });
    return () => {
      cancelled = true;
    };
  }, [setSkills]);

  const stats = useMemo(() => {
    const enabled = safeSkills.filter((skill) => skill.enabled).length;
    const toolRefs = safeSkills.reduce((sum, skill) => sum + skill.tools.length, 0);
    const uniqueTools = new Set(safeSkills.flatMap((skill) => skill.tools));
    return { enabled, toolRefs, uniqueTools: uniqueTools.size };
  }, [safeSkills]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return safeSkills;
    return safeSkills.filter((skill) =>
      `${skill.name} ${skill.description} ${skill.trigger} ${skill.tools.join(' ')}`
        .toLowerCase()
        .includes(q),
    );
  }, [safeSkills, query]);

  const toggleSkill = (skill: SkillItem) => {
    const nextEnabled = !skill.enabled;
    setSkills((prev) =>
      (Array.isArray(prev) ? prev : SEED_SKILLS).map((item) =>
        item.id === skill.id ? { ...item, enabled: nextEnabled } : item,
      ),
    );
    toast(`${skill.name} ${nextEnabled ? 'enabled' : 'disabled'}`, 'info');
  };

  const openSkill = (skill: SkillItem) => setEditDraft(skillToDraft(skill));
  const closeDrawer = () => setEditDraft(null);

  const saveSkill = () => {
    if (!editDraft || !editDraft.id) return;
    const name = editDraft.name.trim();
    if (!name) {
      toast('Skill name is required', 'error');
      return;
    }
    const targetId = editDraft.id;
    setSkills((prev) =>
      (Array.isArray(prev) ? prev : SEED_SKILLS).map((item) =>
        item.id === targetId
          ? {
              ...item,
              name,
              description: editDraft.description.trim() || 'No description provided.',
              trigger:
                editDraft.trigger.trim() || `/${name.toLowerCase().replace(/\s+/g, '-')}`,
              version: editDraft.version.trim() || '1.0.0',
              tools: draftToTools(editDraft.toolsText),
              instructions:
                editDraft.instructions.trim() ||
                'Follow the workspace instructions for this skill.',
              enabled: editDraft.enabled,
            }
          : item,
      ),
    );
    toast(`${name} updated`, 'success');
    setEditDraft(null);
  };

  const deleteSkill = (skill: SkillItem) => {
    setSkills((prev) =>
      (Array.isArray(prev) ? prev : SEED_SKILLS).filter((item) => item.id !== skill.id),
    );
    setEditDraft(null);
    toast(`${skill.name} deleted`, 'info');
  };

  const createSkill = () => {
    const name = newDraft.name.trim();
    if (!name) return;
    const skill: SkillItem = {
      id: uid('sk'),
      name,
      description: newDraft.description.trim() || 'Custom workspace skill.',
      trigger: newDraft.trigger.trim() || `/${name.toLowerCase().replace(/\s+/g, '-')}`,
      tools: draftToTools(newDraft.toolsText),
      version: newDraft.version.trim() || '1.0.0',
      enabled: newDraft.enabled,
      instructions:
        newDraft.instructions.trim() ||
        '1. Restate the task.\n2. Gather workspace evidence.\n3. Return the smallest complete answer.',
    };
    setSkills((prev) => [...(Array.isArray(prev) ? prev : SEED_SKILLS), skill]);
    setNewDraft(EMPTY_SKILL_DRAFT);
    setNewOpen(false);
    setQuery('');
    toast(`${name} created`, 'success');
  };

  const editingSkill = editDraft?.id
    ? safeSkills.find((skill) => skill.id === editDraft.id) ?? null
    : null;

  return (
    <div className="aw-view">
      <ViewHeader
        eyebrow="System"
        title="Skill"
        description="Reusable instructions and tool bindings that agents can trigger by slash command or intent phrase."
        actions={
          <Button variant="primary" icon={Plus} onClick={() => setNewOpen(true)}>
            New skill
          </Button>
        }
      />

      <div className="aw-stats-grid">
        <StatCard label="Total skills" value={formatNumber(safeSkills.length)} icon={Sparkles} hint={`${stats.enabled} enabled`} />
        <StatCard label="Enabled" value={formatNumber(stats.enabled)} icon={CheckCircle2} hint="Available to agents" />
        <StatCard label="Tools referenced" value={formatNumber(stats.toolRefs)} icon={Wrench} hint="Across all skill instructions" />
        <StatCard label="Unique tools" value={formatNumber(stats.uniqueTools)} icon={Zap} hint="Distinct tool bindings" />
      </div>

      <div className="aw-card aw-toolbar-card">
        <div className="aw-toolbar">
          <SearchField
            value={query}
            onChange={setQuery}
            placeholder="Search skills, triggers, or tools…"
            label="Search skills"
            className="aw-search-wide"
          />
          <div className="aw-toolbar-spacer" />
          <span className="aw-muted">
            Showing {filtered.length} of {safeSkills.length} skills
          </span>
        </div>
      </div>

      {filtered.length === 0 ? (
        <EmptyBlock
          icon={Sparkles}
          title="No skills match"
          body="Try another name, trigger, or tool."
          action={
            <Button variant="secondary" onClick={() => setQuery('')}>
              Clear search
            </Button>
          }
        />
      ) : (
        <div className="aw-skill-grid">
          {filtered.map((skill) => (
            <article className={`aw-card aw-skill-card${skill.enabled ? '' : ' is-disabled'}`} key={skill.id}>
              <div className="aw-skill-head">
                <span className="aw-skill-icon" aria-hidden="true">
                  <Sparkles size={17} />
                </span>
                <div className="aw-provider-title">
                  <h2>{skill.name}</h2>
                  <span>Version {skill.version}</span>
                </div>
                <Toggle
                  checked={skill.enabled}
                  onChange={() => toggleSkill(skill)}
                  label={`Enable ${skill.name}`}
                />
              </div>
              <p className="aw-card-desc">{skill.description}</p>
              <div className="aw-skill-trigger">
                <Zap size={12} aria-hidden="true" />
                <span>{skill.trigger}</span>
              </div>
              <div className="aw-chip-row">
                {skill.tools.slice(0, 5).map((tool) => (
                  <span className="aw-tag aw-mono" key={tool}>
                    {tool}
                  </span>
                ))}
                {skill.tools.length > 5 ? (
                  <span className="aw-tag aw-tag-more">+{skill.tools.length - 5} more</span>
                ) : null}
                {skill.tools.length === 0 ? (
                  <span className="aw-muted">No tools bound</span>
                ) : null}
              </div>
              <p className="aw-skill-preview">{truncateText(skill.instructions, 150)}</p>
              <div className="aw-card-foot">
                <Badge tone={skill.enabled ? 'success' : 'neutral'} dot>
                  {skill.enabled ? 'Enabled' : 'Disabled'}
                </Badge>
                <Button
                  variant="secondary"
                  size="sm"
                  icon={Pencil}
                  onClick={() => openSkill(skill)}
                >
                  Open skill
                </Button>
              </div>
            </article>
          ))}
        </div>
      )}

      <Drawer
        open={Boolean(editDraft)}
        onClose={closeDrawer}
        eyebrow={editingSkill ? `Skill ${editingSkill.id}` : 'Skill'}
        title={editDraft ? `Edit ${editDraft.name || 'skill'}` : 'Edit skill'}
        width="min(620px, 100vw)"
        footer={
          editDraft ? (
            <>
              {editingSkill ? (
                <Button variant="danger" icon={Trash2} onClick={() => deleteSkill(editingSkill)}>
                  Delete
                </Button>
              ) : null}
              <Button variant="secondary" onClick={closeDrawer}>
                Cancel
              </Button>
              <Button
                variant="primary"
                icon={Save}
                disabled={!editDraft.name.trim()}
                onClick={saveSkill}
              >
                Save skill
              </Button>
            </>
          ) : undefined
        }
      >
        {editDraft ? (
          <div className="aw-detail-stack">
            <SkillFields
              value={editDraft}
              onChange={(patch) => setEditDraft((prev) => (prev ? { ...prev, ...patch } : prev))}
            />
            <SettingRow
              title="Skill enabled"
              description="Disabled skills remain available here but are not offered to agents."
            >
              <Toggle
                checked={editDraft.enabled}
                onChange={(next) =>
                  setEditDraft((prev) => (prev ? { ...prev, enabled: next } : prev))
                }
                label="Skill enabled"
              />
            </SettingRow>
          </div>
        ) : null}
      </Drawer>

      <Modal
        open={newOpen}
        onClose={() => setNewOpen(false)}
        title="New skill"
        description="Bundle instructions and tools into a reusable capability agents can trigger."
        eyebrow="Skills"
        size="lg"
        footer={
          <>
            <Button variant="secondary" onClick={() => setNewOpen(false)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              icon={Plus}
              disabled={!newDraft.name.trim()}
              onClick={createSkill}
            >
              Create skill
            </Button>
          </>
        }
      >
        <SkillFields
          value={newDraft}
          onChange={(patch) => setNewDraft((prev) => ({ ...prev, ...patch }))}
        />
      </Modal>
    </div>
  );
};

/* ═══════════════════════════════════════════════════════════════════════════
   TOOLS
   ═══════════════════════════════════════════════════════════════════════════ */

const TOOL_CATEGORY_ORDER: ToolCategory[] = ['Web', 'Code', 'Memory', 'Files', 'System', 'Comms'];
const TOOL_SOURCE_ORDER: Array<ToolDef['source']> = ['Built-in', 'MCP', 'Custom'];
const TOOL_CATEGORY_TONE: Record<ToolCategory, BadgeTone> = {
  Web: 'info',
  Code: 'success',
  Memory: 'warning',
  Files: 'neutral',
  System: 'danger',
  Comms: 'outline',
};
const TOOL_SOURCE_TONE: Record<ToolDef['source'], BadgeTone> = {
  'Built-in': 'neutral',
  MCP: 'info',
  Custom: 'outline',
};

const LIVE_TOOL_CATEGORY_RULES: Array<{ category: ToolCategory; pattern: RegExp }> = [
  { category: 'Web', pattern: /web|search|http|browser|fetch|url|crawl/i },
  { category: 'Code', pattern: /code|git|test|shell|exec|run_|python|compile|lint|diff/i },
  { category: 'Memory', pattern: /memory|recall|knowledge|embed|graph|concept/i },
  { category: 'Files', pattern: /file|filesystem|directory|read|write|path|fs_/i },
  { category: 'Comms', pattern: /mail|email|slack|notify|message|chat|comms|send/i },
  { category: 'System', pattern: /system|health|process|env|time|clock|host|docker/i },
];

/** Backend tool categories (`/v1/tools`) mapped onto workspace tabs. */
const LIVE_TOOL_BACKEND_CATEGORY: Record<string, ToolCategory> = {
  web: 'Web',
  files: 'Files',
  projects: 'Files',
  data: 'Files',
  code: 'Code',
  analysis: 'Code',
  math: 'Code',
  physics: 'Code',
  '3d': 'Code',
  utilities: 'System',
  system: 'System',
  governance: 'System',
  desktop: 'System',
  memory: 'Memory',
  skills: 'Memory',
  reasoning: 'Memory',
  swarm: 'Comms',
  multimodal: 'Comms',
};

function liveToolCategory(rawCategory: string | undefined, name: string): ToolCategory {
  const raw = (rawCategory ?? '').trim();
  const exact = TOOL_CATEGORY_ORDER.find(
    (category) => category.toLowerCase() === raw.toLowerCase(),
  );
  if (exact) return exact;
  const mapped = LIVE_TOOL_BACKEND_CATEGORY[raw.toLowerCase()];
  if (mapped) return mapped;
  const haystack = `${raw} ${name}`;
  for (const rule of LIVE_TOOL_CATEGORY_RULES) {
    if (rule.pattern.test(haystack)) return rule.category;
  }
  return 'System';
}

function liveErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof Error && error.message) return error.message;
  const record =
    error !== null && typeof error === 'object' ? (error as Record<string, unknown>) : null;
  if (record && typeof record.detail === 'string' && record.detail) return record.detail;
  return fallback;
}

function toolSchemaSummary(schema: Record<string, unknown> | null | undefined): {
  required: string[];
  optional: string[];
} {
  const properties =
    schema && typeof schema.properties === 'object' && schema.properties !== null
      ? (schema.properties as Record<string, unknown>)
      : {};
  const required =
    schema && Array.isArray(schema.required)
      ? schema.required.filter((item): item is string => typeof item === 'string')
      : [];
  return {
    required,
    optional: Object.keys(properties).filter((name) => !required.includes(name)),
  };
}

export const ToolsView: React.FC = () => {
  const toast = useToast();
  const [tools, setTools] = useStoredState<ToolDef[]>(STORAGE_KEYS.tools, SEED_TOOLS);
  const [categoryFilter, setCategoryFilter] = useState<'all' | ToolCategory>('all');
  const [sourceFilter, setSourceFilter] = useState<'all' | ToolDef['source']>('all');
  const [query, setQuery] = useState('');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [playgroundArgs, setPlaygroundArgs] = useState('{\n  "input": "workspace sample"\n}');
  const [playgroundOutput, setPlaygroundOutput] = useState<string | null>(null);
  const [playgroundError, setPlaygroundError] = useState<string | null>(null);
  const [playgroundRunning, setPlaygroundRunning] = useState(false);
  const [catalogLoading, setCatalogLoading] = useState(false);
  const [catalogError, setCatalogError] = useState<string | null>(null);
  const [approvalsAvailable, setApprovalsAvailable] = useState(false);
  const [approvalsError, setApprovalsError] = useState<string | null>(null);
  const [approvedIds, setApprovedIds] = useState<Set<string>>(() => new Set());
  const [grantingId, setGrantingId] = useState<string | null>(null);
  const [grantErrors, setGrantErrors] = useState<Record<string, string>>({});
  const playRunRef = useRef(0);
  const toolsRequestRef = useRef(0);
  const approvalsRequestRef = useRef(0);

  useEffect(
    () => () => {
      playRunRef.current += 1;
      toolsRequestRef.current += 1;
      approvalsRequestRef.current += 1;
    },
    [],
  );

  const refreshTools = useCallback(async () => {
    const liveApi = liveCatalogApi();
    if (typeof liveApi.getTools !== 'function') return;
    const requestId = ++toolsRequestRef.current;
    setCatalogLoading(true);
    setCatalogError(null);
    try {
      const response = await liveApi.getTools();
      if (toolsRequestRef.current !== requestId) return;
      const list = Array.isArray(response?.tools) ? response.tools : [];
      setTools(
        list.map((tool) => ({
          id: tool.id,
          name: tool.name,
          description: tool.description || 'Registered NEXUS tool.',
          category: liveToolCategory(tool.category, tool.name),
          source:
            tool.name.startsWith('mcp_') || tool.id.startsWith('mcp_')
              ? 'MCP'
              : tool.is_self_generated
                ? 'Custom'
                : 'Built-in',
          enabled: !/(disabled|deprecated|offline)/i.test(tool.status || ''),
          usageCount: typeof tool.use_count === 'number' ? tool.use_count : 0,
          lastUsedAt: nowIso(),
          tags: Array.isArray(tool.tags) ? tool.tags : [],
          requiresApproval: Boolean(tool.requires_approval),
          inputSchema: tool.input_schema ?? null,
        })),
      );
    } catch (error) {
      if (toolsRequestRef.current !== requestId) return;
      setCatalogError(liveErrorMessage(error, 'GET /v1/tools failed.'));
    } finally {
      if (toolsRequestRef.current === requestId) setCatalogLoading(false);
    }
  }, [setTools]);

  const refreshApprovals = useCallback(async () => {
    const liveApi = liveCatalogApi();
    if (typeof liveApi.getToolApprovals !== 'function') {
      setApprovalsAvailable(false);
      return;
    }
    const requestId = ++approvalsRequestRef.current;
    try {
      const items = await liveApi.getToolApprovals();
      if (approvalsRequestRef.current !== requestId) return;
      const next = new Set(
        (Array.isArray(items) ? items : [])
          .filter((item) => item.approved)
          .map((item) => item.tool_id),
      );
      setApprovedIds(next);
      setApprovalsAvailable(true);
      setApprovalsError(null);
    } catch (error) {
      if (approvalsRequestRef.current !== requestId) return;
      setApprovalsAvailable(false);
      setApprovalsError(liveErrorMessage(error, 'GET /v1/tools/approvals failed.'));
    }
  }, []);

  useEffect(() => {
    void refreshTools();
    void refreshApprovals();
  }, [refreshTools, refreshApprovals]);

  const safeTools = Array.isArray(tools) ? tools : SEED_TOOLS;

  const stats = useMemo(() => {
    const enabled = safeTools.filter((tool) => tool.enabled).length;
    const mcp = safeTools.filter((tool) => tool.source === 'MCP').length;
    const usage = safeTools.reduce((sum, tool) => sum + (tool.usageCount ?? 0), 0);
    return { enabled, mcp, usage };
  }, [safeTools]);

  const categoryCounts = useMemo(() => {
    const base: Record<string, number> = { all: safeTools.length };
    for (const category of TOOL_CATEGORY_ORDER) base[category] = 0;
    for (const tool of safeTools) base[tool.category] = (base[tool.category] ?? 0) + 1;
    return base;
  }, [safeTools]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return safeTools.filter((tool) => {
      if (categoryFilter !== 'all' && tool.category !== categoryFilter) return false;
      if (sourceFilter !== 'all' && tool.source !== sourceFilter) return false;
      if (q) {
        const haystack = `${tool.name} ${tool.description} ${tool.category} ${tool.source} ${(tool.tags ?? []).join(' ')}`;
        if (!haystack.toLowerCase().includes(q)) return false;
      }
      return true;
    });
  }, [safeTools, categoryFilter, sourceFilter, query]);

  const approvalGatedCount = useMemo(
    () => safeTools.filter((tool) => tool.requiresApproval).length,
    [safeTools],
  );
  const approvedGatedCount = useMemo(
    () => safeTools.filter((tool) => tool.requiresApproval && approvedIds.has(tool.id)).length,
    [safeTools, approvedIds],
  );

  const isApproved = (tool: ToolDef) => !tool.requiresApproval || approvedIds.has(tool.id);

  const selected = selectedId
    ? safeTools.find((tool) => tool.id === selectedId) ?? null
    : null;

  const resetPlayground = () => {
    playRunRef.current += 1;
    setPlaygroundArgs('{\n  "input": "workspace sample"\n}');
    setPlaygroundOutput(null);
    setPlaygroundError(null);
    setPlaygroundRunning(false);
  };

  const openTool = (tool: ToolDef) => {
    resetPlayground();
    setSelectedId(tool.id);
  };

  const closeDrawer = () => {
    resetPlayground();
    setSelectedId(null);
  };

  const toggleTool = (tool: ToolDef) => {
    const nextEnabled = !tool.enabled;
    setTools((prev) =>
      (Array.isArray(prev) ? prev : SEED_TOOLS).map((item) =>
        item.id === tool.id ? { ...item, enabled: nextEnabled } : item,
      ),
    );
    toast(`${tool.name} ${nextEnabled ? 'enabled' : 'disabled'}`, 'info');
  };

  const grantApproval = async (tool: ToolDef) => {
    const liveApi = liveCatalogApi();
    if (typeof liveApi.grantToolApprovals !== 'function') return;
    setGrantingId(tool.id);
    setGrantErrors((prev) => {
      const next = { ...prev };
      delete next[tool.id];
      return next;
    });
    try {
      await liveApi.grantToolApprovals([tool.id]);
      setApprovedIds((prev) => new Set(prev).add(tool.id));
      setApprovalsAvailable(true);
      setApprovalsError(null);
      toast(`Approval granted for ${tool.name}`, 'success');
    } catch (error) {
      setGrantErrors((prev) => ({
        ...prev,
        [tool.id]: liveErrorMessage(error, 'Could not grant approval.'),
      }));
    } finally {
      setGrantingId(null);
    }
  };

  const runPlayground = (tool: ToolDef) => {
    if (!tool.enabled) {
      setPlaygroundError('Enable this tool before running a test call.');
      setPlaygroundOutput(null);
      return;
    }
    if (tool.requiresApproval && !approvedIds.has(tool.id)) {
      setPlaygroundOutput(null);
      setPlaygroundError(
        approvalsAvailable
          ? `Tenant approval is missing for tool:${tool.id}. An admin can grant it with POST /v1/tools/approvals/grant.`
          : `This tool requires tenant approval (tool:${tool.id}). Grant it with an admin API key via POST /v1/tools/approvals/grant.`,
      );
      return;
    }
    let parsed: unknown;
    try {
      parsed = JSON.parse(playgroundArgs.trim() || '{}');
    } catch (error) {
      setPlaygroundError(
        `Invalid JSON: ${error instanceof Error ? error.message : 'parse error'}`,
      );
      setPlaygroundOutput(null);
      return;
    }
    if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) {
      setPlaygroundOutput(null);
      setPlaygroundError('Tool parameters must be a JSON object.');
      return;
    }
    const liveApi = liveCatalogApi();
    if (typeof liveApi.executeTool !== 'function') {
      setPlaygroundOutput(null);
      setPlaygroundError(
        'Live execution is unavailable: this API client does not expose executeTool (POST /v1/tools/execute, admin API key required).',
      );
      return;
    }
    setPlaygroundError(null);
    setPlaygroundOutput(null);
    setPlaygroundRunning(true);
    playRunRef.current += 1;
    const token = playRunRef.current;
    void Promise.resolve()
      .then(() => liveApi.executeTool!(tool.id, parsed as Record<string, unknown>))
      .then((response) => {
        if (playRunRef.current !== token) return;
        setPlaygroundRunning(false);
        setPlaygroundOutput(
          JSON.stringify(
            {
              ok: true,
              tool: tool.name,
              mode: 'live',
              endpoint: 'POST /v1/tools/execute',
              response,
            },
            null,
            2,
          ),
        );
      })
      .catch((error: unknown) => {
        if (playRunRef.current !== token) return;
        setPlaygroundRunning(false);
        setPlaygroundOutput(null);
        setPlaygroundError(liveErrorMessage(error, 'Tool execution failed.'));
      });
  };

  const copyPlayground = async () => {
    if (!playgroundOutput) return;
    const ok = await copyText(playgroundOutput);
    toast(ok ? 'Result copied' : 'Could not copy result', ok ? 'success' : 'error');
  };

  const categoryChips = [
    { id: 'all', label: 'All', count: categoryCounts.all },
    ...TOOL_CATEGORY_ORDER.map((category) => ({
      id: category,
      label: category,
      count: categoryCounts[category] ?? 0,
    })),
  ];

  const clearFilters = () => {
    setCategoryFilter('all');
    setSourceFilter('all');
    setQuery('');
  };

  const filtersActive =
    categoryFilter !== 'all' || sourceFilter !== 'all' || query.trim().length > 0;

  const selectedSchema = selected
    ? toolSchemaSummary(selected.inputSchema)
    : { required: [], optional: [] };
  const canExecuteLive = typeof liveCatalogApi().executeTool === 'function';
  const canGrantLive =
    typeof liveCatalogApi().grantToolApprovals === 'function' && approvalsAvailable;

  return (
    <div className="aw-view">
      <ViewHeader
        eyebrow="System"
        title="Tools"
        description="Every tool in the backend registry. Inspect schemas and approvals, then send real test calls through POST /v1/tools/execute (admin API key required)."
      />

      {catalogError ? (
        <div className="aw-banner is-error" role="alert">
          <CircleAlert size={15} aria-hidden="true" />
          <div>
            <strong>Tool catalog unavailable</strong>
            <span>{catalogError}</span>
          </div>
          <div className="aw-banner-actions">
            <Button
              variant="secondary"
              size="sm"
              icon={RefreshCw}
              onClick={() => void refreshTools()}
            >
              Retry
            </Button>
          </div>
        </div>
      ) : null}

      {approvalsError ? (
        <div className="aw-banner is-warning" role="status">
          <AlertTriangle size={15} aria-hidden="true" />
          <div>
            <strong>Approval status unavailable</strong>
            <span>
              {approvalsError} — approval-gated tools stay disabled until an admin API key grants
              them.
            </span>
          </div>
        </div>
      ) : null}

      {approvalsAvailable && approvalGatedCount > 0 ? (
        <div className="aw-tools-approval-note">
          <ShieldCheck size={14} aria-hidden="true" />
          <span>
            <strong>{approvedGatedCount}</strong> of {approvalGatedCount} approval-gated tool
            {approvalGatedCount === 1 ? '' : 's'} approved for this tenant.
          </span>
        </div>
      ) : null}

      <div className="aw-stats-grid">
        <StatCard label="Registered tools" value={formatNumber(safeTools.length)} icon={Wrench} hint="Built-in, MCP, and custom" />
        <StatCard label="Enabled" value={formatNumber(stats.enabled)} icon={CheckCircle2} hint="Marked available in this view" />
        <StatCard label="MCP-sourced" value={formatNumber(stats.mcp)} icon={Plug} hint="Provided by MCP servers" />
        <StatCard label="Total usage" value={formatNumber(stats.usage)} icon={Gauge} hint="Calls across recorded history" />
      </div>

      <div className="aw-card aw-toolbar-card">
        <div className="aw-toolbar">
          <FilterChips
            options={categoryChips}
            value={categoryFilter}
            onChange={(id) => setCategoryFilter(id as 'all' | ToolCategory)}
            label="Filter tools by category"
          />
          <div className="aw-toolbar-spacer" />
          <div className="aw-toolbar-group">
            <Button
              variant="secondary"
              size="sm"
              icon={catalogLoading ? Loader2 : RefreshCw}
              disabled={catalogLoading}
              onClick={() => {
                void refreshTools();
                void refreshApprovals();
              }}
            >
              {catalogLoading ? 'Refreshing…' : 'Refresh'}
            </Button>
            <select
              className="aw-select"
              aria-label="Filter tools by source"
              value={sourceFilter}
              onChange={(event) =>
                setSourceFilter(event.target.value as 'all' | ToolDef['source'])
              }
            >
              <option value="all">All sources</option>
              {TOOL_SOURCE_ORDER.map((source) => (
                <option key={source} value={source}>
                  {source}
                </option>
              ))}
            </select>
            <SearchField
              value={query}
              onChange={setQuery}
              placeholder="Search tools…"
              label="Search tools"
              className="aw-search-compact"
            />
          </div>
        </div>
        {filtersActive ? (
          <div className="aw-filter-summary">
            <span>
              Showing <strong>{filtered.length}</strong> of {safeTools.length} tools
            </span>
            <button type="button" className="aw-text-btn" onClick={clearFilters}>
              Clear filters
            </button>
          </div>
        ) : null}
      </div>

      {filtered.length === 0 ? (
        <EmptyBlock
          icon={Wrench}
          title="No tools match"
          body="Try another category, source, or search term."
          action={
            <Button variant="secondary" icon={RefreshCw} onClick={clearFilters}>
              Clear filters
            </Button>
          }
        />
      ) : (
        <div className="aw-card aw-tools-card">
          <div className="aw-table-wrap">
            <table className="aw-table aw-tools-table">
              <thead>
                <tr>
                  <th>Tool</th>
                  <th>Category</th>
                  <th>Source</th>
                  <th>Approval</th>
                  <th className="aw-num">Calls</th>
                  <th>Last used</th>
                  <th>Enabled</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((tool) => {
                  const approved = approvedIds.has(tool.id);
                  return (
                    <tr key={tool.id} className="aw-table-click" onClick={() => openTool(tool)}>
                      <td>
                        <button
                          type="button"
                          className="aw-tool-cell"
                          onClick={(event) => {
                            event.stopPropagation();
                            openTool(tool);
                          }}
                        >
                          <span className="aw-tool-cell-icon" aria-hidden="true">
                            <Wrench size={14} />
                          </span>
                          <span className="aw-tool-cell-text">
                            <strong className="aw-mono">{tool.name}</strong>
                            <span>{tool.description}</span>
                          </span>
                        </button>
                      </td>
                      <td>
                        <Badge tone={TOOL_CATEGORY_TONE[tool.category]}>{tool.category}</Badge>
                      </td>
                      <td>
                        <Badge tone={TOOL_SOURCE_TONE[tool.source]}>{tool.source}</Badge>
                      </td>
                      <td>
                        {tool.requiresApproval ? (
                          <Badge tone={approved ? 'success' : 'warning'} dot>
                            {approved ? 'Approved' : 'Needs approval'}
                          </Badge>
                        ) : (
                          <span className="aw-muted-dash">Not required</span>
                        )}
                      </td>
                      <td className="aw-num">{formatNumber(tool.usageCount)}</td>
                      <td>{relativeTime(tool.lastUsedAt)}</td>
                      <td onClick={(event) => event.stopPropagation()}>
                        <Toggle
                          checked={tool.enabled}
                          onChange={() => toggleTool(tool)}
                          label={`Enable ${tool.name}`}
                        />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <Drawer
        open={Boolean(selected)}
        onClose={closeDrawer}
        eyebrow={selected ? `${selected.category} · ${selected.source}` : 'Tool'}
        title={selected ? selected.name : 'Tool details'}
        width="min(620px, 100vw)"
        footer={
          selected ? (
            <>
              {playgroundOutput ? (
                <Button variant="secondary" icon={Copy} onClick={() => void copyPlayground()}>
                  Copy result
                </Button>
              ) : null}
              <Button variant="primary" onClick={closeDrawer}>
                Done
              </Button>
            </>
          ) : undefined
        }
      >
        {selected ? (
          <div className="aw-detail-stack">
            <div className="aw-chip-row">
              <Badge tone={TOOL_CATEGORY_TONE[selected.category]}>{selected.category}</Badge>
              <Badge tone={TOOL_SOURCE_TONE[selected.source]}>{selected.source}</Badge>
              {selected.requiresApproval ? (
                <Badge tone={isApproved(selected) ? 'success' : 'warning'} dot>
                  {isApproved(selected) ? 'Approved' : 'Needs approval'}
                </Badge>
              ) : null}
              <Badge tone={selected.enabled ? 'success' : 'neutral'} dot>
                {selected.enabled ? 'Enabled' : 'Disabled'}
              </Badge>
            </div>
            <p className="aw-detail-text">{selected.description}</p>
            {selected.tags && selected.tags.length > 0 ? (
              <div className="aw-tool-tags">
                {selected.tags.map((tag) => (
                  <Badge key={tag} tone="outline">
                    {tag}
                  </Badge>
                ))}
              </div>
            ) : null}

            {grantErrors[selected.id] ? (
              <div className="aw-banner is-error" role="alert">
                <CircleAlert size={15} aria-hidden="true" />
                <div>
                  <strong>Approval request failed</strong>
                  <span>{grantErrors[selected.id]}</span>
                </div>
              </div>
            ) : null}

            <SettingRow
              title="Tool enabled in this view"
              description="Disabled tools are marked unavailable in this view and cannot be run from the playground."
            >
              <Toggle
                checked={selected.enabled}
                onChange={() => toggleTool(selected)}
                label={`Enable ${selected.name}`}
              />
            </SettingRow>

            {selected.requiresApproval ? (
              <SettingRow
                title="Tenant approval"
                description={
                  isApproved(selected)
                    ? `Approved for tool:${selected.id} in this tenant.`
                    : `Approval required for tool:${selected.id}. An admin API key can grant it with POST /v1/tools/approvals/grant.`
                }
              >
                {isApproved(selected) ? (
                  <Badge tone="success" dot>
                    Approved
                  </Badge>
                ) : canGrantLive ? (
                  <Button
                    variant="primary"
                    size="sm"
                    icon={grantingId === selected.id ? Loader2 : ShieldCheck}
                    disabled={grantingId === selected.id}
                    onClick={() => void grantApproval(selected)}
                  >
                    {grantingId === selected.id ? 'Granting…' : 'Grant approval'}
                  </Button>
                ) : (
                  <Badge tone="warning" dot>
                    Needs approval
                  </Badge>
                )}
              </SettingRow>
            ) : null}

            <div className="aw-kv">
              <div className="aw-kv-row">
                <span className="aw-kv-key">Tool ID</span>
                <span className="aw-kv-val aw-mono">{selected.id}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Total calls</span>
                <span className="aw-kv-val">{formatNumber(selected.usageCount)}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Last used</span>
                <span className="aw-kv-val">{formatFullDateTime(selected.lastUsedAt)}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Endpoint</span>
                <span className="aw-kv-val aw-mono">POST /v1/tools/execute</span>
              </div>
            </div>

            <div className="aw-tool-schema">
              <div className="aw-section-head">
                <div>
                  <h3 className="aw-section-title">Input schema</h3>
                  <p className="aw-card-desc">
                    {selectedSchema.required.length > 0
                      ? `Required: ${selectedSchema.required.join(', ')}`
                      : 'No required fields.'}
                    {selectedSchema.optional.length > 0
                      ? ` · Optional: ${selectedSchema.optional.join(', ')}`
                      : ''}
                  </p>
                </div>
                <Code2 size={16} aria-hidden="true" />
              </div>
              {selected.inputSchema ? (
                <pre className="aw-tool-schema-code">
                  {JSON.stringify(selected.inputSchema, null, 2)}
                </pre>
              ) : (
                <p className="aw-detail-text">This tool does not publish an input schema.</p>
              )}
            </div>

            <div className="aw-playground">
              <div className="aw-section-head">
                <div>
                  <h3 className="aw-section-title">Playground</h3>
                  <p className="aw-card-desc">
                    Send a real test call through POST /v1/tools/execute (admin API key required).
                  </p>
                </div>
                <Terminal size={16} aria-hidden="true" />
              </div>
              {!canExecuteLive ? (
                <div className="aw-banner is-warning" role="status">
                  <AlertTriangle size={15} aria-hidden="true" />
                  <div>
                    <strong>Live execution unavailable</strong>
                    <span>This API client does not expose POST /v1/tools/execute.</span>
                  </div>
                </div>
              ) : null}
              {selected.requiresApproval && !isApproved(selected) ? (
                <div className="aw-banner is-warning" role="status">
                  <ShieldAlert size={15} aria-hidden="true" />
                  <div>
                    <strong>Approval required</strong>
                    <span>
                      Tenant approval is missing for tool:{selected.id}. An admin API key can
                      grant it with POST /v1/tools/approvals/grant before running a test call.
                    </span>
                  </div>
                </div>
              ) : null}
              <FormField label="Arguments (JSON)">
                <textarea
                  className="aw-textarea aw-textarea-code"
                  rows={5}
                  value={playgroundArgs}
                  spellCheck={false}
                  onChange={(event) => {
                    setPlaygroundArgs(event.target.value);
                    if (playgroundError) setPlaygroundError(null);
                  }}
                />
              </FormField>
              {playgroundError ? (
                <div className="aw-banner is-error" role="alert">
                  <CircleAlert size={15} aria-hidden="true" />
                  <div>
                    <strong>Run failed</strong>
                    <span>{playgroundError}</span>
                  </div>
                </div>
              ) : null}
              <div className="aw-playground-actions">
                <Button
                  variant="primary"
                  icon={playgroundRunning ? Loader2 : Play}
                  disabled={
                    playgroundRunning ||
                    !selected.enabled ||
                    (selected.requiresApproval && !isApproved(selected))
                  }
                  onClick={() => runPlayground(selected)}
                >
                  {playgroundRunning ? 'Running test call…' : 'Run test call'}
                </Button>
                <Button
                  variant="secondary"
                  icon={RotateCw}
                  disabled={playgroundRunning}
                  onClick={resetPlayground}
                >
                  Reset payload
                </Button>
              </div>
              {playgroundOutput ? (
                <div>
                  <div className="aw-section-head">
                    <h3 className="aw-section-title">Result</h3>
                    <button
                      type="button"
                      className="aw-text-btn"
                      onClick={() => void copyPlayground()}
                    >
                      <Copy size={12} aria-hidden="true" /> Copy
                    </button>
                  </div>
                  <pre className="aw-code aw-code-wrap">{playgroundOutput}</pre>
                </div>
              ) : null}
            </div>
          </div>
        ) : null}
      </Drawer>
    </div>
  );
};

/* ═══════════════════════════════════════════════════════════════════════════
   NOTIFICATIONS
   ═══════════════════════════════════════════════════════════════════════════ */

const NOTIFICATION_TONE: Record<NotificationItem['tone'], BadgeTone> = {
  alert: 'danger',
  warning: 'warning',
  info: 'info',
  success: 'success',
};

const NOTIFICATION_ICON: Record<NotificationItem['tone'], LucideIcon> = {
  alert: CircleAlert,
  warning: AlertTriangle,
  info: Bell,
  success: CheckCircle2,
};

const NOTIFICATION_PREF_FIELDS: Array<{
  key: keyof NotificationPrefs;
  title: string;
  description: string;
}> = [
  {
    key: 'approvals',
    title: 'Approval requests',
    description: 'High-risk tool calls waiting for an operator decision.',
  },
  {
    key: 'taskFailures',
    title: 'Task failures',
    description: 'Tasks that fail or become blocked on the agent queue.',
  },
  {
    key: 'syncErrors',
    title: 'Asset sync errors',
    description: 'Failed replications, degraded targets, and checksum mismatches.',
  },
  {
    key: 'trafficAnomalies',
    title: 'Traffic anomalies',
    description: 'Error-rate spikes and unusual inbound traffic sources.',
  },
  {
    key: 'weeklyDigest',
    title: 'Weekly digest',
    description: 'A Monday summary of tasks, findings, and traffic.',
  },
];

export const NotificationsView: React.FC = () => {
  const toast = useToast();
  const [notifications, setNotifications] = useStoredState<NotificationItem[]>(
    STORAGE_KEYS.notifications,
    SEED_NOTIFICATIONS,
  );
  const [prefs, setPrefs] = useStoredState<NotificationPrefs>(
    STORAGE_KEYS.notificationPrefs,
    DEFAULT_NOTIFICATION_PREFS,
  );
  const [filter, setFilter] = useState<'all' | 'unread' | 'read'>('all');

  const safeNotifications = Array.isArray(notifications) ? notifications : SEED_NOTIFICATIONS;
  const safePrefs = useMemo<NotificationPrefs>(
    () => ({ ...DEFAULT_NOTIFICATION_PREFS, ...(prefs ?? {}) }),
    [prefs],
  );

  const unread = useMemo(
    () => safeNotifications.filter((item) => !item.read).length,
    [safeNotifications],
  );
  const attention = useMemo(
    () =>
      safeNotifications.filter(
        (item) => (item.tone === 'alert' || item.tone === 'warning') && !item.read,
      ).length,
    [safeNotifications],
  );
  const enabledPrefs = NOTIFICATION_PREF_FIELDS.filter((field) => safePrefs[field.key]).length;

  const filtered = useMemo(() => {
    if (filter === 'unread') return safeNotifications.filter((item) => !item.read);
    if (filter === 'read') return safeNotifications.filter((item) => item.read);
    return safeNotifications;
  }, [safeNotifications, filter]);

  const chips = [
    { id: 'all', label: 'All', count: safeNotifications.length },
    { id: 'unread', label: 'Unread', count: unread },
    { id: 'read', label: 'Read', count: safeNotifications.length - unread },
  ];

  const markAllRead = () => {
    setNotifications((prev) =>
      (Array.isArray(prev) ? prev : SEED_NOTIFICATIONS).map((item) => ({
        ...item,
        read: true,
      })),
    );
    toast('All notifications marked read', 'success');
  };

  const toggleRead = (item: NotificationItem) => {
    setNotifications((prev) =>
      (Array.isArray(prev) ? prev : SEED_NOTIFICATIONS).map((entry) =>
        entry.id === item.id ? { ...entry, read: !entry.read } : entry,
      ),
    );
  };

  const removeNotification = (item: NotificationItem) => {
    setNotifications((prev) =>
      (Array.isArray(prev) ? prev : SEED_NOTIFICATIONS).filter(
        (entry) => entry.id !== item.id,
      ),
    );
    toast('Notification removed', 'info');
  };

  const sendTest = () => {
    const entry: NotificationItem = {
      id: uid('ntf'),
      title: 'Test notification',
      body: 'Synthetic alert to verify workspace notification delivery routing.',
      tone: 'warning',
      source: 'NEXUS',
      read: false,
      createdAt: nowIso(),
    };
    setNotifications((prev) => [entry, ...(Array.isArray(prev) ? prev : SEED_NOTIFICATIONS)]);
    setFilter('all');
    toast('Test notification created', 'success');
  };

  const updatePref = (key: keyof NotificationPrefs, next: boolean) => {
    setPrefs((prev) => ({ ...DEFAULT_NOTIFICATION_PREFS, ...(prev ?? {}), [key]: next }));
  };

  const clearFilters = () => setFilter('all');

  return (
    <div className="aw-view">
      <ViewHeader
        eyebrow="System"
        title="Notifications"
        description="Alerts from approvals, findings, sync jobs, and traffic monitoring, plus the event types that should notify you."
        actions={
          <>
            <Button variant="secondary" icon={Zap} onClick={sendTest}>
              Send test
            </Button>
            <Button variant="primary" icon={Check} disabled={unread === 0} onClick={markAllRead}>
              Mark all read
            </Button>
          </>
        }
      />

      <div className="aw-stats-grid">
        <StatCard label="Unread" value={formatNumber(unread)} icon={Bell} hint="Waiting for review" />
        <StatCard label="Needs attention" value={formatNumber(attention)} icon={AlertTriangle} hint="Unread alerts and warnings" />
        <StatCard label="Total notifications" value={formatNumber(safeNotifications.length)} icon={Mail} hint={`${safeNotifications.length - unread} read`} />
        <StatCard label="Event preferences" value={`${enabledPrefs}/${NOTIFICATION_PREF_FIELDS.length}`} icon={Settings2} hint="Enabled event types" />
      </div>

      <div className="aw-card aw-toolbar-card">
        <div className="aw-toolbar">
          <FilterChips
            options={chips}
            value={filter}
            onChange={(id) => setFilter(id as 'all' | 'unread' | 'read')}
            label="Filter notifications"
          />
          <div className="aw-toolbar-spacer" />
          {unread > 0 ? (
            <span className="aw-live-pill">
              <i aria-hidden="true" />
              {unread} unread
            </span>
          ) : (
            <Badge tone="success" dot>
              All caught up
            </Badge>
          )}
        </div>
      </div>

      {filtered.length === 0 ? (
        <EmptyBlock
          icon={Bell}
          title={filter === 'unread' ? 'You are all caught up' : 'No notifications here'}
          body={
            filter === 'unread'
              ? 'New approval requests, findings, and sync alerts will appear here.'
              : 'Switch filters or send a test notification to see the list in action.'
          }
          action={
            <Button variant="secondary" onClick={clearFilters}>
              Show all notifications
            </Button>
          }
        />
      ) : (
        <div className="aw-notification-list">
          {filtered.map((item) => {
            const Icon = NOTIFICATION_ICON[item.tone];
            return (
              <article
                className={`aw-notification-item is-${item.tone}${item.read ? ' is-read' : ' is-unread'}`}
                key={item.id}
              >
                <button
                  type="button"
                  className="aw-notification-main"
                  onClick={() => toggleRead(item)}
                  aria-label={`${item.read ? 'Mark unread' : 'Mark read'}: ${item.title}`}
                >
                  <span className={`aw-notification-icon is-${item.tone}`} aria-hidden="true">
                    <Icon size={16} />
                  </span>
                  <span className="aw-notification-text">
                    <span className="aw-notification-title-row">
                      <strong>{item.title}</strong>
                      {!item.read ? <i className="aw-unread-dot" aria-hidden="true" /> : null}
                    </span>
                    <span className="aw-notification-body">{item.body}</span>
                    <span className="aw-notification-meta">
                      <Badge tone={NOTIFICATION_TONE[item.tone]}>{titleCase(item.tone)}</Badge>
                      <span>{item.source}</span>
                      <span className="aw-meta-dot" aria-hidden="true" />
                      <span>{formatListTime(item.createdAt)}</span>
                    </span>
                  </span>
                </button>
                <div className="aw-notification-side">
                  <IconButton
                    label={item.read ? 'Mark unread' : 'Mark read'}
                    icon={item.read ? Mail : Check}
                    onClick={() => toggleRead(item)}
                  />
                  <IconButton
                    label={`Delete notification: ${item.title}`}
                    icon={Trash2}
                    tone="danger"
                    onClick={() => removeNotification(item)}
                  />
                </div>
              </article>
            );
          })}
        </div>
      )}

      <div className="aw-card aw-pref-card">
        <div className="aw-card-head">
          <div>
            <h2 className="aw-card-title">Notification preferences</h2>
            <p className="aw-card-desc">
              Choose which workspace events should surface as notifications.
            </p>
          </div>
          <Badge tone="outline">Local browser</Badge>
        </div>
        <div className="aw-settings-list">
          {NOTIFICATION_PREF_FIELDS.map((field) => (
            <SettingRow key={field.key} title={field.title} description={field.description}>
              <Toggle
                checked={Boolean(safePrefs[field.key])}
                onChange={(next) => updatePref(field.key, next)}
                label={field.title}
              />
            </SettingRow>
          ))}
        </div>
      </div>
    </div>
  );
};

/* ═══════════════════════════════════════════════════════════════════════════
   INTERCEPTION RULES
   ═══════════════════════════════════════════════════════════════════════════ */

const RULE_ACTION_ORDER: RuleAction[] = ['block', 'approval', 'redact', 'allow'];
const RULE_ACTION_LABEL: Record<RuleAction, string> = {
  block: 'Block',
  approval: 'Require approval',
  redact: 'Redact',
  allow: 'Allow',
};
const RULE_ACTION_TONE: Record<RuleAction, BadgeTone> = {
  block: 'danger',
  approval: 'warning',
  redact: 'info',
  allow: 'success',
};
const RULE_ACTION_ICON: Record<RuleAction, LucideIcon> = {
  block: Ban,
  approval: ShieldAlert,
  redact: ScanSearch,
  allow: CheckCircle2,
};

interface RuleDraft {
  name: string;
  description: string;
  pattern: string;
  action: RuleAction;
  enabled: boolean;
}

const EMPTY_RULE_DRAFT: RuleDraft = {
  name: '',
  description: '',
  pattern: '',
  action: 'block',
  enabled: true,
};

function ruleToDraft(rule: InterceptionRule): RuleDraft {
  return {
    name: rule.name,
    description: rule.description,
    pattern: rule.pattern,
    action: rule.action,
    enabled: rule.enabled,
  };
}

export const InterceptionRulesView: React.FC = () => {
  const toast = useToast();
  const [rules, setRules] = useStoredState<InterceptionRule[]>(
    STORAGE_KEYS.interceptionRules,
    SEED_INTERCEPTION_RULES,
  );
  const [rulesEnabled, setRulesEnabled] = useStoredState<boolean>(
    STORAGE_KEYS.rulesEnabled,
    true,
  );
  const [actionFilter, setActionFilter] = useState<'all' | RuleAction>('all');
  const [query, setQuery] = useState('');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [draft, setDraft] = useState<RuleDraft | null>(null);
  const [newOpen, setNewOpen] = useState(false);
  const [newDraft, setNewDraft] = useState<RuleDraft>(EMPTY_RULE_DRAFT);

  const safeRules = Array.isArray(rules) ? rules : SEED_INTERCEPTION_RULES;
  const enforcing = Boolean(rulesEnabled);

  const stats = useMemo(() => {
    const active = enforcing ? safeRules.filter((rule) => rule.enabled) : [];
    const matches = active.reduce((sum, rule) => sum + rule.matches24h, 0);
    const approval = active.filter((rule) => rule.action === 'approval').length;
    const blocked = active.filter((rule) => rule.action === 'block').length;
    const redacted = active.filter((rule) => rule.action === 'redact').length;
    return { active: active.length, matches, approval, blocked, redacted };
  }, [safeRules, enforcing]);

  const actionCounts = useMemo(() => {
    const base: Record<string, number> = { all: safeRules.length };
    for (const action of RULE_ACTION_ORDER) base[action] = 0;
    for (const rule of safeRules) base[rule.action] = (base[rule.action] ?? 0) + 1;
    return base;
  }, [safeRules]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return safeRules.filter((rule) => {
      if (actionFilter !== 'all' && rule.action !== actionFilter) return false;
      if (q) {
        const haystack = `${rule.name} ${rule.description} ${rule.pattern} ${rule.action} ${rule.id}`;
        if (!haystack.toLowerCase().includes(q)) return false;
      }
      return true;
    });
  }, [safeRules, actionFilter, query]);

  const selected = selectedId
    ? safeRules.find((rule) => rule.id === selectedId) ?? null
    : null;

  const actionChips = [
    { id: 'all', label: 'All', count: actionCounts.all },
    ...RULE_ACTION_ORDER.map((action) => ({
      id: action,
      label: RULE_ACTION_LABEL[action],
      count: actionCounts[action] ?? 0,
    })),
  ];

  const updateRule = (id: string, patch: Partial<InterceptionRule>, announce?: string) => {
    setRules((prev) =>
      (Array.isArray(prev) ? prev : SEED_INTERCEPTION_RULES).map((rule) =>
        rule.id === id ? { ...rule, ...patch } : rule,
      ),
    );
    if (announce) toast(announce, 'success');
  };

  const toggleRule = (rule: InterceptionRule) => {
    const nextEnabled = !rule.enabled;
    updateRule(rule.id, { enabled: nextEnabled }, `${rule.name} ${nextEnabled ? 'enabled' : 'disabled'}`);
  };

  const openRule = (rule: InterceptionRule) => {
    setSelectedId(rule.id);
    setDraft(ruleToDraft(rule));
  };

  const closeDrawer = () => {
    setSelectedId(null);
    setDraft(null);
  };

  const moveRule = (index: number, direction: -1 | 1) => {
    setRules((prev) => {
      const list = [...(Array.isArray(prev) ? prev : SEED_INTERCEPTION_RULES)];
      const target = index + direction;
      if (target < 0 || target >= list.length) return list;
      const [item] = list.splice(index, 1);
      list.splice(target, 0, item);
      return list;
    });
  };

  const saveRule = () => {
    if (!selectedId || !draft) return;
    const name = draft.name.trim();
    if (!name) {
      toast('Rule name is required', 'error');
      return;
    }
    const pattern = draft.pattern.trim();
    if (!pattern) {
      toast('Rule pattern is required', 'error');
      return;
    }
    updateRule(
      selectedId,
      {
        name,
        description: draft.description.trim() || 'No description provided for this rule.',
        pattern,
        action: draft.action,
        enabled: draft.enabled,
      },
      `${name} updated`,
    );
    closeDrawer();
  };

  const deleteRule = (rule: InterceptionRule) => {
    setRules((prev) =>
      (Array.isArray(prev) ? prev : SEED_INTERCEPTION_RULES).filter(
        (item) => item.id !== rule.id,
      ),
    );
    closeDrawer();
    toast(`${rule.name} deleted`, 'info');
  };

  const createRule = () => {
    const name = newDraft.name.trim();
    const pattern = newDraft.pattern.trim();
    if (!name) {
      toast('Rule name is required', 'error');
      return;
    }
    if (!pattern) {
      toast('Rule pattern is required', 'error');
      return;
    }
    const rule: InterceptionRule = {
      id: uid('rule'),
      name,
      description: newDraft.description.trim() || 'No description provided for this rule.',
      pattern,
      action: newDraft.action,
      enabled: newDraft.enabled,
      matches24h: 0,
    };
    setRules((prev) => [...(Array.isArray(prev) ? prev : SEED_INTERCEPTION_RULES), rule]);
    setNewDraft(EMPTY_RULE_DRAFT);
    setNewOpen(false);
    setActionFilter('all');
    setQuery('');
    toast(`${name} added to the rule chain`, 'success');
  };

  const exportRules = () => {
    const ok = downloadTextFile(
      'nexus-interception-rules.json',
      JSON.stringify({ rulesEnabled: enforcing, rules: safeRules }, null, 2),
      'application/json;charset=utf-8',
    );
    toast(
      ok ? `Exported ${safeRules.length} interception rules` : 'Export is unavailable in this browser',
      ok ? 'success' : 'error',
    );
  };

  const clearFilters = () => {
    setActionFilter('all');
    setQuery('');
  };

  const filtersActive = actionFilter !== 'all' || query.trim().length > 0;
  const selectedIndex = selected
    ? safeRules.findIndex((rule) => rule.id === selected.id)
    : -1;

  return (
    <div className="aw-view">
      <ViewHeader
        eyebrow="System"
        title="Interception Rules"
        description="Ordered policy chain applied to inbound prompts and tool calls before they reach models or external systems."
        actions={
          <>
            <Button variant="secondary" icon={Download} onClick={exportRules}>
              Export JSON
            </Button>
            <Button variant="primary" icon={Plus} onClick={() => setNewOpen(true)}>
              New rule
            </Button>
          </>
        }
      />

      <div className="aw-stats-grid">
        <StatCard
          label="Active rules"
          value={`${stats.active}/${safeRules.length}`}
          icon={ShieldCheck}
          hint={enforcing ? 'Evaluated top to bottom' : 'Engine paused globally'}
        />
        <StatCard
          label="Matches (24h)"
          value={formatNumber(stats.matches)}
          icon={Activity}
          hint="Hits across active rules"
        />
        <StatCard
          label="Require approval"
          value={formatNumber(stats.approval)}
          icon={ShieldAlert}
          hint="Hold for operator decision"
        />
        <StatCard
          label="Blocked / redacted"
          value={`${formatNumber(stats.blocked)} / ${formatNumber(stats.redacted)}`}
          icon={Ban}
          hint="Active block and redact rules"
        />
      </div>

      <div className="aw-card aw-rule-master">
        <div className="aw-rule-master-text">
          <span className="aw-provider-icon" aria-hidden="true">
            <Shield size={17} />
          </span>
          <div>
            <strong>Interception engine</strong>
            <span>
              When paused, rules remain configured but nothing is blocked, redacted, or held for
              approval.
            </span>
          </div>
        </div>
        <div className="aw-rule-master-side">
          <Badge tone={enforcing ? 'success' : 'neutral'} dot>
            {enforcing ? 'Enforcing' : 'Paused'}
          </Badge>
          <Toggle
            checked={enforcing}
            onChange={(next) => {
              setRulesEnabled(next);
              toast(
                next ? 'Interception enforcement resumed' : 'Interception paused globally',
                next ? 'success' : 'info',
              );
            }}
            label="Enable interception rules"
          />
        </div>
      </div>

      <div className="aw-card aw-toolbar-card">
        <div className="aw-toolbar">
          <FilterChips
            options={actionChips}
            value={actionFilter}
            onChange={(id) => setActionFilter(id as 'all' | RuleAction)}
            label="Filter interception rules by action"
          />
          <div className="aw-toolbar-spacer" />
          <SearchField
            value={query}
            onChange={setQuery}
            placeholder="Search rules or patterns…"
            label="Search interception rules"
            className="aw-search-compact"
          />
        </div>
        {filtersActive ? (
          <div className="aw-filter-summary">
            <span>
              Showing <strong>{filtered.length}</strong> of {safeRules.length} rules
            </span>
            <button type="button" className="aw-text-btn" onClick={clearFilters}>
              Clear filters
            </button>
          </div>
        ) : null}
      </div>

      {filtered.length === 0 ? (
        <EmptyBlock
          icon={Shield}
          title={safeRules.length === 0 ? 'No interception rules' : 'No rules match these filters'}
          body={
            safeRules.length === 0
              ? 'Add a rule to block, approve, redact, or allow requests before they reach a model.'
              : 'Try another action or clear the search text.'
          }
          action={
            safeRules.length === 0 ? (
              <Button variant="primary" icon={Plus} onClick={() => setNewOpen(true)}>
                New rule
              </Button>
            ) : (
              <Button variant="secondary" icon={RefreshCw} onClick={clearFilters}>
                Clear filters
              </Button>
            )
          }
        />
      ) : (
        <div className="aw-rule-list">
          {filtered.map((rule) => {
            const Icon = RULE_ACTION_ICON[rule.action];
            const position = safeRules.findIndex((item) => item.id === rule.id);
            const effective = enforcing && rule.enabled;
            return (
              <article
                className={`aw-card aw-rule-card${effective ? '' : ' is-disabled'}`}
                key={rule.id}
              >
                <div className="aw-rule-order">
                  <span className="aw-rule-index" aria-hidden="true">
                    {position + 1}
                  </span>
                  <span className="aw-rule-handle" aria-hidden="true">
                    <GripVertical size={15} />
                  </span>
                  <IconButton
                    label={`Move ${rule.name} up`}
                    icon={ArrowUp}
                    iconSize={14}
                    disabled={position <= 0}
                    onClick={() => moveRule(position, -1)}
                  />
                  <IconButton
                    label={`Move ${rule.name} down`}
                    icon={ArrowDown}
                    iconSize={14}
                    disabled={position < 0 || position >= safeRules.length - 1}
                    onClick={() => moveRule(position, 1)}
                  />
                </div>

                <button
                  type="button"
                  className="aw-rule-main"
                  onClick={() => openRule(rule)}
                  aria-label={`Open rule ${rule.name}`}
                >
                  <span className="aw-item-topline">
                    <span className="aw-item-id">{rule.id}</span>
                    <Badge tone={RULE_ACTION_TONE[rule.action]} dot>
                      <Icon size={11} aria-hidden="true" />
                      {RULE_ACTION_LABEL[rule.action]}
                    </Badge>
                    <Badge tone={effective ? 'success' : 'neutral'}>
                      {rule.enabled ? (enforcing ? 'Active' : 'Engine paused') : 'Disabled'}
                    </Badge>
                    <span className="aw-rule-matches">
                      {formatNumber(rule.matches24h)} matches / 24h
                    </span>
                  </span>
                  <span className="aw-item-title">{rule.name}</span>
                  <span className="aw-item-desc">{rule.description}</span>
                  <code className="aw-rule-pattern">{rule.pattern}</code>
                </button>

                <div className="aw-rule-side">
                  <Toggle
                    checked={rule.enabled}
                    onChange={() => toggleRule(rule)}
                    label={`Enable ${rule.name}`}
                  />
                  <Button
                    variant="secondary"
                    size="sm"
                    icon={Eye}
                    onClick={() => openRule(rule)}
                  >
                    Inspect
                  </Button>
                </div>
              </article>
            );
          })}
        </div>
      )}

      <Drawer
        open={Boolean(selected && draft)}
        onClose={closeDrawer}
        eyebrow={selected ? `${selected.id} · position ${selectedIndex + 1} of ${safeRules.length}` : 'Rule'}
        title={selected ? selected.name : 'Rule details'}
        subtitle={selected ? `${formatNumber(selected.matches24h)} matches in the last 24 hours` : undefined}
        width="min(620px, 100vw)"
        footer={
          selected && draft ? (
            <>
              <Button variant="danger" icon={Trash2} onClick={() => deleteRule(selected)}>
                Delete
              </Button>
              <Button variant="secondary" onClick={closeDrawer}>
                Cancel
              </Button>
              <Button variant="primary" icon={Save} onClick={saveRule}>
                Save rule
              </Button>
            </>
          ) : undefined
        }
      >
        {selected && draft ? (
          <div className="aw-detail-stack">
            <div className="aw-form-grid">
              <FormField label="Name">
                <input
                  className="aw-input"
                  value={draft.name}
                  onChange={(event) =>
                    setDraft((prev) => (prev ? { ...prev, name: event.target.value } : prev))
                  }
                />
              </FormField>
              <FormField label="Description">
                <textarea
                  className="aw-textarea"
                  rows={3}
                  value={draft.description}
                  onChange={(event) =>
                    setDraft((prev) =>
                      prev ? { ...prev, description: event.target.value } : prev,
                    )
                  }
                />
              </FormField>
              <div className="aw-detail-grid">
                <FormField label="Action">
                  <select
                    className="aw-select"
                    value={draft.action}
                    onChange={(event) =>
                      setDraft((prev) =>
                        prev ? { ...prev, action: event.target.value as RuleAction } : prev,
                      )
                    }
                  >
                    {RULE_ACTION_ORDER.map((action) => (
                      <option key={action} value={action}>
                        {RULE_ACTION_LABEL[action]}
                      </option>
                    ))}
                  </select>
                </FormField>
                <FormField label="State">
                  <div className="aw-inline-control">
                    <Toggle
                      checked={draft.enabled}
                      onChange={(next) =>
                        setDraft((prev) => (prev ? { ...prev, enabled: next } : prev))
                      }
                      label="Rule enabled"
                    />
                    <span className="aw-muted">
                      {draft.enabled ? 'Rule is enabled' : 'Rule is disabled'}
                    </span>
                  </div>
                </FormField>
              </div>
              <FormField label="Pattern" hint="Expression evaluated against the intercepted payload.">
                <textarea
                  className="aw-textarea aw-textarea-code"
                  rows={5}
                  spellCheck={false}
                  value={draft.pattern}
                  onChange={(event) =>
                    setDraft((prev) => (prev ? { ...prev, pattern: event.target.value } : prev))
                  }
                />
              </FormField>
            </div>
            <div className="aw-kv">
              <div className="aw-kv-row">
                <span className="aw-kv-key">Rule ID</span>
                <span className="aw-kv-val aw-mono">{selected.id}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Chain position</span>
                <span className="aw-kv-val">
                  {selectedIndex + 1} of {safeRules.length}
                  {selectedIndex === 0 ? ' — evaluated first' : ''}
                </span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Matches (24h)</span>
                <span className="aw-kv-val">{formatNumber(selected.matches24h)}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Engine state</span>
                <span className="aw-kv-val">{enforcing ? 'Enforcing globally' : 'Paused globally'}</span>
              </div>
            </div>
          </div>
        ) : null}
      </Drawer>

      <Modal
        open={newOpen}
        onClose={() => setNewOpen(false)}
        title="New interception rule"
        description="Add a rule to the end of the chain. Reorder it from the list after creating."
        eyebrow="Interception Rules"
        footer={
          <>
            <Button variant="secondary" onClick={() => setNewOpen(false)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              icon={Plus}
              disabled={!newDraft.name.trim() || !newDraft.pattern.trim()}
              onClick={createRule}
            >
              Create rule
            </Button>
          </>
        }
      >
        <div className="aw-form-grid">
          <FormField label="Name">
            <input
              className="aw-input"
              value={newDraft.name}
              onChange={(event) =>
                setNewDraft((prev) => ({ ...prev, name: event.target.value }))
              }
              placeholder="e.g. Require approval for network calls"
              autoFocus
            />
          </FormField>
          <FormField label="Description">
            <textarea
              className="aw-textarea"
              rows={2}
              value={newDraft.description}
              onChange={(event) =>
                setNewDraft((prev) => ({ ...prev, description: event.target.value }))
              }
              placeholder="Why does this rule exist and what should it protect?"
            />
          </FormField>
          <FormField label="Action">
            <select
              className="aw-select"
              value={newDraft.action}
              onChange={(event) =>
                setNewDraft((prev) => ({ ...prev, action: event.target.value as RuleAction }))
              }
            >
              {RULE_ACTION_ORDER.map((action) => (
                <option key={action} value={action}>
                  {RULE_ACTION_LABEL[action]}
                </option>
              ))}
            </select>
          </FormField>
          <FormField label="Pattern" hint="Expression evaluated against the intercepted payload.">
            <textarea
              className="aw-textarea aw-textarea-code"
              rows={4}
              spellCheck={false}
              value={newDraft.pattern}
              onChange={(event) =>
                setNewDraft((prev) => ({ ...prev, pattern: event.target.value }))
              }
              placeholder={'host not in allowlist("api.openai.com")'}
            />
          </FormField>
          <SettingRow title="Enabled on create" description="You can toggle the rule at any time from the list.">
            <Toggle
              checked={newDraft.enabled}
              onChange={(next) => setNewDraft((prev) => ({ ...prev, enabled: next }))}
              label="Enable new rule"
            />
          </SettingRow>
        </div>
      </Modal>
    </div>
  );
};

/* ═══════════════════════════════════════════════════════════════════════════
   ASSET INTERCEPTION
   ═══════════════════════════════════════════════════════════════════════════ */

const POLICY_ACTION_ORDER: AssetPolicyAction[] = ['quarantine', 'redact', 'approval', 'flag', 'block'];
const POLICY_ACTION_LABEL: Record<AssetPolicyAction, string> = {
  quarantine: 'Quarantine',
  redact: 'Redact',
  approval: 'Require approval',
  flag: 'Flag',
  block: 'Block',
};
const POLICY_ACTION_TONE: Record<AssetPolicyAction, BadgeTone> = {
  quarantine: 'warning',
  redact: 'info',
  approval: 'warning',
  flag: 'neutral',
  block: 'danger',
};
const POLICY_MODE_LABEL: Record<AssetPolicyMode, string> = {
  active: 'Active enforcement',
  monitor: 'Monitor only',
};
const POLICY_MODE_TONE: Record<AssetPolicyMode, BadgeTone> = {
  active: 'success',
  monitor: 'info',
};
const QUARANTINE_STATUS_ORDER: QuarantineStatus[] = ['pending', 'released', 'blocked'];
const QUARANTINE_STATUS_LABEL: Record<QuarantineStatus, string> = {
  pending: 'Pending review',
  released: 'Released',
  blocked: 'Blocked',
};
const QUARANTINE_STATUS_TONE: Record<QuarantineStatus, BadgeTone> = {
  pending: 'warning',
  released: 'success',
  blocked: 'danger',
};

interface PolicyDraft {
  name: string;
  description: string;
  condition: string;
  action: AssetPolicyAction;
  mode: AssetPolicyMode;
  enabled: boolean;
  assetTypesText: string;
}

const EMPTY_POLICY_DRAFT: PolicyDraft = {
  name: '',
  description: '',
  condition: '',
  action: 'quarantine',
  mode: 'active',
  enabled: true,
  assetTypesText: 'Documents',
};

function policyToDraft(policy: AssetPolicy): PolicyDraft {
  return {
    name: policy.name,
    description: policy.description,
    condition: policy.condition,
    action: policy.action,
    mode: policy.mode,
    enabled: policy.enabled,
    assetTypesText: policy.assetTypes.join(', '),
  };
}

function parseAssetTypes(text: string): string[] {
  const parsed = text
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean);
  return parsed.length > 0 ? parsed : ['All assets'];
}

export const AssetInterceptionView: React.FC = () => {
  const toast = useToast();
  const [policies, setPolicies] = useStoredState<AssetPolicy[]>(
    STORAGE_KEYS.assetPolicies,
    SEED_ASSET_POLICIES,
  );
  const [quarantine, setQuarantine] = useStoredState<QuarantineItem[]>(
    STORAGE_KEYS.quarantine,
    SEED_QUARANTINE,
  );
  const [quarantineFilter, setQuarantineFilter] = useState<'all' | QuarantineStatus>('all');
  const [policyId, setPolicyId] = useState<string | null>(null);
  const [policyDraft, setPolicyDraft] = useState<PolicyDraft | null>(null);
  const [newPolicyOpen, setNewPolicyOpen] = useState(false);
  const [newPolicyDraft, setNewPolicyDraft] = useState<PolicyDraft>(EMPTY_POLICY_DRAFT);
  const [quarantineId, setQuarantineId] = useState<string | null>(null);

  const safePolicies = Array.isArray(policies) ? policies : SEED_ASSET_POLICIES;
  const safeQuarantine = Array.isArray(quarantine) ? quarantine : SEED_QUARANTINE;

  const stats = useMemo(() => {
    const active = safePolicies.filter(
      (policy) => policy.enabled && policy.mode === 'active',
    ).length;
    const monitor = safePolicies.filter(
      (policy) => policy.enabled && policy.mode === 'monitor',
    ).length;
    const scans = safePolicies
      .filter((policy) => policy.enabled)
      .reduce((sum, policy) => sum + policy.scans24h, 0);
    return {
      active,
      monitor,
      scans,
      pending: safeQuarantine.filter((item) => item.status === 'pending').length,
    };
  }, [safePolicies, safeQuarantine]);

  const quarantineCounts = useMemo(() => {
    const base: Record<string, number> = { all: safeQuarantine.length };
    for (const status of QUARANTINE_STATUS_ORDER) base[status] = 0;
    for (const item of safeQuarantine) base[item.status] = (base[item.status] ?? 0) + 1;
    return base;
  }, [safeQuarantine]);

  const filteredQuarantine = useMemo(
    () =>
      quarantineFilter === 'all'
        ? safeQuarantine
        : safeQuarantine.filter((item) => item.status === quarantineFilter),
    [safeQuarantine, quarantineFilter],
  );

  const selectedPolicy = policyId
    ? safePolicies.find((policy) => policy.id === policyId) ?? null
    : null;

  const selectedQuarantine = quarantineId
    ? safeQuarantine.find((item) => item.id === quarantineId) ?? null
    : null;

  const quarantineChips = [
    { id: 'all', label: 'All', count: quarantineCounts.all },
    ...QUARANTINE_STATUS_ORDER.map((status) => ({
      id: status,
      label: QUARANTINE_STATUS_LABEL[status],
      count: quarantineCounts[status] ?? 0,
    })),
  ];

  const updatePolicy = (id: string, patch: Partial<AssetPolicy>, announce?: string) => {
    setPolicies((prev) =>
      (Array.isArray(prev) ? prev : SEED_ASSET_POLICIES).map((policy) =>
        policy.id === id ? { ...policy, ...patch } : policy,
      ),
    );
    if (announce) toast(announce, 'success');
  };

  const togglePolicy = (policy: AssetPolicy) => {
    const nextEnabled = !policy.enabled;
    updatePolicy(
      policy.id,
      { enabled: nextEnabled },
      `${policy.name} ${nextEnabled ? 'enabled' : 'disabled'}`,
    );
  };

  const togglePolicyMode = (policy: AssetPolicy) => {
    const nextMode: AssetPolicyMode = policy.mode === 'active' ? 'monitor' : 'active';
    updatePolicy(
      policy.id,
      { mode: nextMode },
      `${policy.name} set to ${POLICY_MODE_LABEL[nextMode].toLowerCase()}`,
    );
  };

  const openPolicy = (policy: AssetPolicy) => {
    setPolicyId(policy.id);
    setPolicyDraft(policyToDraft(policy));
  };

  const closePolicyDrawer = () => {
    setPolicyId(null);
    setPolicyDraft(null);
  };

  const savePolicy = () => {
    if (!policyId || !policyDraft) return;
    const name = policyDraft.name.trim();
    if (!name) {
      toast('Policy name is required', 'error');
      return;
    }
    const condition = policyDraft.condition.trim();
    if (!condition) {
      toast('Policy condition is required', 'error');
      return;
    }
    updatePolicy(
      policyId,
      {
        name,
        description: policyDraft.description.trim() || 'No description provided for this policy.',
        condition,
        action: policyDraft.action,
        mode: policyDraft.mode,
        enabled: policyDraft.enabled,
        assetTypes: parseAssetTypes(policyDraft.assetTypesText),
      },
      `${name} updated`,
    );
    closePolicyDrawer();
  };

  const deletePolicy = (policy: AssetPolicy) => {
    setPolicies((prev) =>
      (Array.isArray(prev) ? prev : SEED_ASSET_POLICIES).filter(
        (item) => item.id !== policy.id,
      ),
    );
    closePolicyDrawer();
    toast(`${policy.name} deleted`, 'info');
  };

  const createPolicy = () => {
    const name = newPolicyDraft.name.trim();
    const condition = newPolicyDraft.condition.trim();
    if (!name) {
      toast('Policy name is required', 'error');
      return;
    }
    if (!condition) {
      toast('Policy condition is required', 'error');
      return;
    }
    const policy: AssetPolicy = {
      id: uid('pol'),
      name,
      description: newPolicyDraft.description.trim() || 'No description provided for this policy.',
      assetTypes: parseAssetTypes(newPolicyDraft.assetTypesText),
      action: newPolicyDraft.action,
      mode: newPolicyDraft.mode,
      enabled: newPolicyDraft.enabled,
      scans24h: 0,
      condition,
    };
    setPolicies((prev) => [...(Array.isArray(prev) ? prev : SEED_ASSET_POLICIES), policy]);
    setNewPolicyDraft(EMPTY_POLICY_DRAFT);
    setNewPolicyOpen(false);
    toast(`${name} created`, 'success');
  };

  const setQuarantineStatus = (item: QuarantineItem, status: QuarantineStatus) => {
    setQuarantine((prev) =>
      (Array.isArray(prev) ? prev : SEED_QUARANTINE).map((entry) =>
        entry.id === item.id
          ? {
              ...entry,
              status,
              reason:
                status === 'released'
                  ? `${entry.reason.split(' — ')[0]} — released by Local operator`
                  : status === 'blocked'
                    ? `${entry.reason.split(' — ')[0]} — blocked by Local operator`
                    : entry.reason,
            }
          : entry,
      ),
    );
    toast(
      status === 'released'
        ? `${item.name} released`
        : status === 'blocked'
          ? `${item.name} blocked`
          : `${item.name} reopened for review`,
      status === 'blocked' ? 'info' : 'success',
    );
  };

  const deleteQuarantine = (item: QuarantineItem) => {
    setQuarantine((prev) =>
      (Array.isArray(prev) ? prev : SEED_QUARANTINE).filter((entry) => entry.id !== item.id),
    );
    setQuarantineId(null);
    toast(`${item.name} removed from quarantine`, 'info');
  };

  const clearQuarantineFilter = () => setQuarantineFilter('all');

  const renderPolicyFields = (
    value: PolicyDraft,
    onChange: (patch: Partial<PolicyDraft>) => void,
  ) => (
    <div className="aw-form-grid">
      <FormField label="Name">
        <input
          className="aw-input"
          value={value.name}
          onChange={(event) => onChange({ name: event.target.value })}
          placeholder="e.g. Quarantine archives with secrets"
        />
      </FormField>
      <FormField label="Description">
        <textarea
          className="aw-textarea"
          rows={2}
          value={value.description}
          onChange={(event) => onChange({ description: event.target.value })}
          placeholder="What happens when an asset matches this policy?"
        />
      </FormField>
      <div className="aw-detail-grid">
        <FormField label="Action">
          <select
            className="aw-select"
            value={value.action}
            onChange={(event) => onChange({ action: event.target.value as AssetPolicyAction })}
          >
            {POLICY_ACTION_ORDER.map((action) => (
              <option key={action} value={action}>
                {POLICY_ACTION_LABEL[action]}
              </option>
            ))}
          </select>
        </FormField>
        <FormField label="Mode">
          <select
            className="aw-select"
            value={value.mode}
            onChange={(event) => onChange({ mode: event.target.value as AssetPolicyMode })}
          >
            <option value="active">Active enforcement</option>
            <option value="monitor">Monitor only</option>
          </select>
        </FormField>
      </div>
      <FormField label="Asset types" hint="Comma separated, e.g. Documents, Datasets">
        <input
          className="aw-input"
          value={value.assetTypesText}
          onChange={(event) => onChange({ assetTypesText: event.target.value })}
          placeholder="Documents, Datasets"
        />
      </FormField>
      <FormField label="Condition" hint="Expression evaluated when assets are scanned.">
        <textarea
          className="aw-textarea aw-textarea-code"
          rows={4}
          spellCheck={false}
          value={value.condition}
          onChange={(event) => onChange({ condition: event.target.value })}
          placeholder={'type == "document" and contains(secrets)'}
        />
      </FormField>
      <SettingRow
        title="Policy enabled"
        description="Disabled policies are skipped during asset scans."
      >
        <Toggle
          checked={value.enabled}
          onChange={(next) => onChange({ enabled: next })}
          label="Policy enabled"
        />
      </SettingRow>
    </div>
  );

  return (
    <div className="aw-view">
      <ViewHeader
        eyebrow="System"
        title="Asset Interception"
        description="Policies that scan models, datasets, prompts, skills, and artifacts as they enter the workspace, plus the quarantine queue awaiting operator review."
        actions={
          <Button variant="primary" icon={Plus} onClick={() => setNewPolicyOpen(true)}>
            New policy
          </Button>
        }
      />

      <div className="aw-stats-grid">
        <StatCard
          label="Active policies"
          value={`${stats.active}/${safePolicies.length}`}
          icon={ShieldCheck}
          hint="Enforcing on asset intake"
        />
        <StatCard
          label="Monitor only"
          value={formatNumber(stats.monitor)}
          icon={Eye}
          hint="Flagging without blocking"
        />
        <StatCard
          label="Assets scanned (24h)"
          value={formatNumber(stats.scans)}
          icon={ScanSearch}
          hint="Across enabled policies"
        />
        <StatCard
          label="Pending review"
          value={formatNumber(stats.pending)}
          icon={ShieldAlert}
          hint="Waiting in quarantine"
          deltaTone={stats.pending > 0 ? 'up' : 'neutral'}
        />
      </div>

      <div className="aw-section-head aw-section-head-lg">
        <div>
          <h2 className="aw-card-title">Interception policies</h2>
          <p className="aw-card-desc">
            Toggle enforcement or switch a policy to monitor mode to observe matches first.
          </p>
        </div>
        <Badge tone="outline">{safePolicies.length} policies</Badge>
      </div>

      {safePolicies.length === 0 ? (
        <EmptyBlock
          icon={ShieldCheck}
          title="No asset policies"
          body="Create a policy to scan incoming assets for secrets, PII, unsigned artifacts, or other risks."
          action={
            <Button variant="primary" icon={Plus} onClick={() => setNewPolicyOpen(true)}>
              New policy
            </Button>
          }
        />
      ) : (
        <div className="aw-policy-grid">
          {safePolicies.map((policy) => (
            <article
              className={`aw-card aw-policy-card${policy.enabled ? '' : ' is-disabled'}`}
              key={policy.id}
            >
              <div className="aw-policy-head">
                <span className="aw-provider-icon" aria-hidden="true">
                  <ShieldCheck size={17} />
                </span>
                <div className="aw-provider-title">
                  <h3>{policy.name}</h3>
                  <span className="aw-mono">{policy.id}</span>
                </div>
                <Toggle
                  checked={policy.enabled}
                  onChange={() => togglePolicy(policy)}
                  label={`Enable ${policy.name}`}
                />
              </div>

              <div className="aw-chip-row">
                <Badge tone={POLICY_ACTION_TONE[policy.action]} dot>
                  {POLICY_ACTION_LABEL[policy.action]}
                </Badge>
                <Badge tone={policy.enabled ? POLICY_MODE_TONE[policy.mode] : 'neutral'}>
                  {policy.enabled ? POLICY_MODE_LABEL[policy.mode] : 'Disabled'}
                </Badge>
                <Badge tone="outline">{formatNumber(policy.scans24h)} scans / 24h</Badge>
              </div>

              <p className="aw-card-desc">{policy.description}</p>
              <code className="aw-rule-pattern">{policy.condition}</code>

              <div className="aw-chip-row">
                {policy.assetTypes.map((type) => (
                  <span className="aw-tag" key={type}>
                    <FileArchive size={10} aria-hidden="true" />
                    {type}
                  </span>
                ))}
              </div>

              <div className="aw-card-foot">
                <Button
                  variant="secondary"
                  size="sm"
                  icon={RefreshCw}
                  onClick={() => togglePolicyMode(policy)}
                >
                  {policy.mode === 'active' ? 'Switch to monitor' : 'Enforce actively'}
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  icon={Pencil}
                  onClick={() => openPolicy(policy)}
                >
                  Edit policy
                </Button>
              </div>
            </article>
          ))}
        </div>
      )}

      <div className="aw-card aw-quarantine-card">
        <div className="aw-card-head">
          <div>
            <h2 className="aw-card-title">Quarantine queue</h2>
            <p className="aw-card-desc">
              Assets held by interception policies. Release to admit the asset or block it from the
              workspace.
            </p>
          </div>
          <FilterChips
            options={quarantineChips}
            value={quarantineFilter}
            onChange={(id) => setQuarantineFilter(id as 'all' | QuarantineStatus)}
            label="Filter quarantine items by status"
          />
        </div>

        {filteredQuarantine.length === 0 ? (
          <EmptyBlock
            icon={FileArchive}
            title={
              safeQuarantine.length === 0
                ? 'Quarantine is empty'
                : 'No quarantined items match'
            }
            body={
              safeQuarantine.length === 0
                ? 'Assets intercepted by active policies will appear here for review.'
                : 'Switch the status filter to see other intercepted assets.'
            }
            action={
              <Button
                variant="secondary"
                size="sm"
                icon={RefreshCw}
                onClick={clearQuarantineFilter}
              >
                Show all items
              </Button>
            }
          />
        ) : (
          <div className="aw-item-list">
            {filteredQuarantine.map((item) => {
              const policy = safePolicies.find((entry) => entry.id === item.policyId);
              return (
                <article className="aw-item-card aw-quarantine-item" key={item.id}>
                  <button
                    type="button"
                    className="aw-item-main"
                    onClick={() => setQuarantineId(item.id)}
                    aria-label={`Open quarantined asset ${item.name}`}
                  >
                    <span className="aw-item-topline">
                      <span className="aw-item-id">{item.id}</span>
                      <Badge tone={QUARANTINE_STATUS_TONE[item.status]} dot>
                        {QUARANTINE_STATUS_LABEL[item.status]}
                      </Badge>
                      <Badge tone="outline">{item.type}</Badge>
                      <Badge tone="neutral">{item.size}</Badge>
                    </span>
                    <span className="aw-item-title aw-mono">{item.name}</span>
                    <span className="aw-item-desc">{item.reason}</span>
                    <span className="aw-item-meta">
                      <span>Policy {policy ? policy.name : item.policyId}</span>
                      <span className="aw-meta-dot" aria-hidden="true" />
                      <span>Intercepted {relativeTime(item.interceptedAt)}</span>
                    </span>
                  </button>
                  <div className="aw-item-side">
                    {item.status === 'pending' ? (
                      <>
                        <Button
                          variant="primary"
                          size="sm"
                          icon={CheckCircle2}
                          onClick={() => setQuarantineStatus(item, 'released')}
                        >
                          Release
                        </Button>
                        <Button
                          variant="danger"
                          size="sm"
                          icon={Ban}
                          onClick={() => setQuarantineStatus(item, 'blocked')}
                        >
                          Block
                        </Button>
                      </>
                    ) : (
                      <Button
                        variant="secondary"
                        size="sm"
                        icon={RefreshCw}
                        onClick={() => setQuarantineStatus(item, 'pending')}
                      >
                        Reopen
                      </Button>
                    )}
                    <IconButton
                      label={`Inspect ${item.name}`}
                      icon={Eye}
                      onClick={() => setQuarantineId(item.id)}
                    />
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>

      <Drawer
        open={Boolean(selectedPolicy && policyDraft)}
        onClose={closePolicyDrawer}
        eyebrow={selectedPolicy ? `Policy ${selectedPolicy.id}` : 'Asset policy'}
        title={selectedPolicy ? selectedPolicy.name : 'Edit policy'}
        subtitle={selectedPolicy ? `${formatNumber(selectedPolicy.scans24h)} scans in the last 24 hours` : undefined}
        width="min(620px, 100vw)"
        footer={
          selectedPolicy && policyDraft ? (
            <>
              <Button variant="danger" icon={Trash2} onClick={() => deletePolicy(selectedPolicy)}>
                Delete
              </Button>
              <Button variant="secondary" onClick={closePolicyDrawer}>
                Cancel
              </Button>
              <Button variant="primary" icon={Save} onClick={savePolicy}>
                Save policy
              </Button>
            </>
          ) : undefined
        }
      >
        {selectedPolicy && policyDraft ? (
          <div className="aw-detail-stack">
            {renderPolicyFields(policyDraft, (patch) =>
              setPolicyDraft((prev) => (prev ? { ...prev, ...patch } : prev)),
            )}
            <div className="aw-kv">
              <div className="aw-kv-row">
                <span className="aw-kv-key">Policy ID</span>
                <span className="aw-kv-val aw-mono">{selectedPolicy.id}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Scans (24h)</span>
                <span className="aw-kv-val">{formatNumber(selectedPolicy.scans24h)}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Effective state</span>
                <span className="aw-kv-val">
                  {selectedPolicy.enabled
                    ? POLICY_MODE_LABEL[selectedPolicy.mode]
                    : 'Disabled — skipped during scans'}
                </span>
              </div>
            </div>
          </div>
        ) : null}
      </Drawer>

      <Drawer
        open={Boolean(selectedQuarantine)}
        onClose={() => setQuarantineId(null)}
        eyebrow={selectedQuarantine ? `${selectedQuarantine.id} · ${selectedQuarantine.type}` : 'Quarantine'}
        title={selectedQuarantine ? selectedQuarantine.name : 'Quarantined asset'}
        subtitle={
          selectedQuarantine
            ? `Intercepted ${formatFullDateTime(selectedQuarantine.interceptedAt)}`
            : undefined
        }
        width="min(620px, 100vw)"
        footer={
          selectedQuarantine ? (
            <>
              <Button
                variant="danger"
                icon={Trash2}
                onClick={() => deleteQuarantine(selectedQuarantine)}
              >
                Delete
              </Button>
              {selectedQuarantine.status === 'pending' ? (
                <>
                  <Button
                    variant="secondary"
                    icon={Ban}
                    onClick={() => setQuarantineStatus(selectedQuarantine, 'blocked')}
                  >
                    Block asset
                  </Button>
                  <Button
                    variant="primary"
                    icon={CheckCircle2}
                    onClick={() => setQuarantineStatus(selectedQuarantine, 'released')}
                  >
                    Release asset
                  </Button>
                </>
              ) : (
                <Button
                  variant="primary"
                  icon={RefreshCw}
                  onClick={() => setQuarantineStatus(selectedQuarantine, 'pending')}
                >
                  Reopen review
                </Button>
              )}
            </>
          ) : undefined
        }
      >
        {selectedQuarantine ? (
          <div className="aw-detail-stack">
            <div className="aw-chip-row">
              <Badge tone={QUARANTINE_STATUS_TONE[selectedQuarantine.status]} dot>
                {QUARANTINE_STATUS_LABEL[selectedQuarantine.status]}
              </Badge>
              <Badge tone="outline">{selectedQuarantine.type}</Badge>
              <Badge tone="neutral">{selectedQuarantine.size}</Badge>
            </div>

            <div
              className={`aw-banner ${
                selectedQuarantine.status === 'pending'
                  ? 'is-warning'
                  : selectedQuarantine.status === 'blocked'
                    ? 'is-error'
                    : 'is-success'
              }`}
            >
              <ShieldAlert size={15} aria-hidden="true" />
              <div>
                <strong>Interception reason</strong>
                <span>{selectedQuarantine.reason}</span>
              </div>
            </div>

            <div className="aw-kv">
              <div className="aw-kv-row">
                <span className="aw-kv-key">Asset ID</span>
                <span className="aw-kv-val aw-mono">{selectedQuarantine.id}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Triggered policy</span>
                <span className="aw-kv-val">
                  {safePolicies.find((policy) => policy.id === selectedQuarantine.policyId)?.name ??
                    selectedQuarantine.policyId}
                </span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Size</span>
                <span className="aw-kv-val">{selectedQuarantine.size}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Intercepted</span>
                <span className="aw-kv-val">
                  {formatFullDateTime(selectedQuarantine.interceptedAt)}
                </span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Policy expression</span>
                <span className="aw-kv-val aw-mono">
                  {safePolicies.find((policy) => policy.id === selectedQuarantine.policyId)
                    ?.condition ?? '—'}
                </span>
              </div>
            </div>
          </div>
        ) : null}
      </Drawer>

      <Modal
        open={newPolicyOpen}
        onClose={() => setNewPolicyOpen(false)}
        title="New asset interception policy"
        description="Define what asset types are scanned, the condition that matches, and what happens on a match."
        eyebrow="Asset Interception"
        size="lg"
        footer={
          <>
            <Button variant="secondary" onClick={() => setNewPolicyOpen(false)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              icon={Plus}
              disabled={!newPolicyDraft.name.trim() || !newPolicyDraft.condition.trim()}
              onClick={createPolicy}
            >
              Create policy
            </Button>
          </>
        }
      >
        {renderPolicyFields(newPolicyDraft, (patch) =>
          setNewPolicyDraft((prev) => ({ ...prev, ...patch })),
        )}
      </Modal>
    </div>
  );
};

/* ═══════════════════════════════════════════════════════════════════════════
   APPROVAL RECORDS
   ═══════════════════════════════════════════════════════════════════════════ */

const APPROVAL_STATUS_ORDER: ApprovalStatus[] = ['pending', 'approved', 'denied'];
const APPROVAL_STATUS_LABEL: Record<ApprovalStatus, string> = {
  pending: 'Pending',
  approved: 'Approved',
  denied: 'Denied',
};
const APPROVAL_STATUS_TONE: Record<ApprovalStatus, BadgeTone> = {
  pending: 'warning',
  approved: 'success',
  denied: 'danger',
};
const APPROVAL_RISK_TONE: Record<Priority, BadgeTone> = {
  high: 'danger',
  medium: 'warning',
  low: 'neutral',
};
const APPROVAL_RISK_LABEL: Record<Priority, string> = {
  high: 'High risk',
  medium: 'Medium risk',
  low: 'Low risk',
};

export const ApprovalRecordsView: React.FC = () => {
  const toast = useToast();
  const [agents] = useStoredState<AgentConfig[]>(STORAGE_KEYS.agents, SEED_AGENTS);
  const [approvals, setApprovals] = useStoredState<ApprovalRecord[]>(
    STORAGE_KEYS.approvals,
    SEED_APPROVALS,
  );
  const [statusFilter, setStatusFilter] = useState<'all' | ApprovalStatus>('all');
  const [riskFilter, setRiskFilter] = useState<'all' | Priority>('all');
  const [query, setQuery] = useState('');
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const safeAgents = Array.isArray(agents) ? agents : SEED_AGENTS;
  const safeApprovals = Array.isArray(approvals) ? approvals : SEED_APPROVALS;

  const agentName = (agentId: string): string =>
    safeAgents.find((agent) => agent.id === agentId)?.name ?? titleCase(agentId);

  const stats = useMemo(() => {
    const pending = safeApprovals.filter((item) => item.status === 'pending');
    const approved = safeApprovals.filter((item) => item.status === 'approved').length;
    const denied = safeApprovals.filter((item) => item.status === 'denied').length;
    const highRiskPending = pending.filter((item) => item.risk === 'high').length;
    return { pending: pending.length, approved, denied, highRiskPending };
  }, [safeApprovals]);

  const statusCounts = useMemo(() => {
    const base: Record<string, number> = { all: safeApprovals.length };
    for (const status of APPROVAL_STATUS_ORDER) base[status] = 0;
    for (const item of safeApprovals) base[item.status] = (base[item.status] ?? 0) + 1;
    return base;
  }, [safeApprovals]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return safeApprovals.filter((item) => {
      if (statusFilter !== 'all' && item.status !== statusFilter) return false;
      if (riskFilter !== 'all' && item.risk !== riskFilter) return false;
      if (q) {
        const haystack = `${item.id} ${item.action} ${item.reason} ${item.conversationTitle} ${item.agentId} ${item.decidedBy ?? ''}`;
        if (!haystack.toLowerCase().includes(q)) return false;
      }
      return true;
    });
  }, [safeApprovals, statusFilter, riskFilter, query]);

  const selected = selectedId
    ? safeApprovals.find((item) => item.id === selectedId) ?? null
    : null;

  const statusChips = [
    { id: 'all', label: 'All', count: statusCounts.all },
    ...APPROVAL_STATUS_ORDER.map((status) => ({
      id: status,
      label: APPROVAL_STATUS_LABEL[status],
      count: statusCounts[status] ?? 0,
    })),
  ];

  const decide = (record: ApprovalRecord, status: Exclude<ApprovalStatus, 'pending'>) => {
    setApprovals((prev) =>
      (Array.isArray(prev) ? prev : SEED_APPROVALS).map((item) =>
        item.id === record.id
          ? {
              ...item,
              status,
              decidedAt: nowIso(),
              decidedBy: 'Local operator',
            }
          : item,
      ),
    );
    toast(
      status === 'approved'
        ? `Approved ${record.action} for ${agentName(record.agentId)}`
        : `Denied ${record.action} for ${agentName(record.agentId)}`,
      status === 'approved' ? 'success' : 'info',
    );
  };

  const reopen = (record: ApprovalRecord) => {
    setApprovals((prev) =>
      (Array.isArray(prev) ? prev : SEED_APPROVALS).map((item) =>
        item.id === record.id
          ? { ...item, status: 'pending' as const, decidedAt: undefined, decidedBy: undefined }
          : item,
      ),
    );
    toast(`${record.id} reopened for decision`, 'info');
  };

  const copyArgs = async (record: ApprovalRecord) => {
    const ok = await copyText(record.args);
    toast(ok ? 'Arguments copied' : 'Could not copy arguments', ok ? 'success' : 'error');
  };

  const exportApprovals = () => {
    const ok = downloadTextFile(
      'nexus-approval-records.json',
      JSON.stringify(filtered, null, 2),
      'application/json;charset=utf-8',
    );
    toast(
      ok ? `Exported ${filtered.length} approval records` : 'Export is unavailable in this browser',
      ok ? 'success' : 'error',
    );
  };

  const clearFilters = () => {
    setStatusFilter('all');
    setRiskFilter('all');
    setQuery('');
  };

  const filtersActive =
    statusFilter !== 'all' || riskFilter !== 'all' || query.trim().length > 0;

  return (
    <div className="aw-view">
      <ViewHeader
        eyebrow="System"
        title="Approval Records"
        description="Human-in-the-loop decisions for high-risk tool calls and external mutations. Approve or deny pending requests and review who decided what, and when."
        actions={
          <Button variant="secondary" icon={Download} onClick={exportApprovals}>
            Export JSON
          </Button>
        }
      />

      <div className="aw-stats-grid">
        <StatCard
          label="Pending decisions"
          value={formatNumber(stats.pending)}
          icon={ShieldAlert}
          hint="Blocked until an operator decides"
          deltaTone={stats.pending > 0 ? 'up' : 'neutral'}
        />
        <StatCard label="High-risk pending" value={formatNumber(stats.highRiskPending)} icon={AlertTriangle} hint="High risk awaiting review" />
        <StatCard label="Approved" value={formatNumber(stats.approved)} icon={CheckCircle2} hint="Released to execute" />
        <StatCard label="Denied" value={formatNumber(stats.denied)} icon={Ban} hint="Prevented from running" />
      </div>

      <div className="aw-card aw-toolbar-card">
        <div className="aw-toolbar">
          <FilterChips
            options={statusChips}
            value={statusFilter}
            onChange={(id) => setStatusFilter(id as 'all' | ApprovalStatus)}
            label="Filter approval records by status"
          />
          <div className="aw-toolbar-spacer" />
          <div className="aw-toolbar-group">
            <select
              className="aw-select"
              aria-label="Filter approval records by risk"
              value={riskFilter}
              onChange={(event) => setRiskFilter(event.target.value as 'all' | Priority)}
            >
              <option value="all">All risk levels</option>
              <option value="high">High risk</option>
              <option value="medium">Medium risk</option>
              <option value="low">Low risk</option>
            </select>
            <SearchField
              value={query}
              onChange={setQuery}
              placeholder="Search action, reason, conversation…"
              label="Search approval records"
              className="aw-search-compact"
            />
          </div>
        </div>
        {filtersActive ? (
          <div className="aw-filter-summary">
            <span>
              Showing <strong>{filtered.length}</strong> of {safeApprovals.length} records
            </span>
            <button type="button" className="aw-text-btn" onClick={clearFilters}>
              Clear filters
            </button>
          </div>
        ) : null}
      </div>

      {filtered.length === 0 ? (
        <EmptyBlock
          icon={UserCheck}
          title={safeApprovals.length === 0 ? 'No approval records' : 'No records match these filters'}
          body={
            safeApprovals.length === 0
              ? 'Requests that require human approval will be recorded here with their decision history.'
              : 'Try another status, risk level, or search term.'
          }
          action={
            safeApprovals.length === 0 ? undefined : (
              <Button variant="secondary" icon={RefreshCw} onClick={clearFilters}>
                Clear filters
              </Button>
            )
          }
        />
      ) : (
        <div className="aw-item-list">
          {filtered.map((record) => (
            <article className="aw-item-card aw-approval-card" key={record.id}>
              <button
                type="button"
                className="aw-item-main"
                onClick={() => setSelectedId(record.id)}
                aria-label={`Open approval ${record.action}`}
              >
                <span className="aw-item-topline">
                  <span className="aw-item-id">{record.id}</span>
                  <Badge tone={APPROVAL_STATUS_TONE[record.status]} dot>
                    {APPROVAL_STATUS_LABEL[record.status]}
                  </Badge>
                  <Badge tone={APPROVAL_RISK_TONE[record.risk]}>
                    {APPROVAL_RISK_LABEL[record.risk]}
                  </Badge>
                  <span className="aw-agent-inline">
                    <AgentMark agentId={record.agentId} agents={safeAgents} size="xs" />
                    {agentName(record.agentId)}
                  </span>
                </span>
                <span className="aw-item-title aw-mono">{record.action}</span>
                <span className="aw-item-desc">{record.reason}</span>
                <span className="aw-item-meta">
                  <span>{record.conversationTitle}</span>
                  <span className="aw-meta-dot" aria-hidden="true" />
                  <span>Requested {relativeTime(record.requestedAt)}</span>
                  {record.decidedAt ? (
                    <>
                      <span className="aw-meta-dot" aria-hidden="true" />
                      <span>
                        {APPROVAL_STATUS_LABEL[record.status]} {relativeTime(record.decidedAt)}
                      </span>
                    </>
                  ) : null}
                </span>
              </button>
              <div className="aw-item-side">
                {record.status === 'pending' ? (
                  <>
                    <Button
                      variant="primary"
                      size="sm"
                      icon={Check}
                      onClick={() => decide(record, 'approved')}
                    >
                      Approve
                    </Button>
                    <Button
                      variant="danger"
                      size="sm"
                      icon={Ban}
                      onClick={() => decide(record, 'denied')}
                    >
                      Deny
                    </Button>
                  </>
                ) : (
                  <Button
                    variant="secondary"
                    size="sm"
                    icon={RefreshCw}
                    onClick={() => reopen(record)}
                  >
                    Reopen
                  </Button>
                )}
                <IconButton
                  label={`Inspect approval ${record.id}`}
                  icon={Eye}
                  onClick={() => setSelectedId(record.id)}
                />
              </div>
            </article>
          ))}
        </div>
      )}

      <Drawer
        open={Boolean(selected)}
        onClose={() => setSelectedId(null)}
        eyebrow={selected ? `${selected.id} · requested by ${agentName(selected.agentId)}` : 'Approval'}
        title={selected ? selected.action : 'Approval record'}
        subtitle={selected ? `Requested ${formatFullDateTime(selected.requestedAt)}` : undefined}
        width="min(640px, 100vw)"
        footer={
          selected ? (
            selected.status === 'pending' ? (
              <>
                <Button variant="danger" icon={Ban} onClick={() => decide(selected, 'denied')}>
                  Deny request
                </Button>
                <Button variant="primary" icon={Check} onClick={() => decide(selected, 'approved')}>
                  Approve request
                </Button>
              </>
            ) : (
              <>
                <Button variant="secondary" icon={RefreshCw} onClick={() => reopen(selected)}>
                  Reopen for review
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
              <Badge tone={APPROVAL_STATUS_TONE[selected.status]} dot>
                {APPROVAL_STATUS_LABEL[selected.status]}
              </Badge>
              <Badge tone={APPROVAL_RISK_TONE[selected.risk]}>
                {APPROVAL_RISK_LABEL[selected.risk]}
              </Badge>
              <span className="aw-agent-inline">
                <AgentMark agentId={selected.agentId} agents={safeAgents} size="xs" />
                {agentName(selected.agentId)}
              </span>
            </div>

            <p className="aw-detail-text">{selected.reason}</p>

            {selected.status === 'pending' ? (
              <div className="aw-banner is-warning" role="status">
                <ShieldAlert size={15} aria-hidden="true" />
                <div>
                  <strong>Waiting for operator decision</strong>
                  <span>The requested action is paused and will not run until it is approved.</span>
                </div>
              </div>
            ) : selected.status === 'approved' ? (
              <div className="aw-banner is-success">
                <CheckCircle2 size={15} aria-hidden="true" />
                <div>
                  <strong>Approved by {selected.decidedBy ?? 'Local operator'}</strong>
                  <span>
                    {selected.decidedAt ? formatFullDateTime(selected.decidedAt) : 'Decision recorded'}
                  </span>
                </div>
              </div>
            ) : (
              <div className="aw-banner is-error">
                <Ban size={15} aria-hidden="true" />
                <div>
                  <strong>Denied by {selected.decidedBy ?? 'Local operator'}</strong>
                  <span>
                    {selected.decidedAt ? formatFullDateTime(selected.decidedAt) : 'Decision recorded'}
                  </span>
                </div>
              </div>
            )}

            <div className="aw-kv">
              <div className="aw-kv-row">
                <span className="aw-kv-key">Approval ID</span>
                <span className="aw-kv-val aw-mono">{selected.id}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Requested by</span>
                <span className="aw-kv-val">{agentName(selected.agentId)}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Conversation</span>
                <span className="aw-kv-val">{selected.conversationTitle}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Risk level</span>
                <span className="aw-kv-val">{APPROVAL_RISK_LABEL[selected.risk]}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Requested</span>
                <span className="aw-kv-val">{formatFullDateTime(selected.requestedAt)}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Decided</span>
                <span className="aw-kv-val">
                  {selected.decidedAt ? formatFullDateTime(selected.decidedAt) : 'Pending'}
                </span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Decided by</span>
                <span className="aw-kv-val">{selected.decidedBy ?? '—'}</span>
              </div>
            </div>

            <div>
              <div className="aw-section-head">
                <h3 className="aw-section-title">Requested arguments</h3>
                <button
                  type="button"
                  className="aw-text-btn"
                  onClick={() => void copyArgs(selected)}
                >
                  <Copy size={12} aria-hidden="true" /> Copy
                </button>
              </div>
              <pre className="aw-code">{selected.args}</pre>
            </div>
          </div>
        ) : null}
      </Drawer>
    </div>
  );
};

/* ═══════════════════════════════════════════════════════════════════════════
   SYSTEM SETTINGS
   ═══════════════════════════════════════════════════════════════════════════ */

const LANDING_VIEW_LABEL: Record<SystemSettings['landingView'], string> = {
  dashboard: 'Dashboard',
  chat: 'Chat',
};
const DENSITY_LABEL: Record<SystemSettings['density'], string> = {
  comfortable: 'Comfortable',
  compact: 'Compact',
};
const SANDBOX_LABEL: Record<SystemSettings['sandboxBackend'], string> = {
  docker: 'Docker sandbox',
  subprocess: 'Subprocess (host)',
};

export const SystemSettingsView: React.FC = () => {
  const toast = useToast();
  const [stored, setStored] = useStoredState<SystemSettings>(
    STORAGE_KEYS.systemSettings,
    DEFAULT_SYSTEM_SETTINGS,
  );
  const normalized = useMemo<SystemSettings>(
    () => ({ ...DEFAULT_SYSTEM_SETTINGS, ...(stored ?? {}) }),
    [stored],
  );
  const [draft, setDraft] = useState<SystemSettings>(() => ({ ...normalized }));

  useEffect(() => {
    setDraft({ ...normalized });
  }, [normalized]);

  const dirty = JSON.stringify(draft) !== JSON.stringify(normalized);

  const patch = (values: Partial<SystemSettings>) =>
    setDraft((prev) => ({ ...prev, ...values }));

  const saveSettings = () => {
    const next: SystemSettings = {
      ...draft,
      workspaceName: draft.workspaceName.trim() || 'Local workspace',
    };
    setStored(next);
    setDraft(next);
    toast('System settings saved', 'success');
  };

  const discardChanges = () => {
    setDraft({ ...normalized });
    toast('Unsaved changes discarded', 'info');
  };

  const resetDefaults = () => {
    const defaults = { ...DEFAULT_SYSTEM_SETTINGS };
    setStored(defaults);
    setDraft(defaults);
    toast('System settings reset to defaults', 'info');
  };

  const exportSettings = () => {
    const ok = downloadTextFile(
      'nexus-system-settings.json',
      JSON.stringify({ saved: normalized, draft }, null, 2),
      'application/json;charset=utf-8',
    );
    toast(
      ok ? 'System settings exported' : 'Export is unavailable in this browser',
      ok ? 'success' : 'error',
    );
  };

  const summaryRows: Array<{ label: string; value: string }> = [
    { label: 'Workspace name', value: draft.workspaceName.trim() || 'Local workspace' },
    { label: 'Landing view', value: LANDING_VIEW_LABEL[draft.landingView] },
    { label: 'Interface density', value: DENSITY_LABEL[draft.density] },
    { label: 'Reduced motion', value: draft.reduceMotion ? 'On' : 'Off' },
    { label: 'Stream responses', value: draft.streamResponses ? 'On' : 'Off' },
    { label: 'Sandbox backend', value: SANDBOX_LABEL[draft.sandboxBackend] },
    { label: 'Max reasoning steps', value: `${draft.maxSteps} steps` },
    { label: 'High-risk approvals', value: draft.requireApprovalHighRisk ? 'Required' : 'Not required' },
    { label: 'Auto-deny window', value: `${draft.autoDenyMinutes} minutes` },
    { label: 'Audit retention', value: `${draft.auditRetentionDays} days` },
    { label: 'Daily token budget', value: `${formatNumber(draft.dailyTokenBudget)} tokens` },
  ];

  return (
    <div className="aw-view">
      <ViewHeader
        eyebrow="System"
        title="System Settings"
        description="Workspace-wide defaults for interface density, streaming, sandbox isolation, approvals, and retention. Stored locally in this browser."
        actions={
          <>
            <Button variant="secondary" icon={Download} onClick={exportSettings}>
              Export JSON
            </Button>
            <Button
              variant="primary"
              icon={Save}
              disabled={!dirty}
              onClick={saveSettings}
            >
              Save changes
            </Button>
          </>
        }
      />

      <div className="aw-stats-grid">
        <StatCard
          label="Workspace"
          value={draft.workspaceName.trim() || 'Local workspace'}
          icon={Settings2}
          hint={`${formatNumber(draft.dailyTokenBudget)} tokens / day`}
        />
        <StatCard
          label="Default landing"
          value={LANDING_VIEW_LABEL[draft.landingView]}
          icon={Sparkles}
          hint="Where the workspace opens"
        />
        <StatCard
          label="Sandbox backend"
          value={draft.sandboxBackend === 'docker' ? 'Docker' : 'Subprocess'}
          icon={Terminal}
          hint={`${draft.maxSteps} max reasoning steps`}
        />
        <StatCard
          label="Configuration"
          value={dirty ? 'Unsaved' : 'Saved'}
          icon={dirty ? CircleAlert : CheckCircle2}
          hint={dirty ? 'Changes pending until saved' : 'Matches stored settings'}
          deltaTone={dirty ? 'up' : 'neutral'}
        />
      </div>

      {dirty ? (
        <div className="aw-banner is-warning aw-settings-unsaved" role="status">
          <CircleAlert size={16} aria-hidden="true" />
          <div>
            <strong>You have unsaved changes</strong>
            <span>Save changes to apply these defaults across the workspace.</span>
          </div>
          <div className="aw-banner-actions">
            <Button variant="secondary" size="sm" onClick={discardChanges}>
              Discard
            </Button>
            <Button variant="primary" size="sm" icon={Save} onClick={saveSettings}>
              Save changes
            </Button>
          </div>
        </div>
      ) : null}

      <div className="aw-grid-2 aw-settings-layout">
        <div className="aw-settings-col">
          <section className="aw-card aw-settings-card">
            <div className="aw-card-head">
              <div>
                <h2 className="aw-card-title">Workspace &amp; interface</h2>
                <p className="aw-card-desc">
                  Naming, landing view, and presentation defaults for this workspace.
                </p>
              </div>
              <Badge tone="outline">
                <Globe size={11} aria-hidden="true" /> Local browser
              </Badge>
            </div>

            <div className="aw-form-grid aw-form-pad">
              <FormField label="Workspace name">
                <input
                  className="aw-input"
                  value={draft.workspaceName}
                  onChange={(event) => patch({ workspaceName: event.target.value })}
                  placeholder="Local workspace"
                />
              </FormField>
              <div className="aw-detail-grid">
                <FormField label="Landing view" hint="The view opened when entering the dashboard.">
                  <select
                    className="aw-select"
                    value={draft.landingView}
                    onChange={(event) =>
                      patch({ landingView: event.target.value as SystemSettings['landingView'] })
                    }
                  >
                    <option value="dashboard">Dashboard</option>
                    <option value="chat">Chat</option>
                  </select>
                </FormField>
                <FormField label="Interface density">
                  <select
                    className="aw-select"
                    value={draft.density}
                    onChange={(event) =>
                      patch({ density: event.target.value as SystemSettings['density'] })
                    }
                  >
                    <option value="comfortable">Comfortable</option>
                    <option value="compact">Compact</option>
                  </select>
                </FormField>
              </div>
            </div>

            <div className="aw-settings-list">
              <SettingRow
                title="Stream responses"
                description="Render assistant messages incrementally as tokens arrive."
              >
                <Toggle
                  checked={draft.streamResponses}
                  onChange={(next) => patch({ streamResponses: next })}
                  label="Stream responses"
                />
              </SettingRow>
              <SettingRow
                title="Reduce motion"
                description="Keep transitions and animations minimal across the workspace."
              >
                <Toggle
                  checked={draft.reduceMotion}
                  onChange={(next) => patch({ reduceMotion: next })}
                  label="Reduce motion"
                />
              </SettingRow>
            </div>
          </section>

          <section className="aw-card aw-settings-card">
            <div className="aw-card-head">
              <div>
                <h2 className="aw-card-title">Runtime &amp; safety</h2>
                <p className="aw-card-desc">
                  Tool execution isolation, reasoning limits, approvals, and retention.
                </p>
              </div>
              <Badge tone={draft.sandboxBackend === 'docker' ? 'success' : 'warning'} dot>
                {draft.sandboxBackend === 'docker' ? 'Isolated' : 'Host execution'}
              </Badge>
            </div>

            <div className="aw-form-grid aw-form-pad">
              <FormField
                label="Sandbox backend"
                hint="Docker runs generated code in isolated containers; subprocess executes on the host for local development only."
              >
                <select
                  className="aw-select"
                  value={draft.sandboxBackend}
                  onChange={(event) =>
                    patch({
                      sandboxBackend: event.target.value as SystemSettings['sandboxBackend'],
                    })
                  }
                >
                  <option value="docker">Docker sandbox</option>
                  <option value="subprocess">Subprocess (host)</option>
                </select>
              </FormField>

              <div className="aw-detail-grid">
                <FormField label="Max reasoning steps" hint="1 to 60 tool-use turns.">
                  <input
                    type="number"
                    className="aw-input"
                    min={1}
                    max={60}
                    step={1}
                    value={draft.maxSteps}
                    onChange={(event) =>
                      patch({
                        maxSteps: Math.round(
                          clampNumber(event.target.value, draft.maxSteps, 1, 60),
                        ),
                      })
                    }
                  />
                </FormField>
                <FormField label="Daily token budget" hint="0 or more; enforced per agent day.">
                  <input
                    type="number"
                    className="aw-input"
                    min={0}
                    max={5000000}
                    step={5000}
                    value={draft.dailyTokenBudget}
                    onChange={(event) =>
                      patch({
                        dailyTokenBudget: Math.round(
                          clampNumber(event.target.value, draft.dailyTokenBudget, 0, 5000000),
                        ),
                      })
                    }
                  />
                </FormField>
              </div>

              <div className="aw-detail-grid">
                <FormField label="Auto-deny after (minutes)" hint="Pending approvals expire after this window.">
                  <input
                    type="number"
                    className="aw-input"
                    min={1}
                    max={1440}
                    step={5}
                    value={draft.autoDenyMinutes}
                    onChange={(event) =>
                      patch({
                        autoDenyMinutes: Math.round(
                          clampNumber(event.target.value, draft.autoDenyMinutes, 1, 1440),
                        ),
                      })
                    }
                  />
                </FormField>
                <FormField label="Audit retention (days)" hint="How long approval and audit records are kept.">
                  <input
                    type="number"
                    className="aw-input"
                    min={1}
                    max={3650}
                    step={1}
                    value={draft.auditRetentionDays}
                    onChange={(event) =>
                      patch({
                        auditRetentionDays: Math.round(
                          clampNumber(event.target.value, draft.auditRetentionDays, 1, 3650),
                        ),
                      })
                    }
                  />
                </FormField>
              </div>
            </div>

            <div className="aw-settings-list">
              <SettingRow
                title="Require approval for high-risk tools"
                description="Hold shell, write, and external mutation tools until an operator approves them."
              >
                <Toggle
                  checked={draft.requireApprovalHighRisk}
                  onChange={(next) => patch({ requireApprovalHighRisk: next })}
                  label="Require approval for high-risk tools"
                />
              </SettingRow>
            </div>
          </section>
        </div>

        <div className="aw-settings-col">
          <section className="aw-card aw-settings-card">
            <div className="aw-card-head">
              <div>
                <h2 className="aw-card-title">Effective configuration</h2>
                <p className="aw-card-desc">
                  A preview of the settings as they will apply after saving.
                </p>
              </div>
              <Badge tone={dirty ? 'warning' : 'success'} dot>
                {dirty ? 'Unsaved draft' : 'Saved'}
              </Badge>
            </div>
            <div className="aw-kv">
              {summaryRows.map((row) => (
                <div className="aw-kv-row" key={row.label}>
                  <span className="aw-kv-key">{row.label}</span>
                  <span className="aw-kv-val">{row.value}</span>
                </div>
              ))}
            </div>
          </section>

          <section className="aw-card aw-settings-card">
            <div className="aw-card-head">
              <div>
                <h2 className="aw-card-title">Data &amp; maintenance</h2>
                <p className="aw-card-desc">
                  Settings live under <code className="aw-mono">nexus_aw_system_settings</code> in
                  this browser. Export a copy or reset to the workspace defaults.
                </p>
              </div>
              <Badge tone="outline">Local storage</Badge>
            </div>

            <div className="aw-settings-list">
              <SettingRow
                title="Export settings"
                description="Download the saved and draft configuration as JSON."
              >
                <Button variant="secondary" size="sm" icon={Download} onClick={exportSettings}>
                  Export
                </Button>
              </SettingRow>
              <SettingRow
                title="Discard unsaved changes"
                description="Revert the draft to the last saved configuration."
              >
                <Button
                  variant="secondary"
                  size="sm"
                  icon={RotateCw}
                  disabled={!dirty}
                  onClick={discardChanges}
                >
                  Discard
                </Button>
              </SettingRow>
              <SettingRow
                title="Reset to defaults"
                description="Restore workspace name, landing view, sandbox, approval, and retention defaults."
              >
                <Button variant="danger" size="sm" icon={RefreshCw} onClick={resetDefaults}>
                  Reset defaults
                </Button>
              </SettingRow>
            </div>
          </section>

          <div className="aw-settings-foot">
            <span className="aw-muted">
              Saved settings apply immediately to new conversations and dashboard sessions.
            </span>
            <Button variant="primary" icon={Save} disabled={!dirty} onClick={saveSettings}>
              Save changes
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
};

export default LlmView;

