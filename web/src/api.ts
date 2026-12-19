import type {
  ChatCodingMetadata,
  ChatEffort,
  ChatExecutionMetadata,
  ChatQualityMetadata,
  CodingFocus,
  NexusTool,
  NexusToolApproval,
  UpgradeSpacesResponse,
} from './types';

const configuredKey = import.meta.env.VITE_NEXUS_API_KEY as string | undefined;
const API_KEY_STORAGE_KEY = 'nexus_api_key';
const DEFAULT_API_KEY = import.meta.env.DEV ? 'sk-local-dev' : '';

function getStoredApiKey(): string | null {
  try {
    return localStorage.getItem(API_KEY_STORAGE_KEY);
  } catch {
    return null;
  }
}

function getFallbackApiKey(): string {
  return configuredKey || DEFAULT_API_KEY;
}

function clearStoredApiKey(): void {
  try {
    localStorage.removeItem(API_KEY_STORAGE_KEY);
  } catch {
    // Storage can be unavailable in hardened/private browser contexts.
  }
}

export function getApiKey(): string {
  return getStoredApiKey() || getFallbackApiKey();
}

export function setApiKey(value: string): void {
  const trimmed = value.trim();
  try {
    if (trimmed) localStorage.setItem(API_KEY_STORAGE_KEY, trimmed);
    else localStorage.removeItem(API_KEY_STORAGE_KEY);
  } catch {
    // Ignore storage failures; the configured/default key remains usable.
  }
}

function canRetryRequestBody(body: BodyInit | null | undefined): boolean {
  return (
    body == null ||
    typeof body === 'string' ||
    body instanceof FormData ||
    body instanceof URLSearchParams ||
    body instanceof Blob ||
    body instanceof ArrayBuffer ||
    ArrayBuffer.isView(body)
  );
}

async function fetchWithApiKey(
  input: RequestInfo | URL,
  init: RequestInit,
  apiKey: string,
): Promise<Response> {
  const headers = new Headers(init.headers);
  headers.set('Authorization', `Bearer ${apiKey}`);
  // FormData bodies set their own multipart boundary — never force JSON on them.
  if (init.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  return fetch(input, { ...init, headers });
}

export async function nexusFetch(input: RequestInfo | URL, init: RequestInit = {}): Promise<Response> {
  const storedKey = getStoredApiKey();
  const fallbackKey = getFallbackApiKey();
  const activeKey = storedKey || fallbackKey;

  let response: Response;
  try {
    response = await fetchWithApiKey(input, init, activeKey);
  } catch (err) {
    throw new Error(
      `NEXUS connection failed. Is the backend running at http://127.0.0.1:8000? (${err})`
    );
  }

  // A browser can outlive a sandbox/API-key rotation. If a saved key is stale,
  // clear it and retry once with the deployment-configured/default key so the
  // chat preview recovers without asking the user to clear site data manually.
  if (
    response.status === 401 &&
    storedKey &&
    storedKey !== fallbackKey &&
    canRetryRequestBody(init.body)
  ) {
    clearStoredApiKey();
    response = await fetchWithApiKey(input, init, fallbackKey);
  }

  if (response.status === 401) {
    throw new Error('NEXUS authentication failed. Configure a valid API key in local storage.');
  }
  return response;
}

export async function nexusJson<T>(input: RequestInfo | URL, init: RequestInit = {}): Promise<T> {
  const response = await nexusFetch(input, init);
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof payload?.detail === 'string' ? payload.detail : `Request failed (${response.status})`;
    throw new Error(detail);
  }
  return payload as T;
}

// ── Tool registry: the chat agent receives this same catalog through the
// backend ReAct loop; these helpers let the Claude-style workspace display,
// approve, and (for admins) run individual tools directly. ─────────────────
export async function fetchNexusTools(): Promise<NexusTool[]> {
  return nexusJson<NexusTool[]>('/v1/tools');
}

export async function fetchToolApprovals(): Promise<NexusToolApproval[]> {
  return nexusJson<NexusToolApproval[]>('/v1/tools/approvals');
}

export async function grantToolApprovals(toolIds: string[]): Promise<NexusToolApproval[]> {
  return nexusJson<NexusToolApproval[]>('/v1/tools/approvals/grant', {
    method: 'POST',
    body: JSON.stringify({ tool_ids: toolIds }),
  });
}

export async function executeNexusTool(
  toolId: string,
  params: Record<string, any>,
  signal?: AbortSignal,
): Promise<{ tool_id: string; result: Record<string, any> }> {
  return nexusJson<{ tool_id: string; result: Record<string, any> }>('/v1/tools/execute', {
    method: 'POST',
    body: JSON.stringify({ tool_id: toolId, params }),
    signal,
  });
}

export async function fetchUpgradeSpaces(signal?: AbortSignal): Promise<UpgradeSpacesResponse> {
  return nexusJson<UpgradeSpacesResponse>('/api/system/upgrade-spaces', { signal });
}

// ── Computer use: the desktop gate ─────────────────────────────────────────
//
// The agent can drive the operator's desktop, but only through the gate:
// every action waits for a human decision unless the operator allowed that
// kind of action to run unattended, and one kill switch stops everything.
// These helpers let the chat surface show the pending actions and pull the
// brake.

export interface ComputerUseAction {
  kind: string;
  x: number;
  y: number;
  button: string;
  text: string;
  keys: string[];
  amount: number;
  window_title: string;
  reason: string;
  summary: string;
}

export interface ComputerUseApproval {
  request_id: string;
  action: ComputerUseAction;
  actor: string;
  tenant_id: string;
  created_at: number;
  expires_at: number;
  decision: 'approved' | 'denied' | 'expired' | null;
  decided_by: string;
  note: string;
  expired: boolean;
}

export interface ComputerUseKillSwitch {
  engaged: boolean;
  reason: string;
  engaged_at: number;
  engaged_by: string;
}

export interface ComputerUsePolicy {
  enabled: boolean;
  auto_approve_kinds: string[];
  approval_timeout_seconds: number;
  max_actions_per_request: number;
}

export interface ComputerUseState {
  enabled: boolean;
  policy: ComputerUsePolicy;
  kill_switch: ComputerUseKillSwitch;
  pending: ComputerUseApproval[];
}

export interface ComputerUseApprovals {
  approvals: ComputerUseApproval[];
  kill_switch: ComputerUseKillSwitch;
  enabled: boolean;
}

export async function fetchComputerUseState(signal?: AbortSignal): Promise<ComputerUseState> {
  return nexusJson<ComputerUseState>('/v1/computer-use/state', { signal });
}

export async function fetchComputerUseApprovals(
  signal?: AbortSignal,
): Promise<ComputerUseApprovals> {
  return nexusJson<ComputerUseApprovals>('/v1/computer-use/approvals', { signal });
}

export async function decideComputerUseApproval(
  requestId: string,
  decision: 'approved' | 'denied',
  note = '',
): Promise<ComputerUseApproval> {
  return nexusJson<ComputerUseApproval>(
    `/v1/computer-use/approvals/${encodeURIComponent(requestId)}`,
    {
      method: 'POST',
      body: JSON.stringify({ decision, note, by: 'operator' }),
    },
  );
}

export async function setComputerUseKillSwitch(
  engaged: boolean,
  reason = '',
): Promise<ComputerUseKillSwitch> {
  return nexusJson<ComputerUseKillSwitch>('/v1/computer-use/kill-switch', {
    method: 'POST',
    body: JSON.stringify({ engaged, reason, by: 'operator' }),
  });
}

/** Reinforcement-learning telemetry the chat status bar renders. */
export interface RlMetrics {
  window_hours: number;
  total_outcomes: number;
  success_rate: number;
  avg_reward: number;
  weighted_success_rate: number;
  weighted_avg_reward: number;
  improvement_score: number;
  stage: string;
  from_timestamp: string | null;
  to_timestamp: string | null;
}

export async function fetchRlMetrics(
  windowHours = 48,
  signal?: AbortSignal,
): Promise<RlMetrics> {
  return nexusJson<RlMetrics>(`/v1/chat/rl/metrics?window_hours=${windowHours}`, { signal });
}

export type CompactionPhase = 'start' | 'done';

/**
 * One context-compaction step, mirroring the backend `CompactionReport`.
 *
 * The ReAct loop folds old tool observations once its prompt passes the token
 * trigger. The same shape arrives on the `compaction` SSE frame and from
 * `GET /v1/chat/compaction`, so a live stream and a late-joining dashboard
 * render identical numbers.
 */
export interface CompactionReport {
  phase: CompactionPhase;
  dropped: number;
  kept: number;
  total: number;
  trigger: string;
  summary_chars: number;
  used_llm: boolean;
  elapsed_ms: number;
  ts: number;
}

export interface CompactionStatus {
  active: boolean;
  current: CompactionReport | null;
  recent: CompactionReport[];
}

export async function fetchCompactionStatus(signal?: AbortSignal): Promise<CompactionStatus> {
  return nexusJson<CompactionStatus>('/v1/chat/compaction', { signal });
}

export interface ChatStreamEvent {
  type: string;
  content?: string;
  tool_id?: string;
  tool_name?: string;
  session_id?: string | null;
  step?: number;
  target?: string | null;
  status?: string;
  summary?: string;
  ok?: boolean;
  ts?: number;
  /** Set on `compaction` frames: `start` while folding, `done` when finished. */
  phase?: CompactionPhase;
  dropped?: number;
  kept?: number;
  total?: number;
  trigger?: string;
  summary_chars?: number;
  used_llm?: boolean;
  elapsed_ms?: number;
  model?: string;
  model_source?: string;
  provider_status?: string;
  effort?: ChatEffort;
  mode?: string;
  coding_focus?: CodingFocus;
  attempt?: number;
  issues?: string[];
  execution?: ChatExecutionMetadata;
  quality?: ChatQualityMetadata;
  coding?: ChatCodingMetadata;
  response_id?: string;
  guardrail?: Record<string, unknown>;
  context_sources?: Array<Record<string, unknown>>;
  image_urls?: string[];
  usage?: Array<{
    prompt_tokens: number;
    completion_tokens: number;
    total_tokens: number;
    cached_tokens: number;
    model: string;
    provider: string;
  }>;
  artifact?: {
    id: string;
    kind: string;
    title: string;
    content: string;
    language: string;
    metadata: Record<string, unknown>;
    created_at: number;
  };
}

export interface NexusChatOptions {
  /** Model changer selection: 'auto' or a NVIDIA NIM model id. */
  model?: string;
  /** Adaptive execution effort: auto, fast, balanced, deep, or max. */
  effort?: ChatEffort;
  /** Frontend/language specialist focus for this request. */
  codingFocus?: CodingFocus;
  /** Cortex session id for conversational memory continuity. */
  sessionId?: string;
  /** Claude-style capability toggles. */
  extendedThinking?: boolean;
  deepResearch?: boolean;
  artifacts?: boolean;
  /** Tool choice control: auto (default), required, none, or any. */
  toolChoice?: "auto" | "required" | "none" | "any";
  /** Image URLs for multimodal vision input */
  image_urls?: string[];
  /** Aborts the HTTP request and its event-stream reader (Stop generating). */
  signal?: AbortSignal;
}

export async function nexusChatStream(
  message: string,
  mode: string,
  onEvent: (event: ChatStreamEvent) => void,
  options: NexusChatOptions = {},
): Promise<void> {
  const payload: Record<string, unknown> = { message, mode };
  if (options.sessionId) payload.session_id = options.sessionId;
  if (options.model) payload.model = options.model;
  if (options.effort) payload.effort = options.effort;
  if (options.codingFocus) payload.coding_focus = options.codingFocus;
  if (options.extendedThinking !== undefined) payload.extended_thinking = options.extendedThinking;
  if (options.deepResearch !== undefined) payload.deep_research = options.deepResearch;
  if (options.artifacts !== undefined) payload.artifacts = options.artifacts;
  if (options.toolChoice) payload.tool_choice = options.toolChoice;
  if (options.image_urls?.length) payload.image_urls = options.image_urls;

  const response = await nexusFetch('/v1/chat/stream', {
    method: 'POST',
    body: JSON.stringify(payload),
    signal: options.signal,
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    const detail = typeof payload?.detail === 'string' ? payload.detail : `Request failed (${response.status})`;
    throw new Error(detail);
  }
  if (!response.body) throw new Error('NEXUS returned an empty event stream.');

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let completed = false;

  const consumeFrame = (frame: string) => {
    const data = frame
      .split(/\r?\n/)
      .filter((line) => line.startsWith('data:'))
      .map((line) => line.slice(5).trimStart())
      .join('\n');
    if (!data) return;
    if (data === '[DONE]') {
      completed = true;
      return;
    }

    let event: ChatStreamEvent;
    try {
      event = JSON.parse(data) as ChatStreamEvent;
    } catch {
      throw new Error('NEXUS returned an invalid event-stream frame.');
    }
    if (event.type === 'error') {
      throw new Error(event.content || 'NEXUS stream failed.');
    }
    onEvent(event);
    if (event.type === 'done') completed = true;
  };

  try {
    while (!completed) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const separator = /\r?\n\r?\n/;
      let match: RegExpExecArray | null;
      while ((match = separator.exec(buffer)) !== null) {
        const frame = buffer.slice(0, match.index);
        buffer = buffer.slice(match.index + match[0].length);
        consumeFrame(frame);
        if (completed) break;
      }
      if (done) {
        if (buffer.trim()) consumeFrame(buffer);
        break;
      }
    }
  } finally {
    if (options.signal?.aborted) {
      await reader.cancel().catch(() => undefined);
    }
    reader.releaseLock();
  }

  if (!completed) throw new Error('NEXUS event stream ended before its done event.');
}

// ── REA (Reverse Engineering Anything) workbench ──────────────────────────────

export interface ReaTool {
  name: string;
  description: string;
}

export interface ReaToolsResponse {
  tools: Record<string, string>;
  ready: boolean;
}

export interface ReaAnalyzeRequest {
  tool: string;
  path: string;
  extra_args?: Record<string, any>;
}

export interface ReaAnalyzeResponse {
  ok: boolean;
  tool?: string;
  path?: string;
  result?: string;
  error?: string;
}

export interface Blueprint {
  id: string;
  agent: string;
  tags: string[];
  text: string;
}

export interface BlueprintsResponse {
  blueprints: Blueprint[];
}

export interface BlueprintSaveRequest {
  title: string;
  goal?: string;
  steps?: string[];
  files?: string[];
  verify?: string[];
  tools?: string[];
  tags?: string;
}

export interface BlueprintSaveResponse {
  ok: boolean;
  id: string;
  created: string;
}

export async function fetchReaTools(): Promise<ReaToolsResponse> {
  return nexusJson<ReaToolsResponse>('/api/rea/tools');
}

export async function reaAnalyze(
  tool: string,
  path: string,
  extra_args?: Record<string, any>,
): Promise<ReaAnalyzeResponse> {
  return nexusJson<ReaAnalyzeResponse>('/api/rea/analyze', {
    method: 'POST',
    body: JSON.stringify({ tool, path, extra_args }),
  });
}

export async function fetchBlueprints(q?: string, k?: number): Promise<BlueprintsResponse> {
  const params = new URLSearchParams();
  if (q) params.set('q', q);
  if (k !== undefined) params.set('k', String(k));
  const qs = params.toString() ? `?${params.toString()}` : '';
  return nexusJson<BlueprintsResponse>(`/api/blueprints${qs}`);
}

export async function saveBlueprint(req: BlueprintSaveRequest): Promise<BlueprintSaveResponse> {
  return nexusJson<BlueprintSaveResponse>('/api/blueprints', {
    method: 'POST',
    body: JSON.stringify(req),
  });
}

export interface UndoResult {
  ok: boolean;
  target?: string;
  tool_name?: string;
  action?: string;
  previous_content?: string | null;
  error?: string;
}

export async function undoFileOperation(sessionId: string): Promise<UndoResult> {
  return nexusJson<UndoResult>('/v1/chat/undo', {
    method: 'POST',
    body: JSON.stringify({ session_id: sessionId }),
  });
}

export interface EditPromptResult {
  status: string;
  session_id: string;
}

export async function editSystemPrompt(sessionId: string, systemPrompt: string): Promise<EditPromptResult> {
  return nexusJson<EditPromptResult>('/v1/chat/edit-prompt', {
    method: 'POST',
    body: JSON.stringify({ session_id: sessionId, system_prompt: systemPrompt }),
  });
}
