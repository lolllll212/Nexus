/**
 * Enterprise API service — talks to the NEXUS backend that actually exists.
 *
 * ---------------------------------------------------------------------------
 * Why this file was rewritten
 * ---------------------------------------------------------------------------
 * The enterprise UI was originally written against a JWT auth server:
 *   /auth/login, /auth/register, /auth/mfa/verify, /users/me,
 *   /organizations, /organizations/{id}/projects, /conversations,
 *   /memory/search, /admin/stats, /admin/users, /admin/audit ...
 *
 * None of those routes exist. NEXUS authenticates with a static API key
 * (`NEXUS_API_KEYS`, e.g. {"sk-local-dev": {...}}), every resource is
 * tenant-scoped from that key, and the real routes live at:
 *
 *   projects       POST/GET/PATCH/DELETE /api/projects
 *   conversations  GET/POST/PATCH/DELETE /api/history/sessions
 *   memory         GET /v1/memory/search, GET /v1/memory/concepts
 *   tools          GET /v1/tools, POST /v1/tools/execute
 *   usage          GET /v1/costs
 *   health         GET /v1/system/health
 *
 * The old client also ran a 401 -> refresh -> hard-redirect interceptor. With
 * no `/auth/refresh` route that fired on the login request itself, reloaded the
 * page, and made the "Invalid credentials" message unreachable. Auth errors are
 * now surfaced to the caller instead of yanking the window.
 *
 * Method names are kept stable so pages did not have to be rewritten around a
 * different SDK; only the transport underneath changed.
 */

import axios, { AxiosError, AxiosInstance, AxiosRequestConfig } from 'axios';

/** Base is empty: routes are absolute so `/api/...` and `/v1/...` both work. */
const API_BASE = '';
/** Exported for the Settings diagnostics panel — shows where requests go. */
export const API_ORIGIN = `${typeof window === 'undefined' ? '' : window.location.origin}${API_BASE}`;

const API_KEY_STORAGE = 'nexus_api_key';
/** The backend accepts `Authorization: Bearer <key>` and `X-API-Key: <key>`. */
const LEGACY_TOKEN_STORAGE = 'access_token';
const DEFAULT_API_KEY = import.meta.env.DEV ? 'sk-local-dev' : '';

/** Raised for any non-2xx response so callers can render the real reason. */
export class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

function readEnvKey(): string | undefined {
  const env = import.meta.env as Record<string, string | undefined>;
  return env.VITE_NEXUS_API_KEY;
}

export function getApiKey(): string {
  try {
    return (
      localStorage.getItem(API_KEY_STORAGE) ||
      localStorage.getItem(LEGACY_TOKEN_STORAGE) ||
      readEnvKey() ||
      DEFAULT_API_KEY
    );
  } catch {
    return readEnvKey() || DEFAULT_API_KEY;
  }
}

export function setApiKey(key: string): void {
  const trimmed = key.trim();
  if (!trimmed) return;
  try {
    localStorage.setItem(API_KEY_STORAGE, trimmed);
    // Mirrored so anything still reading the old token slot keeps working.
    localStorage.setItem(LEGACY_TOKEN_STORAGE, trimmed);
  } catch {
    /* storage can be unavailable in hardened browser contexts */
  }
  api.reloadAuth();
}

export function clearApiKey(): void {
  try {
    localStorage.removeItem(API_KEY_STORAGE);
    localStorage.removeItem(LEGACY_TOKEN_STORAGE);
  } catch {
    /* ignore */
  }
}

// ---------------------------------------------------------------------------
// Wire types (exactly what the backend returns)
// ---------------------------------------------------------------------------

interface RawProject {
  project_id: string;
  name: string;
  tenant_id: string;
  file_index: Record<string, string>;
  created_at: string;
  updated_at: string;
  metadata: Record<string, string>;
}

interface RawSession {
  id: string;
  title?: string;
  model?: string | null;
  created_at: string;
  updated_at: string;
  message_count?: number;
  preview?: string;
  messages?: RawMessage[];
}

interface RawMessage {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  timestamp?: string;
  model?: string;
}

interface RawMemory {
  id: string;
  content: string;
  memory_type: string;
  access_count?: number;
}

/** Knowledge-graph concept. Real nodes, not memories: the Memory page shows
 *  them in a separate column rather than pretending they are search hits. */
export interface Concept {
  id: string;
  label: string;
  concept_type: string;
  strength: number;
  access_count: number;
}

interface RawTool {
  id: string;
  name: string;
  description: string;
  status: string;
  use_count: number;
  success_rate: number;
  is_self_generated: boolean;
  requires_approval: boolean;
  category: string;
  tags?: string[];
  input_schema?: Record<string, unknown>;
}

interface RawCosts {
  tenant_id: string;
  requests: number;
  prompt_tokens: number;
  completion_tokens: number;
  cached_tokens: number;
  total_tokens: number;
  cost_usd: number;
  by_model: Record<string, { requests: number; total_tokens: number; cost_usd: number }>;
}

// Dashboard state + live platform catalog wire types.

export interface DashboardIdentity {
  user_id: string;
  tenant_id: string;
  role: string;
  display_name: string;
}

export interface DashboardStateResponse {
  sections: Record<string, unknown>;
  updated_at: string | null;
  tenant_id: string;
  user_id: string;
}

export interface DashboardWorkspaceTrafficPoint {
  label: string;
  requests: number;
  blocked: number;
}

export interface DashboardWorkspaceTrafficSummary {
  requests: number;
  blocked: number;
  errorRate: number;
  avgLatencyMs: number;
}

export type DashboardWorkspaceTrafficRange = '1h' | '6h' | '24h' | '7d';

export interface DashboardWorkspaceTraffic {
  series: Record<DashboardWorkspaceTrafficRange, DashboardWorkspaceTrafficPoint[]>;
  summaries: Record<DashboardWorkspaceTrafficRange, DashboardWorkspaceTrafficSummary>;
}

/** Live view collections returned by `GET /api/dashboard/workspace`. */
export interface DashboardWorkspaceCollections {
  generated_at: string;
  identity: DashboardIdentity;
  tasks: unknown[];
  findings: unknown[];
  traffic: DashboardWorkspaceTraffic;
  tool_executions: unknown[];
  llm_recordings: unknown[];
  logs: unknown[];
  approvals: unknown[];
  notifications: unknown[];
}

export interface DashboardOverview {
  generated_at: string;
  identity: DashboardIdentity;
  health: { status: string; tools_loaded: number };
  tools: { count: number };
  mcp: { tools: number; resources: number };
  skills: { count: number };
  models: {
    count: number;
    active_model: string;
    provider_status: string;
    has_api_key: boolean;
    default_effort: string;
  };
  projects: { count: number };
  conversations: { count: number };
  memory: { memories: number | null; concepts: number | null };
  costs: {
    tenant_id: string;
    requests: number;
    prompt_tokens: number;
    completion_tokens: number;
    total_tokens: number;
    priced_requests?: number;
    unpriced_requests?: number;
    cost_usd: number;
  };
  limits: {
    default_section_bytes: number;
    conversations_section_bytes: number;
    total_bytes: number;
  };
}

export interface DreamCompressionSummary {
  episodes_processed?: number;
  semantic_fragments_created?: number;
  raw_transcripts_stored?: number;
}

export interface DreamPruningSummary {
  vectors_pruned?: number;
  synapses_pruned?: number;
}

export interface DreamSimulationSummary {
  problems_identified?: number;
  problems?: number;
  solutions_tested?: number;
  solutions_verified?: unknown[];
  verified_solutions?: number;
  deployments_ready?: number;
}

export interface DreamConsolidationSummary {
  clusters_identified?: unknown[];
  clusters?: number;
  connections_strengthened?: number;
  emotionally_charged?: number;
}

/** One completed (or running) dream cycle from `/v1/system/dreams`. */
export interface DreamRunEntry {
  session_id: string;
  tenant_id: string;
  duration_seconds: number;
  recall_probes: number;
  recall_delta: number | null;
  status?: string;
  started_at?: string | null;
  completed_at?: string | null;
  recall_hit_rate_before?: number | null;
  recall_hit_rate_after?: number | null;
  compression?: DreamCompressionSummary | null;
  pruning?: DreamPruningSummary | null;
  simulation?: DreamSimulationSummary | null;
  consolidation?: DreamConsolidationSummary | null;
  summary?: string | null;
}

export interface DreamTriggerResponse extends DreamRunEntry {
  triggered: boolean;
  next_dream_at: string;
}

export interface SelfHealDiagnostic {
  tool_id: string;
  name: string;
  outcome: string;
  reason?: string;
  success_rate?: number;
  use_count?: number;
  self_generated?: boolean;
  replacement_id?: string | null;
}

/** Structured report from `POST /v1/system/self-heal`. */
export interface SelfHealRunReport {
  status: string;
  message: string;
  run_id?: string;
  tenant_id?: string;
  checked?: number;
  threshold?: number;
  regenerated?: string[];
  healthy?: string[];
  blocked?: string[];
  failed?: string[];
  denied_reason?: string;
  started_at?: string | null;
  completed_at?: string | null;
  duration_seconds?: number;
  diagnostics?: SelfHealDiagnostic[];
}

export interface DashboardAutonomyTool {
  id: string;
  name: string;
  description: string;
  status: string;
  is_self_generated: boolean;
  use_count: number;
  success_rate: number;
  healthy: boolean;
}

export interface DashboardAutonomyDream {
  schedule: {
    enabled: boolean;
    interval: string;
    hour_utc: number;
    next_dream_at: string;
  };
  last_run: DreamRunEntry | null;
  history: DreamRunEntry[];
  total_runs: number;
  latest_recall_delta: number | null;
}

export interface DashboardAutonomySelfHeal {
  action: string;
  failure_threshold: number;
  tenant_id: string;
  last_run: SelfHealRunReport | null;
  history: SelfHealRunReport[];
  total_runs: number;
  tools: DashboardAutonomyTool[];
  tools_checked: number;
  degraded_tools: number;
}

/** Live autonomy snapshot from `GET /api/dashboard/autonomy`. */
export interface DashboardAutonomy {
  generated_at: string;
  identity: DashboardIdentity;
  dream: DashboardAutonomyDream;
  self_heal: DashboardAutonomySelfHeal;
}

export interface ModelCatalogEntry {
  id: string;
  name?: string;
  provider?: string;
  description?: string;
  tags?: string[];
  context_window?: number | null;
  speed?: string;
  best_for?: string;
  capabilities?: string[];
  source?: string;
  is_active?: boolean;
}

export interface ModelCatalogResponse {
  models: ModelCatalogEntry[];
  active_model?: string | null;
  default_model?: string;
  provider_status?: string;
  has_api_key?: boolean;
  capability_labels?: Record<string, string>;
  execution?: Record<string, unknown>;
}

export interface LlmModelsResponse {
  active: { provider?: string; model?: string };
  local: { models: string[]; reachable: boolean };
  nim: {
    models: ModelCatalogEntry[];
    has_api_key: boolean;
    active_model?: string | null;
  };
}

export interface McpToolInfo {
  name: string;
  description?: string;
  category?: string;
  parameters?: Record<string, unknown>;
  required?: string[];
}

export interface McpResourceInfo {
  name: string;
  uri: string;
  description?: string;
  mimeType?: string;
}

export interface AgentSkillInfo {
  id?: string;
  name: string;
  description?: string;
  inputSchema?: Record<string, unknown> | null;
  [key: string]: unknown;
}

export interface ChatStreamEvent {
  type: string;
  content?: string;
  token?: string;
  delta?: string;
  tool_id?: string;
  tool_name?: string;
  params?: Record<string, unknown>;
  [key: string]: unknown;
}

// ---------------------------------------------------------------------------
// View types (what the pages consume)
// ---------------------------------------------------------------------------

export interface User {
  id: string;
  email: string;
  username: string;
  full_name?: string;
  avatar_url?: string;
  is_active: boolean;
  is_verified: boolean;
  mfa_enabled: boolean;
  created_at: string;
  last_login_at?: string;
  is_admin: boolean;
}

export interface Organization {
  id: string;
  name: string;
  slug: string;
  description?: string;
  plan: string;
  settings: Record<string, unknown>;
  created_at: string;
  is_active: boolean;
}

export interface Project {
  id: string;
  name: string;
  description?: string;
  visibility: string;
  owner_id: string;
  tenant_id: string;
  created_at: string;
  updated_at: string;
  /** Real: number of files stored on the project. */
  file_count: number;
  /** Not tracked by the backend; kept for layout compatibility. */
  conversation_count: number;
  member_count: number;
}

export interface Conversation {
  id: string;
  title: string;
  visibility: string;
  owner_id: string;
  model?: string;
  message_count: number;
  created_at: string;
  updated_at: string;
  last_message?: string;
}

export interface Message {
  id: string;
  conversation_id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  metadata?: Record<string, unknown>;
  created_at: string;
}

export type MemoryType = 'conversation' | 'insight' | 'fact' | 'code' | 'decision';

export interface MemoryItem {
  id: string;
  type: MemoryType;
  title: string;
  content: string;
  summary?: string;
  tags: string[];
  relevance_score?: number;
  created_at: string;
  updated_at: string;
  metadata: Record<string, unknown>;
}

export interface MemorySearchResult {
  items: MemoryItem[];
  total: number;
  query: string;
  took_ms: number;
}

export interface MemoryStats {
  total_items: number;
  by_type: Record<string, number>;
  total_concepts: number;
  /** Sessions that fed memory; the backend does not track this separately. */
  total_conversations: number;
  storage_used_mb: number;
}

export interface Tool {
  id: string;
  name: string;
  description: string;
  category: string;
  tags: string[];
  version: string;
  author: string;
  downloads: number;
  rating: number;
  installed: boolean;
  approved: boolean;
  requires_approval: boolean;
  is_self_generated: boolean;
  use_count: number;
  success_rate: number;
  status: string;
  input_schema?: Record<string, unknown>;
}

export interface HistoryMessageInput {
  id?: string;
  role: string;
  content: string;
  timestamp?: string;
  model?: string;
  tools_used?: string[];
}

export interface ChatRequest {
  message: string;
  model?: string;
  session_id?: string;
  temperature?: number;
  max_tokens?: number;
}

/* ── Developer workbench (GET/POST /v1/dev/*) ─────────────────────────────── */

export interface DeveloperSandboxStatus {
  active_backend: string;
  configured_backend: string;
  fast_available: boolean;
  binary_path: string;
  workers: number;
}

export interface DeveloperNativeHelperStatus {
  available: boolean;
  path: string | null;
  version: string;
  parallelism: number;
  unlimited: boolean;
  error?: string;
}

export interface DeveloperStatus {
  status: string;
  workspace_root: string;
  sandbox: DeveloperSandboxStatus;
  native_helper: DeveloperNativeHelperStatus;
  unlimited_enabled: boolean;
}

export interface DeveloperEntry {
  name: string;
  path: string;
  type: 'file' | 'dir' | 'other' | string;
  size: number;
  extension: string;
  is_symlink: boolean;
  modified_at: string;
}

export interface DeveloperDirectoryListing {
  path: string;
  entries: DeveloperEntry[];
  total_entries?: number;
  returned_entries?: number;
  files?: number;
  directories?: number;
  truncated?: boolean;
}

export interface DeveloperFileContent {
  path: string;
  content: string;
  size_bytes?: number;
  total_lines?: number;
  truncated?: boolean;
  encoding?: string;
  modified_at?: string;
  mode?: string;
  line_range?: [number, number];
  error?: string;
}

export interface DeveloperSearchMatch {
  file: string;
  line: number;
  text: string;
}

export interface DeveloperSearchResult {
  matches: DeveloperSearchMatch[];
  files_scanned?: number;
  truncated?: boolean;
}

export interface DeveloperMutationResult {
  path?: string;
  bytes_written?: number;
  bytes?: number;
  created?: boolean;
  existed?: boolean;
  deleted?: boolean;
  moved?: boolean;
  source?: string;
  destination?: string;
  diff?: string;
  error?: string;
  approval_required?: boolean;
  [key: string]: unknown;
}

export interface DeveloperRunResult {
  output?: string;
  stdout?: string;
  stderr?: string;
  error?: string;
  returncode?: number;
  duration_ms?: number;
  timed_out?: boolean;
  truncated?: boolean;
  approval_required?: boolean;
  [key: string]: unknown;
}

export interface ToolApprovalInfo {
  tool_id: string;
  action: string;
  approved: boolean;
}

// ---------------------------------------------------------------------------
// Mappers
// ---------------------------------------------------------------------------

const LOCAL_USER_ID = 'local';

function toProject(raw: RawProject): Project {
  return {
    id: raw.project_id,
    name: raw.name,
    description: raw.metadata?.description || '',
    visibility: raw.metadata?.visibility || 'private',
    owner_id: raw.metadata?.owner_id || LOCAL_USER_ID,
    tenant_id: raw.tenant_id,
    created_at: raw.created_at,
    updated_at: raw.updated_at,
    file_count: Object.keys(raw.file_index || {}).length,
    conversation_count: 0,
    member_count: 1,
  };
}

function toConversation(raw: RawSession): Conversation {
  return {
    id: raw.id,
    title: raw.title || 'Untitled conversation',
    visibility: 'private',
    owner_id: LOCAL_USER_ID,
    model: raw.model || undefined,
    message_count: raw.message_count ?? raw.messages?.length ?? 0,
    created_at: raw.created_at,
    updated_at: raw.updated_at,
    last_message: raw.preview || '',
  };
}

function toMessage(raw: RawMessage, conversationId: string): Message {
  return {
    id: raw.id,
    conversation_id: conversationId,
    role: raw.role,
    content: raw.content,
    created_at: raw.timestamp || new Date().toISOString(),
  };
}

const KNOWN_MEMORY_TYPES: MemoryType[] = ['conversation', 'insight', 'fact', 'code', 'decision'];

function toMemoryType(raw: string): MemoryType {
  const candidate = (raw || '').toLowerCase() as MemoryType;
  return KNOWN_MEMORY_TYPES.includes(candidate) ? candidate : 'fact';
}

function toMemory(raw: RawMemory): MemoryItem {
  const firstLine = raw.content.split('\n').find((line) => line.trim()) || 'Memory';
  return {
    id: raw.id,
    type: toMemoryType(raw.memory_type),
    title: firstLine.slice(0, 80),
    content: raw.content,
    tags: [],
    relevance_score: raw.access_count ? Math.min(1, raw.access_count / 10) : undefined,
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
    metadata: { access_count: raw.access_count ?? 0 },
  };
}

function toTool(raw: RawTool): Tool {
  return {
    id: raw.id,
    name: raw.name,
    description: raw.description || '',
    category: raw.category || 'general',
    tags: raw.tags && raw.tags.length > 0 ? raw.tags : [raw.category].filter(Boolean),
    version: '1.0.0',
    author: raw.is_self_generated ? 'NEXUS (self-generated)' : 'NEXUS core',
    downloads: raw.use_count ?? 0,
    rating: raw.success_rate ?? 0,
    installed: raw.status === 'ready' || raw.status === 'active',
    approved: !raw.requires_approval,
    requires_approval: Boolean(raw.requires_approval),
    is_self_generated: Boolean(raw.is_self_generated),
    use_count: raw.use_count ?? 0,
    success_rate: raw.success_rate ?? 0,
    status: raw.status,
    input_schema: raw.input_schema,
  };
}

function errorDetail(error: unknown): { status: number; detail: string } {
  const axiosError = error as AxiosError<{ detail?: unknown }>;
  if (axiosError?.isAxiosError) {
    const status = axiosError.response?.status ?? 0;
    const payload = axiosError.response?.data;
    let rawDetail: unknown;
    let detail = '';

    if (payload && typeof payload === 'object' && 'detail' in payload) {
      rawDetail = (payload as { detail: unknown }).detail;
      detail = typeof rawDetail === 'string' ? rawDetail : JSON.stringify(rawDetail);
    }
    if (!detail) detail = axiosError.message;

    // Approval-gated endpoints answer 403 with a structured detail object
    // naming the action to grant. Preserve it so the workbench can offer the
    // grant action instead of flattening it into the generic key message.
    const structuredApproval =
      rawDetail !== null &&
      typeof rawDetail === 'object' &&
      Boolean((rawDetail as { approval_required?: unknown }).approval_required);

    if (status === 0) {
      detail = `Cannot reach the NEXUS backend (${axiosError.message}). Is it running on port 8000?`;
    } else if (status === 401) {
      detail = 'The NEXUS API key was rejected. Set a key listed in NEXUS_API_KEYS.';
    } else if (status === 403 && !structuredApproval) {
      detail = 'This API key does not have access to that resource.';
    }
    return { status, detail };
  }

  return { status: 0, detail: error instanceof Error ? error.message : String(error) };
}

// ---------------------------------------------------------------------------
// Service
// ---------------------------------------------------------------------------

class ApiService {
  private client: AxiosInstance;
  private tenantId = 'default';

  constructor() {
    this.client = axios.create({
      baseURL: API_BASE,
      timeout: 30000,
      headers: { 'Content-Type': 'application/json' },
    });

    this.setupInterceptors();
  }

  /** Re-attach the current API key (called after the key is changed). */
  reloadAuth(): void {
    // Nothing to tear down with a static header; the request interceptor reads
    // the key on every call. Kept as an explicit hook for callers.
  }

  /** The tenant every scoped call belongs to, as reported by the backend. */
  getTenantId(): string {
    return this.tenantId;
  }

  private setupInterceptors() {
    this.client.interceptors.request.use((config) => {
      const key = getApiKey();
      if (key) {
        config.headers.set('Authorization', `Bearer ${key}`);
        config.headers.set('X-API-Key', key);
      }
      return config;
    });

    this.client.interceptors.response.use(
      (response) => response,
      (error) => {
        const { status, detail } = errorDetail(error);
        return Promise.reject(new ApiError(status, detail));
      }
    );
  }

  private async request<T>(config: AxiosRequestConfig): Promise<T> {
    const response = await this.client.request<T>(config);
    return response.data;
  }

  // â”€â”€ Health / identity â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

  /** Public liveness probe; works without a valid key. */
  async getHealth(): Promise<{ status: string; tools_loaded?: number }> {
    return this.request({ method: 'GET', url: '/v1/system/health', timeout: 8000 });
  }

  /**
   * There is no user directory: the API key *is* the identity. We return a
   * local-mode user, and use the call to prove the key is accepted.
   */
  async getCurrentUser(): Promise<User> {
    const health = await this.getHealth();
    if (health.status !== 'healthy') {
      throw new ApiError(503, `Backend reported status "${health.status}".`);
    }

    const projects = await this.getProjects();
    const tenant = projects.projects.find((p) => p.tenant_id)?.tenant_id;
    if (tenant) this.tenantId = tenant;

    return {
      id: LOCAL_USER_ID,
      email: 'local@nexus',
      username: LOCAL_USER_ID,
      full_name: 'Local operator',
      is_active: true,
      is_verified: true,
      mfa_enabled: false,
      created_at: new Date().toISOString(),
      is_admin: true,
    };
  }

  /** Single-tenant deployment: the only organization is the local workspace. */
  async getOrganizations(): Promise<Organization[]> {
    return [
      {
        id: this.tenantId,
        name: 'Local Workspace',
        slug: this.tenantId,
        description: 'Self-hosted NEXUS instance',
        plan: 'self-hosted',
        settings: {},
        created_at: new Date().toISOString(),
        is_active: true,
      },
    ];
  }

  async getOrganization(orgId: string): Promise<Organization> {
    const orgs = await this.getOrganizations();
    const found = orgs.find((o) => o.id === orgId);
    if (!found) throw new ApiError(404, `Organization ${orgId} not found.`);
    return found;
  }

  /** The API key replaces the password; kept so the login form still works. */
  async login(email: string, password: string, _orgId?: string) {
    void email;
    if (!password.trim()) throw new ApiError(400, 'Enter the NEXUS API key.');
    setApiKey(password);
    const user = await this.getCurrentUser();
    const [organization] = await this.getOrganizations();
    return { user, organization };
  }

  /** Registration is a server-side config concern, not a browser action. */
  async register(_data: unknown): Promise<never> {
    throw new ApiError(
      501,
      'Registration is disabled: this NEXUS instance is configured from NEXUS_API_KEYS on the server.'
    );
  }

  async logout(): Promise<void> {
    clearApiKey();
  }

  async verifyMfa(_userId?: string, _code?: string, _method?: string): Promise<never> {
    throw new ApiError(501, 'MFA is not offered by this deployment.');
  }

  async updateProfile(data: Partial<User>): Promise<User> {
    const user = await this.getCurrentUser();
    return { ...user, ...data };
  }

  // â”€â”€ Projects â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

  async getProjects(_orgId?: string): Promise<{ projects: Project[] }> {
    void _orgId; // tenant comes from the API key, not the URL
    const raw = await this.request<RawProject[]>({ method: 'GET', url: '/api/projects' });
    return { projects: (raw ?? []).map(toProject) };
  }

  async createProject(
    _orgId: string | undefined,
    data: { name: string; description?: string }
  ): Promise<Project> {
    const raw = await this.request<RawProject>({
      method: 'POST',
      url: '/api/projects',
      data: { name: data.name, metadata: data.description ? { description: data.description } : {} },
    });
    return toProject(raw);
  }

  async getProject(projectId: string): Promise<Project> {
    return toProject(
      await this.request<RawProject>({ method: 'GET', url: `/api/projects/${projectId}` })
    );
  }

  async updateProject(
    projectId: string,
    data: { name?: string; description?: string }
  ): Promise<Project> {
    const raw = await this.request<RawProject>({
      method: 'PATCH',
      url: `/api/projects/${projectId}`,
      data: {
        name: data.name,
        metadata: data.description !== undefined ? { description: data.description } : undefined,
      },
    });
    return toProject(raw);
  }

  async deleteProject(projectId: string): Promise<void> {
    await this.request({ method: 'DELETE', url: `/api/projects/${projectId}` });
  }

  // â”€â”€ Conversations (backed by the chat history store) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

  async getConversations(_projectId?: string): Promise<{ conversations: Conversation[] }> {
    void _projectId; // sessions are not project-scoped on the backend
    const raw = await this.request<{ sessions: RawSession[] }>({
      method: 'GET',
      url: '/api/history/sessions',
    });
    return { conversations: (raw.sessions ?? []).map(toConversation) };
  }

  async createConversation(data: {
    project_id?: string;
    title?: string;
    session_id?: string;
    model?: string;
    messages?: HistoryMessageInput[];
  }): Promise<Conversation> {
    const raw = await this.request<{ session: RawSession }>({
      method: 'POST',
      url: '/api/history/sessions',
      data: {
        title: data.title,
        session_id: data.session_id,
        model: data.model,
        messages: data.messages,
      },
    });
    return toConversation(raw.session);
  }

  async getConversation(convId: string): Promise<{ conversation: Conversation; messages: Message[] }> {
    const raw = await this.request<{ session: RawSession }>({
      method: 'GET',
      url: `/api/history/sessions/${convId}`,
    });
    return {
      conversation: toConversation(raw.session),
      messages: (raw.session.messages ?? []).map((m) => toMessage(m, convId)),
    };
  }

  async updateConversation(convId: string, data: { title?: string }): Promise<Conversation> {
    const raw = await this.request<{ session: RawSession }>({
      method: 'PATCH',
      url: `/api/history/sessions/${convId}`,
      data: { title: data.title },
    });
    return toConversation(raw.session);
  }

  async deleteConversation(convId: string): Promise<void> {
    await this.request({ method: 'DELETE', url: `/api/history/sessions/${convId}` });
  }

  async appendMessages(
    convId: string,
    messages: HistoryMessageInput[],
    title?: string
  ): Promise<Conversation> {
    const raw = await this.request<{ session: RawSession }>({
      method: 'POST',
      url: `/api/history/sessions/${convId}/messages`,
      data: { messages, title },
    });
    return toConversation(raw.session);
  }

  // â”€â”€ Chat â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

  async sendMessage(data: ChatRequest) {
    return this.request<Record<string, unknown>>({
      method: 'POST',
      url: '/v1/chat',
      data,
      timeout: 180000,
    });
  }

  /** SSE over fetch: axios cannot hand out a `ReadableStream` in the browser. */
  async streamMessage(
    data: ChatRequest,
    onChunk: (chunk: string) => void,
    signal?: AbortSignal
  ): Promise<void> {
    const response = await fetch('/v1/chat/stream', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'text/event-stream',
        Authorization: `Bearer ${getApiKey()}`,
        'X-API-Key': getApiKey(),
      },
      body: JSON.stringify({ ...data, stream: true }),
      signal,
    });

    if (!response.ok) {
      let detail = `Stream failed with ${response.status}`;
      try {
        const body = await response.json();
        if (body?.detail) detail = String(body.detail);
      } catch {
        /* non-JSON error body */
      }
      throw new ApiError(response.status, detail);
    }
    if (!response.body) throw new ApiError(0, 'Streaming is not supported by this browser.');

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      // Frames are separated by a blank line; a read can split mid-frame.
      let boundary = buffer.indexOf('\n\n');
      while (boundary !== -1) {
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        for (const line of frame.split('\n')) {
          if (!line.startsWith('data:')) continue;
          const payload = line.slice(5).trim();
          if (!payload || payload === '[DONE]') continue;
          try {
            const parsed = JSON.parse(payload);
            const token = parsed.token ?? parsed.delta ?? parsed.content;
            if (typeof token === 'string') onChunk(token);
          } catch {
            onChunk(payload);
          }
        }
        boundary = buffer.indexOf('\n\n');
      }
    }
  }

  /**
   * Typed SSE stream for the workspace chat: every server frame is parsed and
   * delivered as a `ChatStreamEvent` (`start`, `thought`, `tool_call`,
   * `observation`, `tool_end`, `answer`, `metadata`, `done`, `error`, …).
   */
  async streamChatEvents(
    data: ChatRequest,
    onEvent: (event: ChatStreamEvent) => void,
    signal?: AbortSignal
  ): Promise<void> {
    const response = await fetch('/v1/chat/stream', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'text/event-stream',
        Authorization: `Bearer ${getApiKey()}`,
        'X-API-Key': getApiKey(),
      },
      body: JSON.stringify({ ...data, stream: true }),
      signal,
    });

    if (!response.ok) {
      let detail = `Stream failed with ${response.status}`;
      try {
        const body = await response.json();
        if (body?.detail) detail = String(body.detail);
      } catch {
        /* non-JSON error body */
      }
      throw new ApiError(response.status, detail);
    }
    if (!response.body) throw new ApiError(0, 'Streaming is not supported by this browser.');

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let sawDone = false;

    const emitFrame = (frame: string) => {
      const dataLines: string[] = [];
      for (const line of frame.split(/\r?\n/)) {
        if (line.startsWith('data:')) dataLines.push(line.slice(5).trimStart());
      }
      if (dataLines.length === 0) return;
      const payload = dataLines.join('\n').trim();
      if (!payload) return;
      if (payload === '[DONE]') {
        if (!sawDone) {
          sawDone = true;
          onEvent({ type: 'done' });
        }
        return;
      }
      try {
        const parsed = JSON.parse(payload) as unknown;
        if (parsed && typeof parsed === 'object') {
          const record = parsed as Record<string, unknown>;
          if (typeof record.type === 'string') {
            if (record.type === 'done') sawDone = true;
            onEvent(record as ChatStreamEvent);
            return;
          }
          const token = record.token ?? record.delta ?? record.content;
          if (typeof token === 'string') {
            onEvent({ type: 'answer', content: token });
          }
          return;
        }
      } catch {
        /* non-JSON payload: pass through as answer text */
      }
      onEvent({ type: 'answer', content: payload });
    };

    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      for (;;) {
        const match = /\r?\n\r?\n/.exec(buffer);
        if (!match || match.index === undefined) break;
        const frame = buffer.slice(0, match.index);
        buffer = buffer.slice(match.index + match[0].length);
        emitFrame(frame);
      }
    }
    if (buffer.trim()) emitFrame(buffer);
    if (!sawDone) onEvent({ type: 'done' });
  }

  // â”€â”€ Memory â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

  async searchMemory(
    query: string,
    options?: { project_id?: string; limit?: number }
  ): Promise<MemorySearchResult> {
    const started = performance.now();
    const raw = await this.request<RawMemory[]>({
      method: 'GET',
      url: '/v1/memory/search',
      params: { query, limit: options?.limit ?? 10 },
    });
    const items = (raw ?? []).map(toMemory);
    return {
      items,
      total: items.length,
      query,
      took_ms: Math.round(performance.now() - started),
    };
  }

  async getMemoryStats(): Promise<MemoryStats> {
    const [concepts, recent, conversations] = await Promise.all([
      this.request<Concept[]>({ method: 'GET', url: '/v1/memory/concepts', params: { limit: 200 } }),
      this.searchMemory('insight OR decision OR learning', { limit: 50 }).catch(() => null),
      this.getConversations().catch(() => ({ conversations: [] as Conversation[] })),
    ]);

    const byType: Record<string, number> = {};
    for (const concept of concepts ?? []) {
      byType[concept.concept_type] = (byType[concept.concept_type] ?? 0) + 1;
    }

    const bytes = (recent?.items ?? []).reduce((sum, item) => sum + item.content.length, 0);
    return {
      total_items: recent?.total ?? 0,
      by_type: byType,
      total_concepts: (concepts ?? []).length,
      total_conversations: conversations.conversations.length,
      storage_used_mb: Math.round((bytes / (1024 * 1024)) * 100) / 100,
    };
  }

  async getConcepts(limit = 100): Promise<Concept[]> {
    return this.request<Concept[]>({
      method: 'GET',
      url: '/v1/memory/concepts',
      params: { limit },
    });
  }

  // â”€â”€ Tools â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

  async getTools(): Promise<{ tools: Tool[] }> {
    const raw = await this.request<RawTool[]>({ method: 'GET', url: '/v1/tools' });
    return { tools: (raw ?? []).map(toTool) };
  }

  async executeTool(toolId: string, params: Record<string, unknown>) {
    return this.request<{ tool_id: string; result: unknown }>({
      method: 'POST',
      url: '/v1/tools/execute',
      data: { tool_id: toolId, params },
      timeout: 180000,
    });
  }

  /** Per-tool approval state for the current tenant (admin only). */
  async getToolApprovals(): Promise<ToolApprovalInfo[]> {
    return this.request<ToolApprovalInfo[]>({ method: 'GET', url: '/v1/tools/approvals' });
  }

  /** Grant tenant-wide approvals for selected mutating tools (admin only). */
  async grantToolApprovals(toolIds: string[]): Promise<ToolApprovalInfo[]> {
    return this.request<ToolApprovalInfo[]>({
      method: 'POST',
      url: '/v1/tools/approvals/grant',
      data: { tool_ids: toolIds },
    });
  }

  // ── Developer workbench ──────────────────────────────────────────────────

  async getDeveloperStatus(): Promise<DeveloperStatus> {
    return this.request<DeveloperStatus>({
      method: 'GET',
      url: '/v1/dev/status',
      timeout: 10000,
    });
  }

  async listDeveloperFiles(
    path = '.',
    includeHidden = true,
    maxEntries = 300,
  ): Promise<DeveloperDirectoryListing> {
    return this.request<DeveloperDirectoryListing>({
      method: 'GET',
      url: '/v1/dev/files',
      params: { path, include_hidden: includeHidden, max_entries: maxEntries },
    });
  }

  async readDeveloperFile(path: string, maxChars = 100000): Promise<DeveloperFileContent> {
    return this.request<DeveloperFileContent>({
      method: 'GET',
      url: '/v1/dev/file',
      params: { path, max_chars: maxChars },
    });
  }

  async searchDeveloperFiles(
    pattern: string,
    path = '.',
    include = '',
    maxResults = 100,
  ): Promise<DeveloperSearchResult> {
    return this.request<DeveloperSearchResult>({
      method: 'GET',
      url: '/v1/dev/search',
      params: { pattern, path, include, max_results: maxResults },
      timeout: 30000,
    });
  }

  async saveDeveloperFile(payload: {
    path: string;
    content: string;
    validate?: boolean;
    dry_run?: boolean;
  }): Promise<DeveloperMutationResult> {
    return this.request<DeveloperMutationResult>({
      method: 'POST',
      url: '/v1/dev/file/save',
      data: {
        path: payload.path,
        content: payload.content,
        validate: payload.validate ?? true,
        dry_run: payload.dry_run ?? false,
      },
      timeout: 60000,
    });
  }

  async deleteDeveloperFile(path: string, confirm = true): Promise<DeveloperMutationResult> {
    return this.request<DeveloperMutationResult>({
      method: 'POST',
      url: '/v1/dev/file/delete',
      data: { path, confirm },
    });
  }

  async createDeveloperDirectory(path: string, parents = true): Promise<DeveloperMutationResult> {
    return this.request<DeveloperMutationResult>({
      method: 'POST',
      url: '/v1/dev/directory/create',
      data: { path, parents },
    });
  }

  async moveDeveloperPath(
    source: string,
    destination: string,
    overwrite = false,
  ): Promise<DeveloperMutationResult> {
    return this.request<DeveloperMutationResult>({
      method: 'POST',
      url: '/v1/dev/file/move',
      data: { source, destination, overwrite, create_parents: true },
    });
  }

  async runDeveloperPython(code: string, timeout = 30): Promise<DeveloperRunResult> {
    return this.request<DeveloperRunResult>({
      method: 'POST',
      url: '/v1/dev/run/python',
      data: { code, timeout },
      timeout: Math.max(35000, (timeout + 15) * 1000),
    });
  }

  async runDeveloperShell(command: string, timeout = 30): Promise<DeveloperRunResult> {
    return this.request<DeveloperRunResult>({
      method: 'POST',
      url: '/v1/dev/run/shell',
      data: { command, timeout },
      timeout: Math.max(35000, (timeout + 15) * 1000),
    });
  }

  // â”€â”€ Usage / stats â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

  async getCosts(): Promise<RawCosts> {
    return this.request<RawCosts>({ method: 'GET', url: '/v1/costs' });
  }

  /**
   * Aggregated overview for the dashboard. Composed from endpoints that exist
   * instead of the old (nonexistent) `/admin/stats`.
   */
  async getOverviewStats() {
    const [projects, conversations, memory, costs] = await Promise.all([
      this.getProjects().catch(() => ({ projects: [] as Project[] })),
      this.getConversations().catch(() => ({ conversations: [] as Conversation[] })),
      this.getMemoryStats().catch(() => ({
        total_items: 0,
        by_type: {},
        total_concepts: 0,
        storage_used_mb: 0,
      })),
      this.getCosts().catch(() => null),
    ]);

    return {
      total_projects: projects.projects.length,
      total_conversations: conversations.conversations.length,
      total_memory_items: memory.total_items,
      total_concepts: memory.total_concepts,
      total_tokens_used: costs?.total_tokens ?? 0,
      api_calls_today: costs?.requests ?? 0,
      active_users: 1,
      storage_used_mb: memory.storage_used_mb,
    };
  }

  /** Back-compat alias; the dashboard used to call the admin endpoint. */
  async getAdminStats() {
    return this.getOverviewStats();
  }

  /**
   * No user directory exists. Returning `supported: false` lets the Admin page
   * say so plainly instead of rendering fabricated rows.
   */
  async getAdminUsers(_params?: unknown) {
    return { users: [] as User[], total: 0, supported: false };
  }

  async getAdminOrganizations(_params?: unknown) {
    return { organizations: [] as Organization[], total: 0, supported: false };
  }

  async getAuditLogs(_params?: unknown) {
    return { logs: [] as Array<Record<string, unknown>>, total: 0, supported: false };
  }

  // ── System operations (real endpoints, admin-guarded) ─────────────────────

  /** Recent dream cycles (durable history with activity-feed fallback). */
  async getDreams(limit = 20): Promise<DreamRunEntry[]> {
    return this.request<DreamRunEntry[]>({
      method: 'GET',
      url: '/v1/system/dreams',
      params: { limit },
    });
  }

  /** Force a dream cycle now. Returns the full phase report and next run time. */
  async triggerDream(): Promise<DreamTriggerResponse> {
    return this.request<DreamTriggerResponse>({
      method: 'POST',
      url: '/v1/system/dream',
      timeout: 120000,
    });
  }

  /** Run the autonomous tool self-heal pass and return its diagnostics. */
  async triggerSelfHeal(): Promise<SelfHealRunReport> {
    return this.request<SelfHealRunReport>({
      method: 'POST',
      url: '/v1/system/self-heal',
      timeout: 60000,
    });
  }

  // â”€â”€ Workspace â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

  async getWorkspace() {
    return this.request<Record<string, unknown>>({ method: 'GET', url: '/api/workspace/current' });
  }

  async getUpgradeSpaces() {
    return this.request<Record<string, unknown>>({
      method: 'GET',
      url: '/api/system/upgrade-spaces',
    });
  }

  // ── Workspace dashboard state + live overview ────────────────────────────

  /** Persisted per-operator dashboard sections (`GET /api/dashboard/state`). */
  async getDashboardState(): Promise<DashboardStateResponse> {
    return this.request<DashboardStateResponse>({
      method: 'GET',
      url: '/api/dashboard/state',
      timeout: 8000,
    });
  }

  /** Merge a partial section update (`PUT /api/dashboard/state`). */
  async putDashboardState(sections: Record<string, unknown>): Promise<DashboardStateResponse> {
    return this.request<DashboardStateResponse>({
      method: 'PUT',
      url: '/api/dashboard/state',
      data: { sections },
      timeout: 8000,
    });
  }

  async deleteDashboardState(): Promise<{ cleared: boolean }> {
    return this.request<{ cleared: boolean }>({
      method: 'DELETE',
      url: '/api/dashboard/state',
      timeout: 8000,
    });
  }

  async deleteDashboardSection(
    section: string
  ): Promise<{ section: string; deleted: boolean; updated_at: string | null }> {
    return this.request<{ section: string; deleted: boolean; updated_at: string | null }>({
      method: 'DELETE',
      url: `/api/dashboard/state/sections/${encodeURIComponent(section)}`,
      timeout: 8000,
    });
  }

  /** Live aggregate snapshot for the Workspace dashboard cards. */
  async getDashboardOverview(): Promise<DashboardOverview> {
    return this.request<DashboardOverview>({
      method: 'GET',
      url: '/api/dashboard/overview',
      timeout: 10000,
    });
  }

  /** Live view collections for the Workspace panels (tasks, findings, logs, …). */
  async getDashboardWorkspace(): Promise<DashboardWorkspaceCollections> {
    return this.request<DashboardWorkspaceCollections>({
      method: 'GET',
      url: '/api/dashboard/workspace',
      timeout: 12000,
    });
  }

  /** Live dream schedule/history and tool self-heal health for the autonomy view. */
  async getDashboardAutonomy(): Promise<DashboardAutonomy> {
    return this.request<DashboardAutonomy>({
      method: 'GET',
      url: '/api/dashboard/autonomy',
      timeout: 10000,
    });
  }

  /** Verified operator identity derived from the caller's API key. */
  async getOperatorIdentity(): Promise<DashboardIdentity> {
    const overview = await this.getDashboardOverview();
    return overview.identity;
  }

  // ── Live catalogs (models / MCP / skills) ─────────────────────────────────

  async getModelCatalog(): Promise<ModelCatalogResponse> {
    return this.request<ModelCatalogResponse>({ method: 'GET', url: '/api/models' });
  }

  async getLlmModels(): Promise<LlmModelsResponse> {
    return this.request<LlmModelsResponse>({ method: 'GET', url: '/api/llm/models' });
  }

  async getMcpTools(): Promise<McpToolInfo[]> {
    return this.request<McpToolInfo[]>({ method: 'GET', url: '/api/mcp/tools' });
  }

  async getMcpResources(): Promise<McpResourceInfo[]> {
    return this.request<McpResourceInfo[]>({ method: 'GET', url: '/api/mcp/resources' });
  }

  async getSkills(): Promise<AgentSkillInfo[]> {
    return this.request<AgentSkillInfo[]>({ method: 'GET', url: '/v1/a2a/skills' });
  }
}

export const api = new ApiService();
export default api;

