/**
 * Conversation workspace — the reference two-pane surface used by both the
 * Dashboard and Chat sidebar views: grouped conversation list on the left and
 * the Main agent chat on the right.
 *
 * Features: New conversation, All agents filter, total/select/bulk controls,
 * grouped conversations with timestamps/agent labels/per-item menus, inline
 * rename, duplicate, pin, delete confirmation, Main agent header with
 * description, Side question panel, user/assistant bubbles with timestamps,
 * expandable inline tool execution rows, markdown final answers, composer with
 * attachments + @ reference hint, send/stop streaming simulation, model
 * selector, and a status/token footer.
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import hljs from 'highlight.js/lib/common';
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  AtSign,
  Check,
  CheckSquare,
  ChevronDown,
  ChevronRight,
  Circle,
  Copy,
  CornerDownLeft,
  Cpu,
  Download,
  FileText,
  Flame,
  Info,
  Lightbulb,
  Loader2,
  Maximize2,
  MessageCircleQuestion,
  MessagesSquare,
  Mic,
  MicOff,
  Minimize2,
  MoreHorizontal,
  Paperclip,
  Pencil,
  Pin,
  PinOff,
  Plus,
  RefreshCw,
  Search,
  ShieldAlert,
  Sparkles,
  Square,
  Trash2,
  Volume2,
  VolumeX,
  WrapText,
  X,
} from 'lucide-react';
import {
  AGENT_ACCENTS,
  CONVERSATION_GROUP_ORDER,
  MODEL_OPTIONS,
  SEED_AGENTS,
  SEED_CONVERSATIONS,
  STARTER_PROMPTS,
  STORAGE_KEYS,
  agentById,
  conversationGroup,
  deriveConversationTitle,
  formatActivityDuration,
  formatBytes,
  formatClock,
  formatFullDateTime,
  formatListTime,
  formatNumber,
  modelById,
  nowIso,
  uid,
  type ActivityEntry,
  type AgentConfig,
  type AgentId,
  type ChatMessage,
  type Conversation,
  type MessageAttachment,
  type ModelOption,
  type ThoughtActivity,
  type ToolRun,
} from './workspaceData';
import {
  api,
  type ChatRequest,
  type ChatStreamEvent,
  type HistoryMessageInput,
  type ModelCatalogResponse,
  type ModelHealthInfo,
} from '../../services/api';
import {
  notifyWorkspaceStorageChange,
  subscribeWorkspaceHydration,
} from '../../services/workspaceSync';
import {
  AgentMark,
  Button,
  IconButton,
  Modal,
  copyText,
  downloadTextFile,
  useDismissable,
  useStoredState,
  useToast,
} from './ViewPrimitives';
import {
  DirectoryTreeCard,
  extractTreeFromToolOutput,
  parseDirectoryTree,
} from './DirectoryTreeCard';
import {
  RecorderBadge,
  WhisperFlowBand,
  useVoiceInput,
} from '../../components/workspace/VoiceFlow';

/* ── Local helpers ────────────────────────────────────────────────────────── */

const SELECTED_KEY = 'nexus_aw_selected_conversation';

interface SimulatedTool {
  tool: string;
  summary: string;
  output: string;
  durationMs: number;
}

function buildSimulatedTools(agentId: AgentId, prompt: string): SimulatedTool[] {
  const flat = prompt.replace(/\s+/g, ' ').trim();
  const excerpt = flat.length > 46 ? `${flat.slice(0, 43)}…` : flat || 'workspace context';
  switch (agentId) {
    case 'research':
      return [
        {
          tool: 'web_search',
          summary: `query="${excerpt}"`,
          output: '4 results · docs.nexus.local, qdrant.tech, github.com/qdrant',
          durationMs: 712,
        },
        {
          tool: 'search_memory',
          summary: `query="${excerpt}" · k=6`,
          output: '6 matches · top score 0.84 · 2 related concepts',
          durationMs: 386,
        },
      ];
    case 'coding':
      return [
        {
          tool: 'repo_grep',
          summary: `pattern="${excerpt.slice(0, 26)}"`,
          output: '5 matches in 3 files',
          durationMs: 118,
        },
        {
          tool: 'run_tests',
          summary: 'tests="tests/unit" · timeout=60',
          output: '24 passed in 2.31s',
          durationMs: 942,
        },
      ];
    case 'ops':
      return [
        {
          tool: 'query_logs',
          summary: `window="1h" · text="${excerpt.slice(0, 28)}"`,
          output: '14 entries · 2 warnings · 1 error',
          durationMs: 402,
        },
        {
          tool: 'query_traffic',
          summary: 'window="1h" · group_by="route"',
          output: '162 requests · 3 blocked · p50 184 ms',
          durationMs: 268,
        },
      ];
    default:
      return [
        {
          tool: 'run_tool_script',
          summary: 'steps=[workspace.context, memory.recall]',
          output: '2 steps completed · 3 context matches · 0 policy warnings',
          durationMs: 468,
        },
        {
          tool: 'inspect_policy',
          summary: 'scope="workspace" · include_defaults=false',
          output: 'policy consistent · no new gaps detected',
          durationMs: 212,
        },
      ];
  }
}

function buildSimulatedAnswer(agentName: string, prompt: string): string {
  const flat = prompt.replace(/\s+/g, ' ').trim();
  const short = flat.length > 108 ? `${flat.slice(0, 105)}…` : flat || 'this request';
  return [
    'I checked that against the workspace context. Here is the short version:',
    '',
    `- **What I looked at:** “${short}” plus the related tools, memory, and recent activity.`,
    '- **What I found:** nothing blocks this right now; the relevant records are consistent with the request.',
    `- **Next step:** ${agentName} can turn this into a task, draft the change, or run the checks with approval.`,
    '',
    'Want me to go ahead?',
  ].join('\n');
}

function buildSimulatedThinking(agentId: AgentId, prompt: string): string[] {
  const flat = prompt.replace(/\s+/g, ' ').trim();
  const excerpt = flat.length > 64 ? `${flat.slice(0, 61)}…` : flat || 'this request';
  const opening = `Reading the request: “${excerpt}”.`;
  switch (agentId) {
    case 'research':
      return [
        opening,
        'Cross-checking recent sources, memory recall, and workspace evidence before answering.',
      ];
    case 'coding':
      return [
        opening,
        'Inspecting the relevant files and tests, then drafting the smallest safe change.',
      ];
    case 'ops':
      return [
        opening,
        'Pulling recent CI, traffic, and approval signals to look for anomalies.',
      ];
    default:
      return [
        opening,
        'Checking workspace permissions, tool results, and recent activity before replying.',
      ];
  }
}

type StreamPhase = 'thinking' | 'tools' | 'writing';

function phaseLabel(phase: StreamPhase | null | undefined): string {
  if (phase === 'thinking') return 'Thinking…';
  if (phase === 'tools') return 'Running tools…';
  if (phase === 'writing') return 'Writing response…';
  return 'Working…';
}

/** Strip tool-call scaffolding from streamed reasoning before showing it. */
function formatReasoningPreview(text: string | undefined): string {
  if (!text) return '';
  const lines = text
    .replace(/\r\n/g, '\n')
    .split('\n')
    .filter((line) => !/^\s*TOOL_CALL\s*:/i.test(line));
  let cleaned = lines.join('\n');
  const finalAnswer = cleaned.search(/^\s*FINAL\s+ANSWER\s*:/im);
  if (finalAnswer >= 0) cleaned = cleaned.slice(0, finalAnswer);
  return cleaned.replace(/\n{3,}/g, '\n\n').trim();
}

function buildSideAnswer(question: string): string {
  const lower = question.toLowerCase();
  if (lower.includes('tool')) {
    return 'There are 14 tools enabled for this workspace, including read_file, repo_grep, run_tests, run_tool_script, web_search, search_memory, shell.exec, and the MCP bridges. shell.exec and MCP queries wait for approval before running.';
  }
  if (lower.includes('summar')) {
    return 'Quick summary: the main thread is about workspace permissions and tool safety. Nothing in this aside changes it — the main conversation stays exactly as it is.';
  }
  if (lower.includes('approval')) {
    return 'High-risk tools pause for operator approval: shell.exec, computer.use, file.delete, and MCP mutations. Pending requests live under Approval Records.';
  }
  return 'Short answer: I checked the current context and the main thread is unaffected by this aside. Ask about tools, approvals, or anything in the transcript — the Main agent keeps working on the main task.';
}

/* ── Live backend bridge (feature-detected; seeded simulation stays fallback) ─ */

interface LiveSessionSummary {
  id: string;
  title: string;
  model?: string;
  created_at: string;
  updated_at: string;
}

interface LiveSessionMessage {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  created_at: string;
}

interface LiveWorkspaceApi {
  getConversations?: (projectId?: string) => Promise<{ conversations: LiveSessionSummary[] }>;
  getConversation?: (convId: string) => Promise<{
    conversation: LiveSessionSummary;
    messages: LiveSessionMessage[];
  }>;
  createConversation?: (data: {
    project_id?: string;
    title?: string;
    session_id?: string;
    model?: string;
    messages?: HistoryMessageInput[];
  }) => Promise<LiveSessionSummary>;
  updateConversation?: (convId: string, data: { title?: string }) => Promise<unknown>;
  deleteConversation?: (convId: string) => Promise<void>;
  appendMessages?: (
    convId: string,
    messages: HistoryMessageInput[],
    title?: string,
  ) => Promise<unknown>;
  streamChatEvents?: (
    data: ChatRequest,
    onEvent: (event: ChatStreamEvent) => void,
    signal?: AbortSignal,
  ) => Promise<void>;
  sendMessage?: (data: ChatRequest) => Promise<Record<string, unknown>>;
  getModelCatalog?: (refresh?: boolean) => Promise<ModelCatalogResponse>;
}

function modelHealthFromCatalog(
  catalog: ModelCatalogResponse | null | undefined,
): Record<string, ModelHealthInfo> {
  const map: Record<string, ModelHealthInfo> = {};
  if (!catalog || !Array.isArray(catalog.models)) return map;
  for (const raw of catalog.models) {
    if (!raw || typeof raw.id !== 'string' || !raw.id) continue;
    const h = (raw as { health?: Partial<ModelHealthInfo> }).health;
    if (h && typeof h.status === 'string') {
      map[raw.id] = {
        status: h.status as ModelHealthInfo['status'],
        is_open: Boolean(h.is_open),
        remaining_cooldown_s: Number(h.remaining_cooldown_s ?? 0),
        consecutive_failures: Number(h.consecutive_failures ?? 0),
        last_error: String(h.last_error ?? ''),
      };
    }
  }
  return map;
}

interface SlashCommandItem {
  cmd: string;
  label: string;
  hint: string;
}

const SLASH_COMMANDS: SlashCommandItem[] = [
  { cmd: '/tree', label: 'Directory tree', hint: 'Insert tree card prompt' },
  { cmd: '/code', label: 'Code audit', hint: 'Insert code review prompt' },
  { cmd: '/find', label: 'Find in chat', hint: 'Toggle in-conversation search' },
  { cmd: '/export', label: 'Export Markdown', hint: 'Download current transcript' },
  { cmd: '/model', label: 'Switch model', hint: 'Open live model picker' },
  { cmd: '/side', label: 'Side question', hint: 'Open /btw side lane' },
  { cmd: '/clear', label: 'Clear draft', hint: 'Empty the composer' },
];

function formatCompactTokens(tokens: number): string {
  if (tokens >= 1000) return `${(tokens / 1000).toFixed(tokens >= 10000 ? 0 : 1)}k`;
  return String(tokens);
}

function liveWorkspaceApi(): LiveWorkspaceApi {
  return api as unknown as LiveWorkspaceApi;
}

const SEEDED_MODEL_IDS = new Set(MODEL_OPTIONS.map((option) => option.id));

function modelOptionsFromCatalog(
  catalog: ModelCatalogResponse | null | undefined,
): ModelOption[] {
  if (!catalog || !Array.isArray(catalog.models)) return [];
  const mapped: ModelOption[] = [];
  for (const raw of catalog.models) {
    if (!raw || typeof raw.id !== 'string' || !raw.id) continue;
    const contextWindow = typeof raw.context_window === 'number' ? raw.context_window : 0;
    mapped.push({
      id: raw.id,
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
  if (mapped.length > 0 && !mapped.some((option) => option.id === 'auto')) {
    mapped.unshift({ ...MODEL_OPTIONS[0], id: 'auto' });
  }
  return mapped;
}

function summarizeToolParams(params: unknown): string {
  if (params === null || params === undefined) return 'no parameters';
  try {
    const serialized = typeof params === 'string' ? params : JSON.stringify(params);
    const flat = (serialized ?? '').replace(/\s+/g, ' ').trim();
    return flat.length > 72 ? `${flat.slice(0, 69)}…` : flat || 'no parameters';
  } catch {
    return 'parameters';
  }
}

function liveHistoryMessageFromChat(msg: ChatMessage, model?: string): HistoryMessageInput {
  return {
    id: msg.id,
    role: msg.role,
    content: msg.content,
    timestamp: msg.createdAt,
    ...(msg.role === 'assistant' && model ? { model } : {}),
    ...(msg.toolRuns && msg.toolRuns.length > 0
      ? { tools_used: msg.toolRuns.map((run) => run.tool) }
      : {}),
  };
}

function dateDividerLabel(iso: string): string {
  const group = conversationGroup(iso);
  const date = new Date(iso);
  const sameYear = date.getFullYear() === new Date().getFullYear();
  const short = date.toLocaleDateString([], {
    month: 'short',
    day: 'numeric',
    year: sameYear ? undefined : 'numeric',
  });
  if (group === 'Today') return `Today · ${short}`;
  if (group === 'Yesterday') return `Yesterday · ${short}`;
  return date.toLocaleDateString([], {
    weekday: 'short',
    month: 'short',
    day: 'numeric',
    year: sameYear ? undefined : 'numeric',
  });
}

/* ── Markdown body (high-UI directory tree, hljs code cards, callouts) ────── */

const CODE_LANG_ALIASES: Record<string, string> = {
  ts: 'typescript',
  tsx: 'typescript',
  js: 'javascript',
  jsx: 'javascript',
  py: 'python',
  sh: 'bash',
  shell: 'bash',
  zsh: 'bash',
  yml: 'yaml',
  md: 'markdown',
  htm: 'xml',
  html: 'xml',
  svg: 'xml',
  rs: 'rust',
  h: 'c',
  hpp: 'cpp',
};

const CODE_EXT_MAP: Record<string, string> = {
  python: 'py',
  typescript: 'ts',
  javascript: 'js',
  bash: 'sh',
  shell: 'sh',
  json: 'json',
  yaml: 'yml',
  markdown: 'md',
  rust: 'rs',
  cpp: 'cpp',
  c: 'c',
  css: 'css',
  html: 'html',
  xml: 'xml',
  sql: 'sql',
};

function escapeCodeHtml(value: string): string {
  return value.replace(/[&<>"']/g, (ch) => {
    switch (ch) {
      case '&':
        return '&amp;';
      case '<':
        return '&lt;';
      case '>':
        return '&gt;';
      case '"':
        return '&quot;';
      default:
        return '&#39;';
    }
  });
}

function highlightCodeSafe(code: string, language: string): string {
  const key = language.trim().toLowerCase();
  const normalized = CODE_LANG_ALIASES[key] || key;
  try {
    if (normalized && hljs.getLanguage(normalized)) {
      return hljs.highlight(code, { language: normalized, ignoreIllegals: true }).value;
    }
    return hljs.highlightAuto(code).value;
  } catch {
    return escapeCodeHtml(code);
  }
}

function extractNodeText(node: React.ReactNode): string {
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(extractNodeText).join('');
  if (React.isValidElement<{ children?: React.ReactNode }>(node)) {
    return extractNodeText(node.props.children);
  }
  return '';
}

const CodeBlock: React.FC<{ language: string; code: string }> = ({ language, code }) => {
  const treeNodes = useMemo(() => parseDirectoryTree(code, language), [code, language]);
  const [copied, setCopied] = useState(false);
  const [wrap, setWrap] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const timerRef = useRef<number | null>(null);
  const highlighted = useMemo(
    () => (treeNodes ? '' : highlightCodeSafe(code, language)),
    [code, language, treeNodes],
  );
  const lineCount = useMemo(() => (code ? code.split('\n').length : 0), [code]);

  useEffect(() => {
    if (!expanded) return undefined;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setExpanded(false);
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [expanded]);

  useEffect(
    () => () => {
      if (timerRef.current) window.clearTimeout(timerRef.current);
    },
    [],
  );

  if (treeNodes) {
    return <DirectoryTreeCard raw={code} nodes={treeNodes} />;
  }

  const handleCopyCode = async () => {
    const ok = await copyText(code);
    if (!ok) return;
    setCopied(true);
    if (timerRef.current) window.clearTimeout(timerRef.current);
    timerRef.current = window.setTimeout(() => setCopied(false), 1800);
  };

  const handleDownloadCode = () => {
    const norm = CODE_LANG_ALIASES[language.toLowerCase()] || language.toLowerCase();
    const ext = CODE_EXT_MAP[norm] || 'txt';
    downloadTextFile(`snippet.${ext}`, code, 'text/plain;charset=utf-8');
  };

  const codeEl = (
    <div className={`aw-code-block${wrap ? ' is-wrap' : ''}`}>
      <div className="aw-code-head">
        <span className="aw-code-lang-group">
          <i className="aw-code-dot" aria-hidden="true" />
          <span className="aw-code-lang">{language || 'text'}</span>
          {lineCount > 1 ? <span className="aw-code-lines">{lineCount} lines</span> : null}
        </span>
        <span className="aw-code-actions">
          <button
            type="button"
            className={`aw-code-action${wrap ? ' is-active' : ''}`}
            onClick={() => setWrap((prev) => !prev)}
            aria-label={wrap ? 'Disable word wrap' : 'Enable word wrap'}
            title={wrap ? 'Disable word wrap' : 'Wrap lines'}
          >
            <WrapText size={12} aria-hidden="true" />
          </button>
          <button
            type="button"
            className="aw-code-action"
            onClick={handleDownloadCode}
            aria-label={`Download ${language || 'text'} code`}
            title="Download snippet"
          >
            <Download size={12} aria-hidden="true" />
          </button>
          <button
            type="button"
            className={`aw-code-action${expanded ? ' is-active' : ''}`}
            onClick={() => setExpanded((prev) => !prev)}
            aria-label={expanded ? 'Close fullscreen code' : `Expand ${language || 'text'} code`}
            title={expanded ? 'Close fullscreen (Esc)' : 'Expand fullscreen'}
          >
            {expanded ? <Minimize2 size={12} aria-hidden="true" /> : <Maximize2 size={12} aria-hidden="true" />}
          </button>
          <button
            type="button"
            className={`aw-code-copy${copied ? ' is-copied' : ''}`}
            onClick={() => void handleCopyCode()}
            aria-label={`Copy ${language || 'text'} code`}
          >
            {copied ? <Check size={12} aria-hidden="true" /> : <Copy size={12} aria-hidden="true" />}
            <span>{copied ? 'Copied' : 'Copy'}</span>
          </button>
        </span>
      </div>
      <pre>
        <code
          className={`hljs${language ? ` language-${language}` : ''}`}
          dangerouslySetInnerHTML={{ __html: highlighted }}
        />
      </pre>
    </div>
  );

  if (expanded && typeof document !== 'undefined') {
    return createPortal(
      <div
        className="aw-scrim"
        role="presentation"
        onMouseDown={(e) => {
          if (e.target === e.currentTarget) setExpanded(false);
        }}
      >
        <div
          className="aw-expand-modal"
          role="dialog"
          aria-modal="true"
          aria-label={`${language || 'text'} code viewer`}
        >
          {codeEl}
        </div>
      </div>,
      document.body,
    );
  }
  return codeEl;
};

type CalloutKind = 'note' | 'tip' | 'important' | 'warning' | 'caution';

const CALLOUT_META: Record<CalloutKind, { label: string; icon: React.FC<{ size?: number }> }> = {
  note: { label: 'Note', icon: Info },
  tip: { label: 'Tip', icon: Lightbulb },
  important: { label: 'Important', icon: Flame },
  warning: { label: 'Warning', icon: AlertTriangle },
  caution: { label: 'Caution', icon: ShieldAlert },
};

function detectCallout(
  children: React.ReactNode,
): { kind: CalloutKind; body: React.ReactNode[] } | null {
  const arr = React.Children.toArray(children).filter(
    (item) => !(typeof item === 'string' && !item.trim()),
  );
  if (arr.length === 0) return null;
  const first = arr[0];
  if (!React.isValidElement<{ children?: React.ReactNode }>(first)) return null;
  const firstText = extractNodeText(first.props.children);
  const match = firstText.match(/^\s*\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*([\s\S]*)$/i);
  if (!match) return null;
  const kind = match[1].toLowerCase() as CalloutKind;
  const remainder = match[2];
  const restBody: React.ReactNode[] = [];
  if (remainder && remainder.trim()) {
    restBody.push(<p key="callout-first">{remainder}</p>);
  }
  for (let i = 1; i < arr.length; i += 1) {
    restBody.push(arr[i]);
  }
  return { kind, body: restBody };
}

interface ParsedTodoItem {
  id: string;
  text: string;
  status: 'completed' | 'in_progress' | 'pending';
}

function extractLatestTodos(messages: ChatMessage[]): ParsedTodoItem[] {
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const runs = messages[i].toolRuns ?? [];
    for (let j = runs.length - 1; j >= 0; j -= 1) {
      const run = runs[j];
      if (!/todo/i.test(run.tool) || !run.output) continue;
      const trimmed = run.output.trim();
      if (trimmed.startsWith('[') || trimmed.startsWith('{')) {
        try {
          const parsed = JSON.parse(trimmed) as unknown;
          const list = Array.isArray(parsed)
            ? parsed
            : parsed && typeof parsed === 'object' && Array.isArray((parsed as { todos?: unknown[] }).todos)
              ? (parsed as { todos: unknown[] }).todos
              : [];
          const items: ParsedTodoItem[] = list
            .map((raw, idx) => {
              if (!raw || typeof raw !== 'object') return null;
              const obj = raw as Record<string, unknown>;
              const text = String(obj.content ?? obj.title ?? obj.task ?? obj.text ?? '').trim();
              if (!text) return null;
              const statusRaw = String(obj.status ?? 'pending').toLowerCase();
              const status: ParsedTodoItem['status'] =
                statusRaw === 'done' || statusRaw === 'completed'
                  ? 'completed'
                  : statusRaw === 'in_progress' || statusRaw === 'running'
                    ? 'in_progress'
                    : 'pending';
              return { id: String(obj.id ?? `todo-${idx}`), text, status };
            })
            .filter((x): x is ParsedTodoItem => x !== null);
          if (items.length > 0) return items;
        } catch {
          /* fall through to markdown checklist parsing */
        }
      }
      const lines = trimmed.split('\n');
      const items: ParsedTodoItem[] = [];
      for (let k = 0; k < lines.length; k += 1) {
        const match = lines[k].match(/^\s*[-*]\s*\[(x|X| |\/|-)\]\s+(.+)$/);
        if (!match) continue;
        const mark = match[1].toLowerCase();
        items.push({
          id: `todo-md-${k}`,
          text: match[2].trim(),
          status: mark === 'x' ? 'completed' : mark === '/' ? 'in_progress' : 'pending',
        });
      }
      if (items.length > 0) return items;
    }
  }
  return [];
}

function csvCell(value: string): string {
  const cleaned = value.replace(/\r?\n/g, ' ').trim();
  if (/[",]/.test(cleaned)) {
    return `"${cleaned.replace(/"/g, '""')}"`;
  }
  return cleaned;
}

function tableElementToCsv(table: HTMLTableElement): string {
  const rows = Array.from(table.querySelectorAll('tr'));
  return rows
    .map((row) =>
      Array.from(row.querySelectorAll('th, td'))
        .map((cell) => csvCell(cell.textContent ?? ''))
        .join(','),
    )
    .join('\n');
}

const MarkdownTable: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const tableRef = useRef<HTMLTableElement | null>(null);
  const [copiedCsv, setCopiedCsv] = useState(false);

  const handleCopyCsv = async () => {
    if (!tableRef.current) return;
    const csv = tableElementToCsv(tableRef.current);
    const ok = await copyText(csv);
    if (!ok) return;
    setCopiedCsv(true);
    window.setTimeout(() => setCopiedCsv(false), 1600);
  };

  const handleDownloadCsv = () => {
    if (!tableRef.current) return;
    downloadTextFile('table.csv', tableElementToCsv(tableRef.current), 'text/csv;charset=utf-8');
  };

  return (
    <div className="aw-table-wrap">
      <div className="aw-table-toolbar">
        <span className="aw-code-lang">table</span>
        <span className="aw-code-actions">
          <button
            type="button"
            className="aw-code-action"
            onClick={handleDownloadCsv}
            aria-label="Download table as CSV"
            title="Download CSV"
          >
            <Download size={12} aria-hidden="true" />
          </button>
          <button
            type="button"
            className={`aw-code-copy${copiedCsv ? ' is-copied' : ''}`}
            onClick={() => void handleCopyCsv()}
            aria-label="Copy table as CSV"
          >
            {copiedCsv ? <Check size={12} aria-hidden="true" /> : <Copy size={12} aria-hidden="true" />}
            <span>{copiedCsv ? 'Copied CSV' : 'Copy CSV'}</span>
          </button>
        </span>
      </div>
      <div className="aw-md-table">
        <table ref={tableRef}>{children}</table>
      </div>
    </div>
  );
};

function stripMarkdownForSpeech(markdown: string): string {
  return markdown
    .replace(/```[\s\S]*?```/g, ' code block omitted. ')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
    .replace(/^#+\s*/gm, '')
    .replace(/[*_~>]+/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

const SpeakButton: React.FC<{ content: string }> = ({ content }) => {
  const [speaking, setSpeaking] = useState(false);

  useEffect(
    () => () => {
      if (speaking && typeof window !== 'undefined' && 'speechSynthesis' in window) {
        try {
          window.speechSynthesis.cancel();
        } catch {
          /* ignore */
        }
      }
    },
    [speaking],
  );

  const toggleSpeak = () => {
    if (typeof window === 'undefined' || !('speechSynthesis' in window)) return;
    const synth = window.speechSynthesis;
    if (speaking) {
      synth.cancel();
      setSpeaking(false);
      return;
    }
    const clean = stripMarkdownForSpeech(content);
    if (!clean) return;
    synth.cancel();
    const utter = new SpeechSynthesisUtterance(clean);
    utter.onend = () => setSpeaking(false);
    utter.onerror = () => setSpeaking(false);
    setSpeaking(true);
    synth.speak(utter);
  };

  return (
    <button
      type="button"
      className={`aw-msg-action aw-tts-btn${speaking ? ' is-speaking' : ''}`}
      aria-label={speaking ? 'Stop reading aloud' : 'Read response aloud'}
      title={speaking ? 'Stop read-aloud' : 'Read aloud (TTS)'}
      onClick={toggleSpeak}
    >
      {speaking ? <VolumeX size={12} aria-hidden="true" /> : <Volume2 size={12} aria-hidden="true" />}
      <span>{speaking ? 'Stop' : 'Speak'}</span>
    </button>
  );
};

const DEFAULT_BOTTOM_THRESHOLD = 60;

const MarkdownBody: React.FC<{ content: string }> = ({ content }) => (
  <div className="aw-md">
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      components={{
        a: ({ href, children }) => (
          <a href={href} target="_blank" rel="noreferrer noopener">
            {children}
          </a>
        ),
        table: ({ children }) => <MarkdownTable>{children}</MarkdownTable>,
        blockquote: ({ children }) => {
          const callout = detectCallout(children);
          if (!callout) return <blockquote>{children}</blockquote>;
          const meta = CALLOUT_META[callout.kind];
          const Icon = meta.icon;
          return (
            <div className={`aw-callout aw-callout-${callout.kind}`} role="note">
              <div className="aw-callout-head">
                <Icon size={14} />
                <span>{meta.label}</span>
              </div>
              {callout.body.length > 0 ? <div className="aw-callout-body">{callout.body}</div> : null}
            </div>
          );
        },
        input: ({ type, checked }) => {
          if (type !== 'checkbox') return null;
          return (
            <input
              type="checkbox"
              checked={Boolean(checked)}
              readOnly
              className="aw-md-checkbox"
              aria-label={checked ? 'Completed task' : 'Pending task'}
            />
          );
        },
        pre: ({ children }) => {
          const child = Array.isArray(children) ? children[0] : children;
          if (React.isValidElement<{ className?: string; children?: React.ReactNode }>(child)) {
            const match = (child.props.className ?? '').match(/language-([\w+-]+)/);
            const raw = extractNodeText(child.props.children).replace(/\n$/, '');
            return <CodeBlock language={match?.[1] ?? 'text'} code={raw} />;
          }
          const raw = extractNodeText(children).replace(/\n$/, '');
          return <CodeBlock language="text" code={raw} />;
        },
      }}
    >
      {content}
    </ReactMarkdown>
  </div>
);

/* ── Activity timeline (opencode-style rows) ──────────────────────────────── */

interface TimelineThought {
  kind: 'thought';
  id: string;
  text: string;
  durationMs?: number;
  startedAt?: number;
  active?: boolean;
}

interface TimelineTool {
  kind: 'tool';
  id: string;
  run: ToolRun;
}

type TimelineItem = TimelineThought | TimelineTool;

const TOOL_STATUS_LABELS: Record<ToolRun['status'], string> = {
  running: 'Running',
  success: 'Done',
  error: 'Failed',
  awaiting: 'Awaiting approval',
  stopped: 'Stopped',
};

function cloneActivity(entries: ActivityEntry[]): ActivityEntry[] {
  return entries.map((entry) => ({ ...entry }));
}

function toolPathFromSummary(summary: string): string | null {
  const match =
    summary.match(/(?:path|file|filepath|file_path|target|filename)\s*=\s*"([^"]+)"/i) ??
    summary.match(/(?:path|file|target)\s*=\s*'([^']+)'/i);
  return match?.[1] ?? null;
}

function describeToolActivity(run: ToolRun): { arrow: '→' | '←'; label: string } {
  const name = run.tool;
  const summary = run.summary.trim();
  const normalized = name.toLowerCase();
  const isEdit =
    /(^|_)(edit|write|patch|delete|remove|create|rename|move|save|update)/i.test(name) ||
    normalized === 'apply_patch';
  if (isEdit) {
    const target = toolPathFromSummary(summary);
    return {
      arrow: '←',
      label: target ? `Edit ${target}` : `Edit${summary ? `: ${summary}` : ''}`,
    };
  }
  if (/(^|_)(run|exec|execute|shell)/i.test(name)) {
    return { arrow: '→', label: summary ? `Ran: ${summary}` : 'Ran' };
  }
  const isExplore =
    /(^|_)(read|grep|search|inspect|list|scan|query|profile|status|log|trace|recall|find|web|ci|git)/i.test(
      name,
    );
  if (isExplore) {
    if (normalized === 'read_file') return { arrow: '→', label: 'Explored: 1 read' };
    return { arrow: '→', label: summary ? `Explored: ${summary}` : 'Explored' };
  }
  return { arrow: '→', label: summary ? `${name}: ${summary}` : name };
}

function buildActivityTimeline(
  message: ChatMessage,
  thinkingText: string,
  thinkingLive: boolean,
): TimelineItem[] {
  const runs = message.toolRuns ?? [];
  const runsById = new Map(runs.map((run) => [run.id, run]));
  const seenRuns = new Set<string>();
  const items: TimelineItem[] = [];

  for (const entry of message.activity ?? []) {
    if (entry.kind === 'thought') {
      const cleaned = formatReasoningPreview(entry.text);
      if (cleaned || entry.active) {
        items.push({
          kind: 'thought',
          id: entry.id,
          text: cleaned,
          durationMs: entry.durationMs,
          startedAt: entry.startedAt,
          active: entry.active,
        });
      }
      continue;
    }
    const run = runsById.get(entry.runId);
    if (run && !seenRuns.has(run.id)) {
      items.push({ kind: 'tool', id: entry.id, run });
      seenRuns.add(run.id);
    }
  }

  if (!items.some((item) => item.kind === 'thought') && (thinkingText || thinkingLive)) {
    items.unshift({
      kind: 'thought',
      id: `${message.id}-thought`,
      text: thinkingText,
      durationMs: message.thinkingDurationMs,
      active: thinkingLive,
    });
  }

  if (thinkingLive && !items.some((item) => item.kind === 'thought' && item.active)) {
    items.push({
      kind: 'thought',
      id: `${message.id}-live-thought`,
      text: thinkingText,
      active: true,
    });
  }

  for (const run of runs) {
    if (seenRuns.has(run.id)) continue;
    items.push({ kind: 'tool', id: run.id, run });
  }
  return items;
}

const ThoughtActivityRow: React.FC<{
  text: string;
  durationMs?: number;
  startedAt?: number;
  active?: boolean;
}> = ({ text, durationMs, startedAt, active = false }) => {
  const [open, setOpen] = useState(active);
  const prevActiveRef = useRef(active);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (prevActiveRef.current === active) return;
    prevActiveRef.current = active;
    setOpen(active);
  }, [active]);

  useEffect(() => {
    if (!active) return undefined;
    setNow(Date.now());
    const id = window.setInterval(() => setNow(Date.now()), 120);
    return () => window.clearInterval(id);
  }, [active]);

  const elapsed = active && startedAt !== undefined ? Math.max(0, now - startedAt) : undefined;
  const resolvedDuration = active ? (elapsed ?? durationMs) : durationMs;
  const durationLabel = formatActivityDuration(resolvedDuration);
  const shown = text.trim();

  return (
    <div
      className={`aw-activity-item is-thought${active ? ' is-active' : ''}${
        open ? ' is-open' : ''
      }`}
    >
      <button
        type="button"
        className="aw-activity-row is-thought"
        aria-expanded={open}
        onClick={() => setOpen((prev) => !prev)}
      >
        <span className="aw-activity-symbol" aria-hidden="true">
          +
        </span>
        <span className="aw-activity-label">Thought</span>
        {durationLabel ? (
          <>
            <span className="aw-activity-separator" aria-hidden="true">
              ·
            </span>
            <span className="aw-activity-duration">{durationLabel}</span>
          </>
        ) : null}
        <ChevronRight size={13} className="aw-activity-chevron" aria-hidden="true" />
      </button>
      <div className="aw-activity-body is-thought" hidden={!open}>
        {shown ? (
          <p className="aw-activity-text">{shown}</p>
        ) : (
          <p className="aw-activity-text is-placeholder">Reasoning about your request…</p>
        )}
      </div>
    </div>
  );
};

const ToolActivityRow: React.FC<{ run: ToolRun }> = ({ run }) => {
  const [open, setOpen] = useState(false);
  const { arrow, label } = describeToolActivity(run);
  const statusLabel = TOOL_STATUS_LABELS[run.status];
  const showStatus = run.status !== 'success';
  const durationLabel =
    run.durationMs !== undefined ? formatActivityDuration(run.durationMs) : '';

  return (
    <div
      className={`aw-activity-item is-tool is-${run.status}${open ? ' is-open' : ''}`}
    >
      <button
        type="button"
        className="aw-activity-row is-tool"
        aria-expanded={open}
        onClick={() => setOpen((prev) => !prev)}
      >
        <span className="aw-activity-symbol" aria-hidden="true">
          {arrow}
        </span>
        <span className="aw-activity-label">{label}</span>
        {showStatus ? (
          <span className={`aw-activity-status is-${run.status}`}>{statusLabel}</span>
        ) : null}
        <ChevronRight size={13} className="aw-activity-chevron" aria-hidden="true" />
      </button>
      <div className="aw-activity-body" hidden={!open}>
        <div className="aw-activity-detail-head">
          <span className={`aw-activity-detail-state is-${run.status}`}>{statusLabel}</span>
          <span>
            {run.tool}
            {durationLabel ? ` · ${durationLabel}` : ''}
          </span>
        </div>
        {run.summary ? <p className="aw-activity-summary">{run.summary}</p> : null}
        {run.output ? (
          (() => {
            const treeData = extractTreeFromToolOutput(run.tool, run.output);
            if (treeData) {
              return (
                <DirectoryTreeCard
                  raw={treeData.raw}
                  nodes={treeData.nodes}
                  title={/directory_tree/i.test(run.tool) ? 'Directory tree' : run.tool}
                />
              );
            }
            return <pre className="aw-activity-output">{run.output}</pre>;
          })()
        ) : (
          <p className="aw-activity-pending">No output captured yet.</p>
        )}
      </div>
    </div>
  );
};

const ActivityTimeline: React.FC<{
  message: ChatMessage;
  thinkingText: string;
  thinkingLive: boolean;
}> = ({ message, thinkingText, thinkingLive }) => {
  const items = useMemo(
    () => buildActivityTimeline(message, thinkingText, thinkingLive),
    [message, thinkingText, thinkingLive],
  );
  if (items.length === 0) return null;
  return (
    <div className="aw-activity" aria-label="Agent activity">
      {items.map((item) =>
        item.kind === 'thought' ? (
          <ThoughtActivityRow
            key={item.id}
            text={item.text}
            durationMs={item.durationMs}
            startedAt={item.startedAt}
            active={item.active}
          />
        ) : (
          <ToolActivityRow key={item.id} run={item.run} />
        ),
      )}
    </div>
  );
};

/* ── Working indicator ────────────────────────────────────────────────────── */

const WorkingIndicator: React.FC<{ phase?: StreamPhase | null }> = ({ phase }) => (
  <div
    className={`aw-working is-${phase ?? 'thinking'}`}
    role="status"
    aria-live="polite"
  >
    <span className="aw-working-orb" aria-hidden="true">
      <Loader2 size={15} className="aw-spin" />
    </span>
    <span className="aw-working-main">
      <span className="aw-working-label">{phaseLabel(phase)}</span>
      <span className="aw-working-dots aw-typing" aria-label="Assistant is typing">
        <span />
        <span />
        <span />
      </span>
    </span>
    <span className="aw-working-shimmer" aria-hidden="true" />
  </div>
);

/* ── Message bubbles ──────────────────────────────────────────────────────── */

const MessageBubble: React.FC<{
  message: ChatMessage;
  defaultAgentId: AgentId;
  agents: AgentConfig[];
  onCopy: (content: string) => Promise<boolean>;
  onRedo?: (messageId: string) => void;
  redoDisabled?: boolean;
  streamPhase?: StreamPhase | null;
  ephemeralError?: boolean;
}> = ({
  message,
  defaultAgentId,
  agents,
  onCopy,
  onRedo,
  redoDisabled = false,
  streamPhase = null,
  ephemeralError = false,
}) => {
  const [copied, setCopied] = useState(false);
  const copyTimerRef = useRef<number | null>(null);

  useEffect(
    () => () => {
      if (copyTimerRef.current) window.clearTimeout(copyTimerRef.current);
    },
    [],
  );

  const handleCopy = async (content: string) => {
    const ok = await onCopy(content);
    if (!ok) return;
    setCopied(true);
    if (copyTimerRef.current) window.clearTimeout(copyTimerRef.current);
    copyTimerRef.current = window.setTimeout(() => {
      copyTimerRef.current = null;
      setCopied(false);
    }, 1600);
  };

  if (message.role === 'user') {
    return (
      <article className="aw-msg aw-msg-user">
        <div className="aw-msg-user-col">
          <div className="aw-bubble aw-bubble-user">
            {message.attachments && message.attachments.length > 0 ? (
              <div className="aw-msg-attachments">
                {message.attachments.map((file) => (
                  <span className="aw-attachment-pill" key={file.id}>
                    <FileText size={12} aria-hidden="true" />
                    <span>{file.name}</span>
                    <em>{formatBytes(file.size)}</em>
                  </span>
                ))}
              </div>
            ) : null}
            <p className="aw-user-text">{message.content}</p>
          </div>
          <time
            className="aw-msg-time aw-msg-time-user"
            dateTime={message.createdAt}
            title={formatFullDateTime(message.createdAt)}
          >
            {formatClock(message.createdAt)}
          </time>
          <div className="aw-msg-actions aw-msg-actions-user">
            <button
              type="button"
              className={`aw-msg-action${copied ? ' is-copied' : ''}`}
              onClick={() => void handleCopy(message.content)}
              aria-label="Copy prompt"
            >
              {copied ? (
                <Check size={12} aria-hidden="true" />
              ) : (
                <Copy size={12} aria-hidden="true" />
              )}
              <span>{copied ? 'Copied' : 'Copy'}</span>
            </button>
          </div>
        </div>
      </article>
    );
  }

  const agent = agentById(agents, message.agentId ?? defaultAgentId);
  const hasContent = Boolean(message.content);
  const effectivePhase: StreamPhase | null = message.streaming
    ? streamPhase ?? 'thinking'
    : null;
  const thinkingLive = Boolean(message.streaming) && effectivePhase === 'thinking';
  const thinkingPreview = formatReasoningPreview(message.thinking);

  return (
    <article className="aw-msg aw-msg-assistant">
      <AgentMark agentId={agent.id} agents={agents} size="sm" />
      <div className="aw-msg-col">
        <div className="aw-msg-head">
          <span className="aw-msg-author">{agent.name}</span>
          <time
            className="aw-msg-time"
            dateTime={message.createdAt}
            title={formatFullDateTime(message.createdAt)}
          >
            {formatClock(message.createdAt)}
          </time>
          {message.streaming ? (
            <span className="aw-msg-live">
              <i aria-hidden="true" />
              {phaseLabel(effectivePhase)}
            </span>
          ) : null}
        </div>

        <ActivityTimeline
          message={message}
          thinkingText={thinkingPreview}
          thinkingLive={thinkingLive}
        />

        {hasContent ? (
          <div className={`aw-bubble aw-bubble-assistant${message.streaming ? ' is-streaming' : ''}`}>
            <MarkdownBody content={message.content} />
            {message.streaming ? <span className="aw-stream-caret" aria-hidden="true" /> : null}
          </div>
        ) : message.streaming ? (
          <WorkingIndicator phase={effectivePhase} />
        ) : null}

        {message.streaming && hasContent ? (
          <div className="aw-working-inline" role="status" aria-live="polite">
            <Loader2 size={12} className="aw-spin" aria-hidden="true" />
            <span>{phaseLabel(effectivePhase)}</span>
          </div>
        ) : null}

        {hasContent && !message.streaming && ephemeralError ? (
          <div className="aw-ephemeral-banner" role="note">
            <span>Not saved to history · transient provider error</span>
            {onRedo ? (
              <button
                type="button"
                className="aw-ephemeral-retry"
                disabled={redoDisabled}
                onClick={() => onRedo(message.id)}
              >
                <RefreshCw size={11} aria-hidden="true" />
                Retry
              </button>
            ) : null}
          </div>
        ) : null}

        {hasContent && !message.streaming ? (
          <div className="aw-msg-actions">
            <button
              type="button"
              className={`aw-msg-action${copied ? ' is-copied' : ''}`}
              onClick={() => void handleCopy(message.content)}
              aria-label="Copy message"
            >
              {copied ? (
                <Check size={12} aria-hidden="true" />
              ) : (
                <Copy size={12} aria-hidden="true" />
              )}
              <span>{copied ? 'Copied' : 'Copy'}</span>
            </button>
            {onRedo ? (
              <button
                type="button"
                className="aw-msg-action aw-msg-action-redo"
                aria-label="Redo response"
                title="Regenerate this response"
                disabled={redoDisabled}
                onClick={() => onRedo(message.id)}
              >
                <RefreshCw size={12} aria-hidden="true" />
                <span>Redo</span>
              </button>
            ) : null}
            <SpeakButton content={message.content} />
            <span className="aw-msg-stats-pill">
              {(() => {
                const words = message.content.trim().split(/\s+/).filter(Boolean).length;
                const fences = Math.floor((message.content.match(/```/g) ?? []).length / 2);
                return fences > 0 ? `${words}w · ${fences} block${fences === 1 ? '' : 's'}` : `${words}w`;
              })()}
            </span>
          </div>
        ) : null}
      </div>
    </article>
  );
};

/* ── Conversation list item ───────────────────────────────────────────────── */

interface ConversationItemProps {
  conversation: Conversation;
  agent: AgentConfig;
  agents: AgentConfig[];
  active: boolean;
  selectMode: boolean;
  bulkSelected: boolean;
  renaming: boolean;
  renameDraft: string;
  onSelect: () => void;
  onToggleBulk: () => void;
  onRenameStart: () => void;
  onRenameChange: (value: string) => void;
  onRenameCommit: () => void;
  onRenameCancel: () => void;
  onTogglePin: () => void;
  onDuplicate: () => void;
  onDelete: () => void;
}

const ConversationItem: React.FC<ConversationItemProps> = ({
  conversation,
  agent,
  agents,
  active,
  selectMode,
  bulkSelected,
  renaming,
  renameDraft,
  onSelect,
  onToggleBulk,
  onRenameStart,
  onRenameChange,
  onRenameCommit,
  onRenameCancel,
  onTogglePin,
  onDuplicate,
  onDelete,
}) => {
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useDismissable<HTMLDivElement>(menuOpen, () => setMenuOpen(false));
  const cancelledRef = useRef(false);
  const streaming = conversation.messages.some((msg) => msg.streaming);

  return (
    <article
      className={`aw-conv-item${active && !selectMode ? ' is-active' : ''}${
        bulkSelected ? ' is-checked' : ''
      }${menuOpen ? ' has-menu' : ''}`}
    >
      {renaming ? (
        <div className="aw-conv-rename-row">
          <input
            className="aw-input aw-conv-rename-input"
            value={renameDraft}
            onChange={(event) => {
              cancelledRef.current = false;
              onRenameChange(event.target.value);
            }}
            onFocus={(event) => event.currentTarget.select()}
            onKeyDown={(event) => {
              if (event.key === 'Enter') {
                event.preventDefault();
                event.currentTarget.blur();
              } else if (event.key === 'Escape') {
                event.preventDefault();
                event.stopPropagation();
                cancelledRef.current = true;
                event.currentTarget.blur();
              }
            }}
            onBlur={() => {
              if (cancelledRef.current) {
                cancelledRef.current = false;
                onRenameCancel();
              } else {
                onRenameCommit();
              }
            }}
            aria-label="Conversation title"
            maxLength={80}
            autoFocus
          />
        </div>
      ) : (
        <button
          type="button"
          className="aw-conv-select"
          onClick={selectMode ? onToggleBulk : onSelect}
          aria-current={active ? 'true' : undefined}
          aria-pressed={selectMode ? bulkSelected : undefined}
        >
          {selectMode ? (
            <span className={`aw-check${bulkSelected ? ' is-checked' : ''}`} aria-hidden="true">
              {bulkSelected ? <Check size={11} /> : null}
            </span>
          ) : null}
          <span className="aw-conv-title">{conversation.title}</span>
          <span className="aw-conv-meta">
            <span className="aw-agent-chip" data-agent={agent.id}>
              <AgentMark agentId={agent.id} agents={agents} size="xs" />
              <span>{agent.name}</span>
            </span>
            <span className="aw-conv-meta-right">
              {conversation.pinned ? <Pin size={11} aria-hidden="true" /> : null}
              {streaming ? <span className="aw-conv-live" aria-hidden="true" /> : null}
              <time
                dateTime={conversation.updatedAt}
                title={formatFullDateTime(conversation.updatedAt)}
              >
                {formatListTime(conversation.updatedAt)}
              </time>
            </span>
          </span>
        </button>
      )}

      {!renaming && !selectMode ? (
        <div className="aw-conv-menu-wrap" ref={menuRef}>
          <button
            type="button"
            className="aw-conv-more"
            aria-label={`Actions for ${conversation.title}`}
            aria-haspopup="menu"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen((prev) => !prev)}
          >
            <MoreHorizontal size={15} aria-hidden="true" />
          </button>
          {menuOpen ? (
            <div className="aw-menu aw-conv-menu" role="menu">
              <button
                type="button"
                role="menuitem"
                className="aw-menu-item"
                onClick={() => {
                  setMenuOpen(false);
                  onRenameStart();
                }}
              >
                <Pencil size={14} aria-hidden="true" />
                <span>Rename</span>
              </button>
              <button
                type="button"
                role="menuitem"
                className="aw-menu-item"
                onClick={() => {
                  setMenuOpen(false);
                  onTogglePin();
                }}
              >
                {conversation.pinned ? (
                  <PinOff size={14} aria-hidden="true" />
                ) : (
                  <Pin size={14} aria-hidden="true" />
                )}
                <span>{conversation.pinned ? 'Unpin' : 'Pin to top'}</span>
              </button>
              <button
                type="button"
                role="menuitem"
                className="aw-menu-item"
                onClick={() => {
                  setMenuOpen(false);
                  onDuplicate();
                }}
              >
                <Copy size={14} aria-hidden="true" />
                <span>Duplicate</span>
              </button>
              <div className="aw-menu-sep" />
              <button
                type="button"
                role="menuitem"
                className="aw-menu-item is-danger"
                onClick={() => {
                  setMenuOpen(false);
                  onDelete();
                }}
              >
                <Trash2 size={14} aria-hidden="true" />
                <span>Delete</span>
              </button>
            </div>
          ) : null}
        </div>
      ) : null}
    </article>
  );
};

/* ── Workspace ────────────────────────────────────────────────────────────── */

export interface ConversationWorkspaceProps {
  routeSessionId?: string | null;
  onRouteSessionChange?: (sessionId: string | null) => void;
}

interface ActiveStreamEntry {
  convId: string;
  msgId: string;
  abort: AbortController | null;
  timers: number[];
}

export const ConversationWorkspace: React.FC<ConversationWorkspaceProps> = ({
  routeSessionId = null,
  onRouteSessionChange,
}) => {
  const toast = useToast();
  const liveApi = liveWorkspaceApi();
  const hasLiveHistory =
    typeof liveApi.getConversations === 'function' && typeof liveApi.getConversation === 'function';
  const hasLiveCreate = typeof liveApi.createConversation === 'function';
  const hasLiveStream = typeof liveApi.streamChatEvents === 'function';
  const liveHistoryMode =
    hasLiveHistory || hasLiveCreate || typeof liveApi.deleteConversation === 'function';
  const [agents] = useStoredState<AgentConfig[]>(STORAGE_KEYS.agents, SEED_AGENTS);
  const [conversations, setConversations] = useStoredState<Conversation[]>(
    STORAGE_KEYS.conversations,
    () => SEED_CONVERSATIONS,
  );
  const conversationsRef = useRef(conversations);
  const localMutationRef = useRef(false);
  const deletedConversationIdsRef = useRef<Set<string>>(new Set());
  useEffect(() => {
    conversationsRef.current = conversations;
  }, [conversations]);
  const [selectedId, setSelectedId] = useState<string>(() => {
    if (routeSessionId) return routeSessionId;
    if (typeof window === 'undefined') return SEED_CONVERSATIONS[0].id;
    try {
      const raw = window.localStorage.getItem(SELECTED_KEY);
      if (raw) {
        const parsed: unknown = JSON.parse(raw);
        if (typeof parsed === 'string') return parsed;
      }
    } catch {
      /* ignore */
    }
    return SEED_CONVERSATIONS[0].id;
  });
  const selectedIdRef = useRef(selectedId);
  const routeSessionIdRef = useRef(routeSessionId);
  useEffect(() => {
    routeSessionIdRef.current = routeSessionId;
  }, [routeSessionId]);

  useEffect(() => {
    selectedIdRef.current = selectedId;
    const raw = JSON.stringify(selectedId);
    try {
      window.localStorage.setItem(SELECTED_KEY, raw);
    } catch {
      /* storage unavailable */
    }
    notifyWorkspaceStorageChange(SELECTED_KEY, raw);
  }, [selectedId]);

  useEffect(() => {
    if (typeof window === 'undefined') return undefined;
    return subscribeWorkspaceHydration((key, raw) => {
      if (key !== SELECTED_KEY || raw === null) return;
      try {
        const parsed: unknown = JSON.parse(raw);
        if (typeof parsed === 'string') setSelectedId(parsed);
      } catch {
        /* ignore malformed hydrated selection */
      }
    });
  }, []);

  /* Repair persisted state from an interrupted stream on mount. */
  useEffect(() => {
    setConversations((prev) => {
      if (!Array.isArray(prev)) return SEED_CONVERSATIONS;
      let changed = false;
      const next = prev.map((conv) => {
        if (!conv || !Array.isArray(conv.messages)) {
          changed = true;
          return { ...conv, messages: [] as ChatMessage[] };
        }
        let msgChanged = false;
        const messages = conv.messages.map((msg) => {
          const hasRunning = (msg.toolRuns ?? []).some((run) => run.status === 'running');
          if (!msg.streaming && !hasRunning) return msg;
          msgChanged = true;
          return {
            ...msg,
            streaming: false,
            toolRuns: msg.toolRuns?.map((run) =>
              run.status === 'running' ? { ...run, status: 'stopped' as const } : run,
            ),
          };
        });
        if (!msgChanged) return conv;
        changed = true;
        return { ...conv, messages };
      });
      return changed ? next : prev;
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /* Sync deep-linked /chat/:sessionId into conversations (loads backend history or creates session). */
  useEffect(() => {
    if (!routeSessionId) return;
    setSelectedId(routeSessionId);
    const exists = conversationsRef.current.some((conv) => conv.id === routeSessionId);
    if (!exists) {
      const now = nowIso();
      setConversations((prev) => {
        if (prev.some((conv) => conv.id === routeSessionId)) return prev;
        return [
          {
            id: routeSessionId,
            title: 'New conversation',
            agentId: 'main',
            createdAt: now,
            updatedAt: now,
            messages: [],
          },
          ...prev,
        ];
      });
    }
    if (hasLiveHistory) {
      const live = liveWorkspaceApi();
      let alive = true;
      void Promise.resolve()
        .then(() => live.getConversation!(routeSessionId))
        .then((detail) => {
          if (!alive || !detail?.conversation) return;
          const msgs = (detail.messages ?? [])
            .filter((msg) => msg.role === 'user' || msg.role === 'assistant')
            .map((msg) => ({
              id: msg.id,
              role: msg.role as 'user' | 'assistant',
              content: msg.content ?? '',
              createdAt: msg.created_at || nowIso(),
              ...(msg.role === 'assistant' ? { agentId: 'main' as AgentId } : {}),
            }));
          if (msgs.length === 0) return;
          setConversations((prev) =>
            prev.map((conv) => {
              if (conv.id !== routeSessionId || conv.messages.length > 0) return conv;
              return {
                ...conv,
                title: detail.conversation.title || conv.title,
                messages: msgs,
                updatedAt: detail.conversation.updated_at || conv.updatedAt,
              };
            }),
          );
        })
        .catch(() => {
          /* new session not stored on backend yet — optimistic session stays ready */
        });
      return () => {
        alive = false;
      };
    }
    return undefined;
  }, [hasLiveHistory, routeSessionId, setConversations]);

  /* Hydrate conversations from the backend's durable history store. */
  useEffect(() => {
    if (!hasLiveHistory) return undefined;
    const live = liveWorkspaceApi();
    let alive = true;
    const hydrate = async () => {
      try {
        const listed = await live.getConversations!();
        if (!alive) return;
        const sessions = Array.isArray(listed?.conversations) ? listed.conversations : [];
        const detailed = await Promise.all(
          sessions.map(async (session) => {
            try {
              const detail = await live.getConversation!(session.id);
              return { session, messages: detail?.messages ?? [] };
            } catch {
              return { session, messages: [] as LiveSessionMessage[] };
            }
          }),
        );
        if (!alive || localMutationRef.current) return;
        const known = conversationsRef.current;
        const mapped: Conversation[] = detailed
          .map(({ session, messages }) => {
            const local = known.find((conv) => conv.id === session.id);
            const agentId: AgentId = local?.agentId ?? 'main';
            return {
              id: session.id,
              title: session.title || 'Untitled conversation',
              agentId,
              createdAt: session.created_at || nowIso(),
              updatedAt: session.updated_at || session.created_at || nowIso(),
              ...(local?.pinned ? { pinned: true } : {}),
              messages: messages
                .filter((msg) => msg.role === 'user' || msg.role === 'assistant')
                .map((msg) => ({
                  id: msg.id,
                  role: msg.role as 'user' | 'assistant',
                  content: msg.content ?? '',
                  createdAt: msg.created_at || nowIso(),
                  ...(msg.role === 'assistant' ? { agentId } : {}),
                })),
            };
          })
          .sort(
            (a, b) => new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime(),
          );
        const deepLink = routeSessionIdRef.current;
        const merged =
          deepLink && !mapped.some((conv) => conv.id === deepLink)
            ? [
                known.find((conv) => conv.id === deepLink) ?? {
                  id: deepLink,
                  title: 'New conversation',
                  agentId: 'main' as AgentId,
                  createdAt: nowIso(),
                  updatedAt: nowIso(),
                  messages: [] as ChatMessage[],
                },
                ...mapped,
              ]
            : mapped;
        setConversations(merged);
        const current = deepLink || selectedIdRef.current;
        if (merged.length > 0 && !merged.some((conv) => conv.id === current)) {
          setSelectedId(merged[0].id);
        } else if (merged.length === 0) {
          setSelectedId('');
        }
      } catch {
        /* backend unavailable: keep local seeded conversations */
      }
    };
    void hydrate();
    return () => {
      alive = false;
    };
  }, [hasLiveHistory, setConversations]);

  const [agentFilter, setAgentFilter] = useState<'all' | string>('all');
  const [filterOpen, setFilterOpen] = useState(false);
  const filterRef = useDismissable<HTMLDivElement>(filterOpen, () => setFilterOpen(false));

  const [selectMode, setSelectMode] = useState(false);
  const [bulkSelected, setBulkSelected] = useState<string[]>([]);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameDraft, setRenameDraft] = useState('');
  const [deleteRequest, setDeleteRequest] = useState<{ ids: string[] } | null>(null);
  const [mobileListOpen, setMobileListOpen] = useState(false);

  const [input, setInput] = useState('');
  const [attachments, setAttachments] = useState<MessageAttachment[]>([]);
  const [sttLanguage, setSttLanguage] = useStoredState<string>('nexus_aw_stt_lang', 'en-IN');
  const [sttAutoSend, setSttAutoSend] = useState(false);
  const [sttInterim, setSttInterim] = useState('');
  const [sttElapsedSec, setSttElapsedSec] = useState(0);
  const [sttBackendLabel, setSttBackendLabel] = useState<string | null>(null);
  const sttAutoSendRef = useRef(false);
  sttAutoSendRef.current = sttAutoSend;
  const submitMessageRef = useRef<(override?: string) => void>(() => {});
  const isStreamingHereRef = useRef(false);
  const voice = useVoiceInput({
    language: sttLanguage,
    onInterim: (partial) => setSttInterim(partial),
    onFinal: (phrase) => {
      const cleaned = phrase.trim();
      setSttInterim('');
      if (!cleaned) return;
      if (sttAutoSendRef.current && !isStreamingHereRef.current) {
        submitMessageRef.current(cleaned);
        return;
      }
      setInput((prev) => {
        const next = prev.trim() ? `${prev.trim()} ${cleaned}` : cleaned;
        if (selectedIdRef.current) draftsRef.current[selectedIdRef.current] = next;
        return next;
      });
    },
  });
  const isVoiceActive = voice.state === 'listening' || voice.state === 'starting';

  useEffect(() => {
    let alive = true;
    const client = api as unknown as {
      getAudioStatus?: () => Promise<{ stt?: { engine?: string; backend?: string } }>;
    };
    if (typeof client.getAudioStatus !== 'function') return undefined;
    client
      .getAudioStatus()
      .then((res) => {
        if (alive && res?.stt?.engine) setSttBackendLabel(res.stt.engine);
      })
      .catch(() => {
        /* leave unset when offline */
      });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (!isVoiceActive) {
      setSttElapsedSec(0);
      return undefined;
    }
    const startedAt = Date.now();
    const timer = window.setInterval(() => {
      setSttElapsedSec(Math.floor((Date.now() - startedAt) / 1000));
    }, 500);
    return () => window.clearInterval(timer);
  }, [isVoiceActive]);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);
  const messagesRef = useRef<HTMLDivElement | null>(null);
  const atBottomRef = useRef(true);
  const [showScrollBottom, setShowScrollBottom] = useState(false);
  const [todoOpen, setTodoOpen] = useState(false);
  const [chatFindOpen, setChatFindOpen] = useState(false);
  const [chatFindQuery, setChatFindQuery] = useState('');
  const [exportOpen, setExportOpen] = useState(false);
  const todoWrapRef = useDismissable<HTMLDivElement>(todoOpen, () => setTodoOpen(false));
  const exportWrapRef = useDismissable<HTMLDivElement>(exportOpen, () => setExportOpen(false));
  const pendingFocusRef = useRef(false);

  const [sideOpen, setSideOpen] = useState(false);
  const [sideMessages, setSideMessages] = useState<
    Array<{ id: string; role: 'user' | 'assistant'; content: string }>
  >([]);
  const [sideInput, setSideInput] = useState('');
  const [sideBusy, setSideBusy] = useState(false);
  const sideTimerRef = useRef<number | null>(null);
  const sideScrollRef = useRef<HTMLDivElement | null>(null);

  const [modelId, setModelId] = useStoredState<string>(STORAGE_KEYS.model, MODEL_OPTIONS[0].id);
  const [liveModels, setLiveModels] = useState<ModelOption[] | null>(null);
  const [modelHealthById, setModelHealthById] = useState<Record<string, ModelHealthInfo>>({});
  const [modelHealthFilter, setModelHealthFilter] = useState<'all' | 'healthy'>('all');
  const [ephemeralErrorIds, setEphemeralErrorIds] = useState<Set<string>>(() => new Set());
  const [slashIndex, setSlashIndex] = useState(0);
  const [modelsRefreshing, setModelsRefreshing] = useState(false);
  const [modelQuery, setModelQuery] = useState('');
  const modelOptions = liveModels ?? MODEL_OPTIONS;
  const filteredModelOptions = useMemo(() => {
    const q = modelQuery.trim().toLowerCase();
    return modelOptions.filter((option) => {
      if (modelHealthFilter === 'healthy') {
        const h = modelHealthById[option.id];
        if (h && (h.is_open || h.status === 'open')) return false;
      }
      if (!q) return true;
      return `${option.name} ${option.id} ${option.provider} ${option.description} ${option.context}`
        .toLowerCase()
        .includes(q);
    });
  }, [modelOptions, modelQuery, modelHealthFilter, modelHealthById]);
  const effectiveModelId = useMemo(() => {
    if (!liveModels || liveModels.length === 0) return modelId;
    if (modelId === 'nexus-auto' && liveModels.some((option) => option.id === 'auto')) {
      return 'auto';
    }
    if (liveModels.some((option) => option.id === modelId)) return modelId;
    return liveModels.find((option) => option.id === 'auto')?.id ?? liveModels[0].id;
  }, [liveModels, modelId]);
  const selectedModel =
    modelOptions.find((option) => option.id === effectiveModelId) ??
    modelById(effectiveModelId);
  const requestModelForSend = useCallback((): string | undefined => {
    if (liveModels && liveModels.length > 0) {
      return liveModels.some((option) => option.id === effectiveModelId)
        ? effectiveModelId
        : undefined;
    }
    return SEEDED_MODEL_IDS.has(effectiveModelId) ? undefined : effectiveModelId;
  }, [effectiveModelId, liveModels]);
  const [modelOpen, setModelOpen] = useState(false);
  const modelTriggerRef = useRef<HTMLButtonElement | null>(null);
  const modelMenuRef = useRef<HTMLDivElement | null>(null);
  const [modelMenuPos, setModelMenuPos] = useState<{
    left: number;
    top?: number;
    bottom?: number;
    maxHeight: number;
    width: number;
  } | null>(null);

  const recomputeModelMenuPos = useCallback(() => {
    const trigger = modelTriggerRef.current;
    if (!trigger) return;
    const rect = trigger.getBoundingClientRect();
    const vw = window.innerWidth || 1280;
    const vh = window.innerHeight || 720;
    const margin = 12;
    const width = Math.min(390, Math.max(280, vw - margin * 2));
    const left = Math.max(margin, Math.min(rect.left, vw - width - margin));
    const spaceAbove = rect.top - margin - 8;
    const spaceBelow = vh - rect.bottom - margin - 8;
    if (spaceAbove >= 220 || spaceAbove >= spaceBelow) {
      setModelMenuPos({
        left,
        bottom: Math.max(margin, vh - rect.top + 8),
        maxHeight: Math.max(180, Math.min(460, spaceAbove)),
        width,
      });
    } else {
      setModelMenuPos({
        left,
        top: Math.max(margin, rect.bottom + 8),
        maxHeight: Math.max(180, Math.min(460, spaceBelow)),
        width,
      });
    }
  }, []);

  useEffect(() => {
    if (!modelOpen) {
      setModelQuery('');
      return undefined;
    }
    recomputeModelMenuPos();
    const onPointerDown = (event: MouseEvent) => {
      const target = event.target as Node;
      if (modelTriggerRef.current?.contains(target)) return;
      if (modelMenuRef.current?.contains(target)) return;
      setModelOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setModelOpen(false);
    };
    const onReposition = () => recomputeModelMenuPos();
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    window.addEventListener('resize', onReposition);
    window.addEventListener('scroll', onReposition, true);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('resize', onReposition);
      window.removeEventListener('scroll', onReposition, true);
    };
  }, [modelOpen, recomputeModelMenuPos]);

  const refreshModels = useCallback(async () => {
    const live = liveWorkspaceApi();
    if (typeof live.getModelCatalog !== 'function') return;
    setModelsRefreshing(true);
    try {
      const catalog = await live.getModelCatalog(true);
      const options = modelOptionsFromCatalog(catalog);
      if (options.length > 0) setLiveModels(options);
      setModelHealthById(modelHealthFromCatalog(catalog));
    } catch {
      /* keep current model options */
    } finally {
      setModelsRefreshing(false);
    }
  }, []);

  const draftsRef = useRef<Record<string, string>>({});
  const [streamStates, setStreamStates] = useState<
    Record<string, { msgId: string; phase: StreamPhase }>
  >({});
  const streamsRef = useRef<Map<string, ActiveStreamEntry>>(new Map());
  const sideGenerationRef = useRef(0);

  const scheduleForEntry = useCallback(
    (entry: ActiveStreamEntry, fn: () => void, ms: number) => {
      const id = window.setTimeout(() => {
        entry.timers = entry.timers.filter((timer) => timer !== id);
        fn();
      }, ms);
      entry.timers.push(id);
    },
    [],
  );

  const clearEntryTimers = useCallback((entry: ActiveStreamEntry) => {
    entry.timers.forEach((id) => window.clearTimeout(id));
    entry.timers = [];
  }, []);

  const setSessionPhase = useCallback(
    (convId: string, msgId: string, phase: StreamPhase) => {
      setStreamStates((prev) => ({ ...prev, [convId]: { msgId, phase } }));
    },
    [],
  );

  const clearSessionState = useCallback((convId: string, msgId?: string) => {
    setStreamStates((prev) => {
      const existing = prev[convId];
      if (!existing) return prev;
      if (msgId && existing.msgId !== msgId) return prev;
      const next = { ...prev };
      delete next[convId];
      return next;
    });
  }, []);

  const finalizeStream = useCallback(
    (convId: string, msgId: string, toolStatus: 'success' | 'stopped' | 'error') => {
      setConversations((prev) =>
        prev.map((conv) => {
          if (conv.id !== convId) return conv;
          return {
            ...conv,
            messages: conv.messages.map((msg) => {
              if (msg.id !== msgId) return msg;
              const content =
                toolStatus === 'stopped' && !msg.content ? '_Generation stopped._' : msg.content;
              return {
                ...msg,
                content,
                streaming: false,
                toolRuns: msg.toolRuns?.map((run) =>
                  run.status === 'running'
                    ? { ...run, status: toolStatus, durationMs: run.durationMs ?? 0 }
                    : run,
                ),
              };
            }),
          };
        }),
      );
    },
    [setConversations],
  );

  const abortStreamForSession = useCallback(
    (convId: string, notify: boolean) => {
      const entry = streamsRef.current.get(convId);
      if (!entry) return;
      streamsRef.current.delete(convId);
      clearEntryTimers(entry);
      if (entry.abort) {
        entry.abort.abort();
        entry.abort = null;
      }
      clearSessionState(convId, entry.msgId);
      finalizeStream(entry.convId, entry.msgId, 'stopped');
      if (notify) toast('Generation stopped', 'info');
    },
    [clearEntryTimers, clearSessionState, finalizeStream, toast],
  );

  /* Live model catalog (falls back to seeded options when unavailable). */
  useEffect(() => {
    const live = liveWorkspaceApi();
    if (typeof live.getModelCatalog !== 'function') return undefined;
    let cancelled = false;
    void Promise.resolve()
      .then(() => live.getModelCatalog!())
      .then((catalog) => {
        if (cancelled) return;
        const options = modelOptionsFromCatalog(catalog);
        if (options.length > 0) setLiveModels(options);
        setModelHealthById(modelHealthFromCatalog(catalog));
      })
      .catch(() => {
        /* keep seeded model options */
      });
    return () => {
      cancelled = true;
    };
  }, []);

  /* Cleanup on unmount. */
  useEffect(
    () => () => {
      streamsRef.current.forEach((entry) => {
        entry.timers.forEach((id) => window.clearTimeout(id));
        entry.timers = [];
        if (entry.abort) {
          entry.abort.abort();
          entry.abort = null;
        }
      });
      streamsRef.current.clear();
      if (sideTimerRef.current) window.clearTimeout(sideTimerRef.current);
      sideGenerationRef.current += 1;
    },
    [],
  );

  /* ── Derived conversation data ─────────────────────────────────────────── */

  const activeConversation =
    conversations.find((conv) => conv.id === selectedId) ?? conversations[0] ?? null;
  const activeConversationId = activeConversation?.id ?? null;

  const activeAgent = agentById(agents, activeConversation?.agentId ?? 'main');

  const filteredConversations = useMemo(
    () =>
      conversations.filter((conv) => agentFilter === 'all' || conv.agentId === agentFilter),
    [conversations, agentFilter],
  );

  const groups = useMemo(() => {
    const sorted = [...filteredConversations].sort(
      (a, b) => new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime(),
    );
    const result: Array<{ label: string; items: Conversation[] }> = [];
    const pinned = sorted.filter((conv) => conv.pinned);
    if (pinned.length > 0) result.push({ label: 'Pinned', items: pinned });
    for (const groupLabel of CONVERSATION_GROUP_ORDER) {
      const items = sorted.filter(
        (conv) => !conv.pinned && conversationGroup(conv.updatedAt) === groupLabel,
      );
      if (items.length > 0) result.push({ label: groupLabel, items });
    }
    return result;
  }, [filteredConversations]);

  const visibleIds = useMemo(
    () => groups.flatMap((group) => group.items.map((conv) => conv.id)),
    [groups],
  );
  const allVisibleSelected =
    visibleIds.length > 0 && visibleIds.every((id) => bulkSelected.includes(id));

  const activeStreamState = activeConversationId
    ? streamStates[activeConversationId] ?? null
    : null;
  const isStreamingHere = Boolean(activeStreamState);
  const phase = activeStreamState ? activeStreamState.phase : null;
  const runningSessionCount = Object.keys(streamStates).length;

  const tokenCount = useMemo(() => {
    if (!activeConversation) return 0;
    let chars = 0;
    for (const msg of activeConversation.messages) {
      chars += (msg.content ?? '').length;
      chars += msg.toolRuns?.reduce((sum, run) => sum + (run.output?.length ?? 0), 0) ?? 0;
    }
    if (chars === 0) return 0;
    return Math.ceil(chars / 4) + 120;
  }, [activeConversation]);

  const statusText =
    phase === 'thinking'
      ? 'Thinking…'
      : phase === 'tools'
        ? 'Running tools…'
        : phase === 'writing'
          ? 'Writing response…'
          : 'Ready';

  /* ── Effects ───────────────────────────────────────────────────────────── */

  const lastMessage = activeConversation?.messages[activeConversation.messages.length - 1];
  const lastMessageSignal = lastMessage
    ? lastMessage.content.length +
      (lastMessage.thinking?.length ?? 0) +
      (lastMessage.toolRuns?.length ?? 0) * 7
    : 0;

  const latestTodos = useMemo(
    () => extractLatestTodos(activeConversation?.messages ?? []),
    [activeConversation?.messages],
  );
  const completedTodoCount = useMemo(
    () => latestTodos.filter((t) => t.status === 'completed').length,
    [latestTodos],
  );

  const handleMessagesScroll = useCallback(() => {
    const el = messagesRef.current;
    if (!el) return;
    const atBottom =
      el.clientHeight <= 0 ||
      el.scrollTop + el.clientHeight >= el.scrollHeight - DEFAULT_BOTTOM_THRESHOLD;
    atBottomRef.current = atBottom;
    setShowScrollBottom(!atBottom);
  }, []);

  const jumpToBottom = useCallback(() => {
    const el = messagesRef.current;
    if (!el) return;
    atBottomRef.current = true;
    setShowScrollBottom(false);
    if (typeof el.scrollTo === 'function') {
      el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
    } else {
      el.scrollTop = el.scrollHeight;
    }
  }, []);

  useEffect(() => {
    atBottomRef.current = true;
    setShowScrollBottom(false);
    const el = messagesRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [activeConversationId]);

  useEffect(() => {
    const el = messagesRef.current;
    if (!el || !atBottomRef.current) return;
    el.scrollTop = el.scrollHeight;
  }, [
    activeConversation?.messages.length,
    lastMessageSignal,
    isStreamingHere,
  ]);

  useEffect(() => {
    const el = sideScrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [sideMessages, sideBusy, sideOpen]);

  const prevActiveRef = useRef<string | null>(activeConversationId);
  useEffect(() => {
    const prevId = prevActiveRef.current;
    if (prevId === activeConversationId) return;
    if (prevId) draftsRef.current[prevId] = input;
    prevActiveRef.current = activeConversationId;
    sideGenerationRef.current += 1;
    setInput(activeConversationId ? draftsRef.current[activeConversationId] ?? '' : '');
    setAttachments([]);
    setSideMessages([]);
    setSideInput('');
    setSideBusy(false);
    if (sideTimerRef.current) {
      window.clearTimeout(sideTimerRef.current);
      sideTimerRef.current = null;
    }
    if (pendingFocusRef.current) {
      pendingFocusRef.current = false;
      const timer = window.setTimeout(() => composerRef.current?.focus(), 0);
      return () => window.clearTimeout(timer);
    }
    return undefined;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeConversationId]);

  useEffect(() => {
    const el = composerRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(Math.max(el.scrollHeight || 0, 24), 168)}px`;
  }, [input]);

  /* ── Conversation list actions ─────────────────────────────────────────── */

  const selectConversation = (id: string) => {
    setSelectedId(id);
    setMobileListOpen(false);
    onRouteSessionChange?.(id);
  };

  const handleNewConversation = () => {
    const agentForNew: AgentId =
      agentFilter !== 'all' && agents.some((agent) => agent.id === agentFilter)
        ? (agentFilter as AgentId)
        : 'main';
    const now = nowIso();
    const conversation: Conversation = {
      id: uid('conv'),
      title: 'New conversation',
      agentId: agentForNew,
      createdAt: now,
      updatedAt: now,
      messages: [],
    };
    localMutationRef.current = true;
    setConversations((prev) => [conversation, ...prev]);
    setSelectedId(conversation.id);
    onRouteSessionChange?.(conversation.id);
    setAgentFilter('all');
    setSelectMode(false);
    setBulkSelected([]);
    setRenamingId(null);
    setMobileListOpen(false);
    pendingFocusRef.current = true;
    toast('New conversation started', 'info');

    const live = liveWorkspaceApi();
    if (typeof live.createConversation === 'function') {
      void Promise.resolve()
        .then(() =>
          live.createConversation!({
            title: conversation.title,
            session_id: conversation.id,
            model: requestModelForSend(),
            messages: [],
          }),
        )
        .then((created) => {
          if (!created || !created.id || created.id === conversation.id) return;
          if (deletedConversationIdsRef.current.has(conversation.id)) {
            if (typeof live.deleteConversation === 'function') {
              void Promise.resolve()
                .then(() => live.deleteConversation!(created.id))
                .catch(() => {
                  /* ignore */
                });
            }
            return;
          }
          const nextId = created.id;
          setConversations((prev) =>
            prev.map((conv) =>
              conv.id === conversation.id
                ? {
                    ...conv,
                    id: nextId,
                    title: created.title || conv.title,
                    createdAt: created.created_at || conv.createdAt,
                    updatedAt: created.updated_at || conv.updatedAt,
                  }
                : conv,
            ),
          );
          setSelectedId((prev) => (prev === conversation.id ? nextId : prev));
          if (selectedIdRef.current === conversation.id) {
            selectedIdRef.current = nextId;
            onRouteSessionChange?.(nextId);
          }
          const entry = streamsRef.current.get(conversation.id);
          if (entry) {
            streamsRef.current.delete(conversation.id);
            entry.convId = nextId;
            streamsRef.current.set(nextId, entry);
          }
          setStreamStates((prev) => {
            const existing = prev[conversation.id];
            if (!existing) return prev;
            const next = { ...prev, [nextId]: existing };
            delete next[conversation.id];
            return next;
          });
        })
        .catch(() => {
          /* keep the optimistic local conversation */
        });
    }
  };

  const handleTogglePin = (id: string) => {
    const current = conversations.find((conv) => conv.id === id);
    const nextPinned = !(current?.pinned ?? false);
    setConversations((prev) =>
      prev.map((conv) => (conv.id === id ? { ...conv, pinned: nextPinned } : conv)),
    );
    toast(nextPinned ? 'Pinned to top' : 'Unpinned', 'info');
  };

  const startRename = (conv: Conversation) => {
    setRenamingId(conv.id);
    setRenameDraft(conv.title);
  };

  const commitRename = () => {
    if (!renamingId) return;
    const id = renamingId;
    const current = conversations.find((conv) => conv.id === id);
    const nextTitle = renameDraft.trim();
    if (current && nextTitle && nextTitle !== current.title) {
      localMutationRef.current = true;
      setConversations((prev) =>
        prev.map((conv) => (conv.id === id ? { ...conv, title: nextTitle } : conv)),
      );
      const live = liveWorkspaceApi();
      if (typeof live.updateConversation === 'function') {
        void Promise.resolve()
          .then(() => live.updateConversation!(id, { title: nextTitle }))
          .catch(() => toast('Could not sync rename to the server', 'error'));
      }
      toast('Conversation renamed', 'success');
    }
    setRenamingId(null);
  };

  const cancelRename = () => setRenamingId(null);

  const handleDuplicate = (conv: Conversation) => {
    const now = nowIso();
    const copy: Conversation = {
      ...conv,
      id: uid('conv'),
      title: `${conv.title} (copy)`,
      pinned: false,
      createdAt: now,
      updatedAt: now,
      messages: conv.messages.map((msg) => {
        const runIdMap = new Map<string, string>();
        const toolRuns = msg.toolRuns?.map((run) => {
          const nextId = uid('run');
          runIdMap.set(run.id, nextId);
          return {
            ...run,
            id: nextId,
            status: run.status === 'running' ? ('stopped' as const) : run.status,
          };
        });
        const activity = msg.activity?.map((entry) =>
          entry.kind === 'thought'
            ? { ...entry, id: uid('thought') }
            : { ...entry, id: uid('act'), runId: runIdMap.get(entry.runId) ?? entry.runId },
        );
        return {
          ...msg,
          id: uid('msg'),
          streaming: false,
          toolRuns,
          activity,
        };
      }),
    };
    setConversations((prev) => [copy, ...prev]);
    setSelectedId(copy.id);
    toast('Conversation duplicated', 'success');

    const live = liveWorkspaceApi();
    if (typeof live.createConversation === 'function') {
      const requestModel = requestModelForSend();
      void Promise.resolve()
        .then(() =>
          live.createConversation!({
            title: copy.title,
            session_id: copy.id,
            model: requestModel,
            messages: copy.messages.map((msg) =>
              liveHistoryMessageFromChat(msg, requestModel),
            ),
          }),
        )
        .then((created) => {
          if (!created || !created.id || created.id === copy.id) return;
          const nextId = created.id;
          setConversations((prev) =>
            prev.map((item) =>
              item.id === copy.id
                ? {
                    ...item,
                    id: nextId,
                    title: created.title || item.title,
                    createdAt: created.created_at || item.createdAt,
                    updatedAt: created.updated_at || item.updatedAt,
                  }
                : item,
            ),
          );
          setSelectedId((prev) => (prev === copy.id ? nextId : prev));
          if (selectedIdRef.current === copy.id) selectedIdRef.current = nextId;
        })
        .catch(() => {
          /* keep the optimistic local copy */
        });
    }
  };

  const requestDelete = (ids: string[]) => {
    if (ids.length === 0) return;
    setDeleteRequest({ ids });
  };

  const confirmDelete = () => {
    if (!deleteRequest) return;
    const ids = deleteRequest.ids;
    localMutationRef.current = true;
    ids.forEach((id) => {
      deletedConversationIdsRef.current.add(id);
      abortStreamForSession(id, false);
      delete draftsRef.current[id];
    });
    const remaining = conversations.filter((conv) => !ids.includes(conv.id));
    setConversations(remaining);
    if (selectedId && ids.includes(selectedId)) {
      const nextId = remaining[0]?.id ?? '';
      setSelectedId(nextId);
      onRouteSessionChange?.(nextId || null);
    }
    setBulkSelected((prev) => prev.filter((id) => !ids.includes(id)));
    if (renamingId && ids.includes(renamingId)) setRenamingId(null);
    if (remaining.length === 0) setSelectMode(false);
    setDeleteRequest(null);
    toast(
      ids.length === 1 ? 'Conversation deleted' : `${ids.length} conversations deleted`,
      'success',
    );

    const live = liveWorkspaceApi();
    if (typeof live.deleteConversation === 'function') {
      ids.forEach((id) => {
        void Promise.resolve()
          .then(() => live.deleteConversation!(id))
          .catch(() => {
            /* local deletion stands */
          });
      });
    }
  };

  const toggleBulk = (id: string) => {
    setBulkSelected((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id],
    );
  };

  const toggleSelectAll = () => {
    if (allVisibleSelected) {
      setBulkSelected((prev) => prev.filter((id) => !visibleIds.includes(id)));
    } else {
      setBulkSelected((prev) => Array.from(new Set([...prev, ...visibleIds])));
    }
  };

  /* ── Composer + streaming ──────────────────────────────────────────────── */

  const submitLiveMessage = (
    convId: string,
    agentId: AgentId,
    now: string,
    userMsg: ChatMessage,
    userContent: string,
    autoTitle: string | undefined,
    appendUser = true,
  ) => {
    const msgId = uid('msg');
    const assistantMsg: ChatMessage = {
      id: msgId,
      role: 'assistant',
      agentId,
      content: '',
      createdAt: now,
      thinking: '',
      streaming: true,
    };
    localMutationRef.current = true;
    setConversations((prev) =>
      prev.map((conv) => {
        if (conv.id !== convId) return conv;
        return {
          ...conv,
          title: autoTitle ?? conv.title,
          updatedAt: now,
          messages: appendUser
            ? [...conv.messages, userMsg, assistantMsg]
            : [...conv.messages, assistantMsg],
        };
      }),
    );
    if (appendUser) {
      draftsRef.current[convId] = '';
      if (selectedIdRef.current === convId) setInput('');
      setAttachments([]);
      setModelOpen(false);
    }

    const requestModel = requestModelForSend();
    const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
    const entry: ActiveStreamEntry = { convId, msgId, abort: controller, timers: [] };
    streamsRef.current.set(convId, entry);
    setSessionPhase(convId, msgId, 'thinking');

    let assistantContent = '';
    let assistantThinking = '';
    const toolRuns: ToolRun[] = [];
    const runIdsByKey = new Map<string, string>();
    const runStartTimes = new Map<string, number>();
    const activity: ActivityEntry[] = [];
    let activeThought: ThoughtActivity | null = null;
    let thoughtStart = 0;
    let streamError: string | null = null;
    let isErrorReply = false;
    let finished = false;

    const updateAssistant = (updater: (msg: ChatMessage) => ChatMessage) => {
      setConversations((prev) =>
        prev.map((conv) =>
          conv.id === convId
            ? {
                ...conv,
                messages: conv.messages.map((msg) =>
                  msg.id === msgId ? updater(msg) : msg,
                ),
              }
            : conv,
        ),
      );
    };

    const syncToolRuns = () => {
      updateAssistant((msg) => ({
        ...msg,
        toolRuns: toolRuns.map((run) => ({ ...run })),
        activity: cloneActivity(activity),
      }));
    };

    const beginThought = () => {
      if (activeThought) return;
      activeThought = {
        kind: 'thought',
        id: uid('thought'),
        text: '',
        startedAt: Date.now(),
        active: true,
      };
      thoughtStart = Date.now();
      activity.push(activeThought);
    };

    const finalizeThought = () => {
      if (!activeThought) return;
      activeThought.active = false;
      activeThought.durationMs = Math.max(1, Date.now() - thoughtStart);
      activeThought = null;
    };

    const persistTurn = async (status: 'success' | 'stopped' | 'error') => {
      if (deletedConversationIdsRef.current.has(convId)) return;
      if (status === 'error' || isErrorReply) return;
      if (status === 'success' && assistantContent.trim().length === 0 && toolRuns.length === 0) {
        return;
      }
      const live = liveWorkspaceApi();
      if (typeof live.appendMessages !== 'function') return;
      const messages: HistoryMessageInput[] = [
        {
          id: userMsg.id,
          role: 'user',
          content: userMsg.content,
          timestamp: userMsg.createdAt,
        },
      ];
      if (assistantContent.trim().length > 0) {
        messages.push({
          id: msgId,
          role: 'assistant',
          content: assistantContent,
          timestamp: nowIso(),
          ...(requestModel ? { model: requestModel } : {}),
          ...(toolRuns.length > 0 ? { tools_used: toolRuns.map((run) => run.tool) } : {}),
        });
      }
      // Failed or ephemeral error replies stay in live UI state only so reloads
      // never inherit broken turns (matching backend rollback semantics).
      // Stopped turns with no assistant text still persist the prompt only.
      try {
        await live.appendMessages(convId, messages, autoTitle);
      } catch {
        /* local state stays authoritative when history sync fails */
      }
    };

    const finish = (status: 'success' | 'stopped' | 'error') => {
      if (finished) return;
      finished = true;
      if (status === 'error' || isErrorReply) {
        setEphemeralErrorIds((prev) => {
          const next = new Set(prev);
          next.add(msgId);
          return next;
        });
      }
      finalizeThought();
      syncToolRuns();
      const active = streamsRef.current.get(entry.convId);
      if (active && active.msgId === msgId) {
        streamsRef.current.delete(entry.convId);
        clearEntryTimers(active);
        finalizeStream(entry.convId, msgId, status);
        clearSessionState(entry.convId, msgId);
      }
      void persistTurn(status);
    };

    const handleEvent = (event: ChatStreamEvent) => {
      if (finished) return;
      const active = streamsRef.current.get(entry.convId);
      if (!active || active.msgId !== msgId) return;
      const type = event.type;
      if (type === 'thought' || type === 'thinking') {
        const raw = event.content ?? event.token ?? event.delta;
        const chunk = typeof raw === 'string' ? raw.trim() : '';
        if (chunk) {
          if (!assistantThinking) {
            assistantThinking = chunk;
          } else if (chunk.startsWith(assistantThinking)) {
            assistantThinking = chunk;
          } else if (!assistantThinking.includes(chunk)) {
            assistantThinking = `${assistantThinking}\n\n${chunk}`;
          }
          beginThought();
          if (activeThought) activeThought.text = assistantThinking;
          updateAssistant((msg) => ({
            ...msg,
            thinking: assistantThinking,
            activity: cloneActivity(activity),
          }));
        }
        setSessionPhase(entry.convId, msgId, 'thinking');
        return;
      }
      if (type === 'tool_call' || type === 'tool_start') {
        const toolId =
          (typeof event.tool_id === 'string' && event.tool_id) ||
          (typeof event.tool_name === 'string' && event.tool_name) ||
          (typeof event.name === 'string' && event.name) ||
          uid('tool');
        const toolName =
          (typeof event.tool_name === 'string' && event.tool_name) ||
          (typeof event.name === 'string' && event.name) ||
          toolId;
        const summary = summarizeToolParams(event.params);
        const existingId = runIdsByKey.get(toolId);
        if (existingId) {
          const existing = toolRuns.find((run) => run.id === existingId);
          if (existing) existing.summary = summary;
        } else {
          finalizeThought();
          const run: ToolRun = {
            id: uid('run'),
            tool: toolName,
            summary,
            status: 'running',
          };
          toolRuns.push(run);
          activity.push({ kind: 'tool', id: uid('act'), runId: run.id });
          runIdsByKey.set(toolId, run.id);
          if (typeof event.tool_id === 'string' && event.tool_id) {
            runIdsByKey.set(event.tool_id, run.id);
          }
          if (typeof event.tool_name === 'string' && event.tool_name) {
            runIdsByKey.set(event.tool_name, run.id);
          }
          runStartTimes.set(run.id, Date.now());
        }
        syncToolRuns();
        setSessionPhase(entry.convId, msgId, 'tools');
        return;
      }
      if (type === 'observation') {
        const output =
          typeof event.content === 'string' ? event.content : JSON.stringify(event);
        const target =
          [...toolRuns].reverse().find((run) => run.status === 'running') ??
          toolRuns[toolRuns.length - 1];
        if (target) {
          target.output = output;
          syncToolRuns();
        }
        return;
      }
      if (type === 'tool_end') {
        const toolId =
          (typeof event.tool_id === 'string' && event.tool_id) ||
          (typeof event.tool_name === 'string' && event.tool_name) ||
          '';
        const key = runIdsByKey.get(toolId);
        const target =
          (key ? toolRuns.find((run) => run.id === key) : undefined) ??
          [...toolRuns].reverse().find((run) => run.status === 'running') ??
          toolRuns[toolRuns.length - 1];
        if (target) {
          const failed = event.status === 'error' || event.status === 'failed';
          target.status = failed ? 'error' : 'success';
          const started = runStartTimes.get(target.id);
          target.durationMs = started ? Math.max(1, Date.now() - started) : 0;
          syncToolRuns();
        }
        return;
      }
      if (type === 'answer') {
        if (event.is_error === true || event.ephemeral === true) {
          isErrorReply = true;
        }
        const chunkRaw = event.content ?? event.token ?? event.delta;
        const chunk = typeof chunkRaw === 'string' ? chunkRaw : '';
        if (chunk.length > 0) {
          finalizeThought();
          if (!assistantContent && activity.length > 0) syncToolRuns();
          if (assistantContent && chunk.startsWith(assistantContent)) {
            assistantContent = chunk;
          } else {
            assistantContent += chunk;
          }
          updateAssistant((msg) => ({
            ...msg,
            content: assistantContent,
            streaming: true,
          }));
        }
        setSessionPhase(entry.convId, msgId, 'writing');
        return;
      }
      if (type === 'rate_limit') {
        isErrorReply = true;
        return;
      }
      if (type === 'error') {
        isErrorReply = true;
        const detail = event.content ?? event.error ?? event.message ?? 'Stream failed';
        streamError = typeof detail === 'string' ? detail : JSON.stringify(detail);
        const text = assistantContent
          ? `${assistantContent}\n\n**Error:** ${streamError}`
          : `**Error:** ${streamError}`;
        assistantContent = text;
        updateAssistant((msg) => ({ ...msg, content: text, streaming: false }));
        finish('error');
        controller?.abort();
        return;
      }
      if (type === 'metadata' || type === 'done') {
        if (event.is_error === true || event.ephemeral === true) {
          isErrorReply = true;
        }
      }
      // `start`, `metadata`, `done`, etc. are reflected by stream completion.
    };

    const live = liveWorkspaceApi();
    const request: ChatRequest = {
      message: userContent,
      session_id: convId,
      ...(requestModel ? { model: requestModel } : {}),
    };
    void Promise.resolve()
      .then(() => live.streamChatEvents!(request, handleEvent, controller?.signal))
      .then(() => {
        if (finished) return;
        finish(controller?.signal.aborted ? 'stopped' : isErrorReply ? 'error' : 'success');
      })
      .catch((error: unknown) => {
        if (finished) return;
        if (controller?.signal.aborted) {
          finish('stopped');
          return;
        }
        const detail =
          error instanceof Error && error.message ? error.message : 'Stream failed';
        if (!streamError) streamError = detail;
        const text = assistantContent
          ? `${assistantContent}\n\n**Error:** ${detail}`
          : `**Error:** ${detail}`;
        assistantContent = text;
        updateAssistant((msg) => ({ ...msg, content: text, streaming: false }));
        finish('error');
      });
  };

  const submitSimulatedTurn = (
    convId: string,
    agentId: AgentId,
    now: string,
    userMsg: ChatMessage,
    userContent: string,
    options?: { appendUser?: boolean; autoTitle?: string },
  ) => {
    const appendUser = options?.appendUser !== false;
    const simulated = buildSimulatedTools(agentId, userContent);
    const toolRuns: ToolRun[] = simulated.map((tool) => ({
      id: uid('run'),
      tool: tool.tool,
      summary: tool.summary,
      status: 'running',
      output: tool.output,
    }));
    const msgId = uid('msg');
    const activity: ActivityEntry[] = [
      { kind: 'thought', id: uid('thought'), text: '', startedAt: Date.now(), active: true },
      ...toolRuns.map((run) => ({ kind: 'tool' as const, id: uid('act'), runId: run.id })),
    ];
    const assistantMsg: ChatMessage = {
      id: msgId,
      role: 'assistant',
      agentId,
      content: '',
      createdAt: now,
      thinking: '',
      streaming: true,
      toolRuns,
      activity,
    };

    localMutationRef.current = true;
    setConversations((prev) =>
      prev.map((conv) => {
        if (conv.id !== convId) return conv;
        return {
          ...conv,
          title: options?.autoTitle ?? conv.title,
          updatedAt: now,
          messages: appendUser
            ? [...conv.messages, userMsg, assistantMsg]
            : [...conv.messages, assistantMsg],
        };
      }),
    );
    if (appendUser) {
      draftsRef.current[convId] = '';
      if (selectedIdRef.current === convId) setInput('');
      setAttachments([]);
      setModelOpen(false);
    }
    const entry: ActiveStreamEntry = { convId, msgId, abort: null, timers: [] };
    streamsRef.current.set(convId, entry);
    setSessionPhase(convId, msgId, 'thinking');

    const isStillActive = () => streamsRef.current.get(entry.convId)?.msgId === msgId;

    let simulatedThinking = '';
    const appendThinking = (line: string | undefined) => {
      if (!line || !isStillActive()) return;
      simulatedThinking = simulatedThinking ? `${simulatedThinking}\n\n${line}` : line;
      setConversations((prev) =>
        prev.map((conv) =>
          conv.id === entry.convId
            ? {
                ...conv,
                messages: conv.messages.map((msg) =>
                  msg.id === msgId
                    ? {
                        ...msg,
                        thinking: simulatedThinking,
                        activity: msg.activity?.map((act) =>
                          act.kind === 'thought' && act.active
                            ? { ...act, text: simulatedThinking }
                            : act,
                        ),
                      }
                    : msg,
                ),
              }
            : conv,
        ),
      );
    };
    const simulatedThinkingLines = buildSimulatedThinking(agentId, userContent);
    scheduleForEntry(entry, () => appendThinking(simulatedThinkingLines[0]), 160);
    scheduleForEntry(entry, () => appendThinking(simulatedThinkingLines[1]), 460);

    const completeTool = (index: number) => {
      if (!isStillActive()) return;
      const tool = simulated[index];
      if (!tool) return;
      setConversations((prev) =>
        prev.map((conv) => {
          if (conv.id !== entry.convId) return conv;
          return {
            ...conv,
            messages: conv.messages.map((msg) =>
              msg.id !== msgId
                ? msg
                : {
                    ...msg,
                    toolRuns: msg.toolRuns?.map((run, runIndex) =>
                      runIndex === index
                        ? { ...run, status: 'success' as const, durationMs: tool.durationMs }
                        : run,
                    ),
                  },
            ),
          };
        }),
      );
    };

    const finalizeSimulatedThought = () => {
      if (!isStillActive()) return;
      const finishedAt = Date.now();
      setConversations((prev) =>
        prev.map((conv) =>
          conv.id === entry.convId
            ? {
                ...conv,
                messages: conv.messages.map((msg) => {
                  if (msg.id !== msgId) return msg;
                  const activeThoughtEntry = msg.activity?.find(
                    (act): act is ThoughtActivity =>
                      act.kind === 'thought' && Boolean(act.active),
                  );
                  const durationMs = activeThoughtEntry?.startedAt
                    ? Math.max(1, finishedAt - activeThoughtEntry.startedAt)
                    : undefined;
                  return {
                    ...msg,
                    thinkingDurationMs: durationMs ?? msg.thinkingDurationMs,
                    activity: msg.activity?.map((act) =>
                      act.kind === 'thought' && act.active
                        ? { ...act, active: false, durationMs }
                        : act,
                    ),
                  };
                }),
              }
            : conv,
        ),
      );
    };

    scheduleForEntry(
      entry,
      () => {
        completeTool(0);
        finalizeSimulatedThought();
        if (isStillActive()) setSessionPhase(entry.convId, msgId, 'tools');
      },
      620,
    );

    scheduleForEntry(
      entry,
      () => {
        completeTool(1);
      },
      1220,
    );

    const answer = buildSimulatedAnswer(agentById(agents, agentId).name, userContent);
    const parts = answer.match(/\S+\s*/g) ?? [answer];
    let cursor = 0;

    const chunkStep = () => {
      if (!isStillActive()) return;
      if (cursor >= parts.length) {
        finalizeStream(entry.convId, msgId, 'success');
        streamsRef.current.delete(entry.convId);
        clearEntryTimers(entry);
        clearSessionState(entry.convId, msgId);
        return;
      }
      const chunk = parts.slice(cursor, cursor + 2).join('');
      cursor += 2;
      setConversations((prev) =>
        prev.map((conv) =>
          conv.id === entry.convId
            ? {
                ...conv,
                messages: conv.messages.map((msg) =>
                  msg.id === msgId ? { ...msg, content: msg.content + chunk } : msg,
                ),
              }
            : conv,
        ),
      );
      scheduleForEntry(entry, chunkStep, 34);
    };

    scheduleForEntry(
      entry,
      () => {
        if (!isStillActive()) return;
        finalizeSimulatedThought();
        setSessionPhase(entry.convId, msgId, 'writing');
        chunkStep();
      },
      1460,
    );
  };

  const submitMessage = (textOverride?: string) => {
    if (!activeConversation) return;
    const usingOverride = typeof textOverride === 'string';
    const text = (usingOverride ? textOverride : input).trim();
    const files = usingOverride ? [] : attachments;
    if (!text && files.length === 0) return;

    // ARTEX /btw inline shortcut: open side panel without interrupting stream.
    const btwMatch = text.match(/^\/btw(?:\s+([\s\S]*))?$/i);
    if (btwMatch) {
      const aside = (btwMatch[1] ?? '').trim();
      setSideOpen(true);
      if (!usingOverride) {
        if (activeConversationId) draftsRef.current[activeConversationId] = '';
        setInput('');
      }
      if (aside) askSideQuestion(aside);
      return;
    }

    const convId = activeConversation.id;
    // Allow true concurrent sending across multiple sessions: only stop an
    // existing stream if it belongs to this exact same conversation.
    if (streamsRef.current.has(convId)) abortStreamForSession(convId, false);
    const now = nowIso();
    const userContent =
      text || `Shared ${files.length} attachment${files.length === 1 ? '' : 's'}`;
    const userMsg: ChatMessage = {
      id: uid('msg'),
      role: 'user',
      content: userContent,
      createdAt: now,
      attachments: files.length > 0 ? files : undefined,
    };
    const shouldAutoTitle =
      activeConversation.title === 'New conversation' || !activeConversation.title.trim();
    const autoTitle = shouldAutoTitle ? deriveConversationTitle(userContent) : undefined;
    if (hasLiveStream) {
      submitLiveMessage(
        convId,
        activeConversation.agentId,
        now,
        userMsg,
        userContent,
        autoTitle,
      );
      return;
    }
    submitSimulatedTurn(convId, activeConversation.agentId, now, userMsg, userContent, {
      autoTitle,
    });
  };
  submitMessageRef.current = submitMessage;
  isStreamingHereRef.current = isStreamingHere;

  const handleRedoMessage = (messageId: string) => {
    if (!activeConversation) return;
    const convId = activeConversation.id;
    const sourceMessages = activeConversation.messages;
    const targetIndex = sourceMessages.findIndex((msg) => msg.id === messageId);
    if (targetIndex < 0 || sourceMessages[targetIndex]?.role !== 'assistant') return;
    let userIndex = -1;
    for (let i = targetIndex - 1; i >= 0; i -= 1) {
      if (sourceMessages[i]?.role === 'user') {
        userIndex = i;
        break;
      }
    }
    if (userIndex < 0) return;
    const targetUser = sourceMessages[userIndex];
    if (!targetUser) return;
    if (streamsRef.current.has(convId)) return;

    const userContent = targetUser.content;
    const now = nowIso();
    localMutationRef.current = true;
    setConversations((prev) =>
      prev.map((conv) => {
        if (conv.id !== convId) return conv;
        const index = conv.messages.findIndex((msg) => msg.id === messageId);
        if (index < 0) return conv;
        let promptIndex = -1;
        for (let i = index - 1; i >= 0; i -= 1) {
          if (conv.messages[i]?.role === 'user') {
            promptIndex = i;
            break;
          }
        }
        if (promptIndex < 0) return conv;
        return {
          ...conv,
          updatedAt: now,
          messages: conv.messages.slice(0, promptIndex + 1),
        };
      }),
    );

    if (hasLiveStream) {
      submitLiveMessage(
        convId,
        activeConversation.agentId,
        now,
        targetUser,
        userContent,
        undefined,
        false,
      );
    } else {
      submitSimulatedTurn(convId, activeConversation.agentId, now, targetUser, userContent, {
        appendUser: false,
      });
    }
    toast('Regenerating response', 'info');
  };

  const handleStop = () => {
    if (activeConversationId) abortStreamForSession(activeConversationId, true);
  };

  const handleCopy = async (content: string): Promise<boolean> => {
    const ok = await copyText(content);
    toast(ok ? 'Copied to clipboard' : 'Could not access the clipboard', ok ? 'success' : 'error');
    return ok;
  };

  const handleFileChange = (event: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files ?? []);
    if (files.length === 0) return;
    setAttachments((prev) => {
      const next = [...prev];
      for (const file of files) {
        if (next.length >= 5) break;
        next.push({ id: uid('att'), name: file.name, size: file.size });
      }
      return next;
    });
    event.target.value = '';
  };

  const insertReference = () => {
    const el = composerRef.current;
    const start = el?.selectionStart ?? input.length;
    const end = el?.selectionEnd ?? input.length;
    setInput(`${input.slice(0, start)}@${input.slice(end)}`);
    const focusCursor = () => {
      if (!el) return;
      el.focus();
      try {
        el.setSelectionRange(start + 1, start + 1);
      } catch {
        /* ignore */
      }
    };
    if (typeof window.requestAnimationFrame === 'function') {
      window.requestAnimationFrame(focusCursor);
    } else {
      window.setTimeout(focusCursor, 0);
    }
  };

  const askSideQuestion = (raw: string) => {
    const question = raw.trim();
    if (!question || sideBusy) return;
    setSideMessages((prev) => [...prev, { id: uid('side'), role: 'user', content: question }]);
    setSideInput('');
    setSideBusy(true);
    if (sideTimerRef.current) {
      window.clearTimeout(sideTimerRef.current);
      sideTimerRef.current = null;
    }
    const generation = sideGenerationRef.current + 1;
    sideGenerationRef.current = generation;
    const appendAnswer = (content: string) => {
      if (sideGenerationRef.current !== generation) return;
      setSideMessages((prev) => [...prev, { id: uid('side'), role: 'assistant', content }]);
      setSideBusy(false);
    };
    const live = liveWorkspaceApi();
    const sessionContext = (activeConversation?.messages ?? [])
      .slice(-6)
      .map((m) => `${m.role}: ${m.content.slice(0, 260)}`)
      .join('\n');
    const requestModel = requestModelForSend();
    const apiWithBtw = api as typeof api & {
      askArtexBtw?: (payload: {
        question: string;
        session_context?: string;
        model?: string;
      }) => Promise<{ answer?: string }>;
    };
    if (typeof apiWithBtw.askArtexBtw === 'function') {
      void Promise.resolve()
        .then(() =>
          apiWithBtw.askArtexBtw!({
            question,
            session_context: sessionContext,
            ...(requestModel ? { model: requestModel } : {}),
          }),
        )
        .then((response) => {
          const candidate =
            response && typeof response.answer === 'string' ? response.answer : '';
          appendAnswer(candidate.trim() || buildSideAnswer(question));
        })
        .catch(() => {
          appendAnswer(buildSideAnswer(question));
        });
      return;
    }
    if (typeof live.sendMessage === 'function') {
      void Promise.resolve()
        .then(() =>
          live.sendMessage!({
            message: question,
            ...(requestModel ? { model: requestModel } : {}),
          }),
        )
        .then((response) => {
          const candidate =
            response && typeof response.response === 'string'
              ? response.response
              : response && typeof response.content === 'string'
                ? response.content
                : response && typeof response.answer === 'string'
                  ? response.answer
                  : '';
          appendAnswer(candidate.trim() || buildSideAnswer(question));
        })
        .catch(() => {
          appendAnswer(buildSideAnswer(question));
        });
      return;
    }
    sideTimerRef.current = window.setTimeout(() => {
      sideTimerRef.current = null;
      if (sideGenerationRef.current !== generation) return;
      setSideMessages((prev) => [
        ...prev,
        { id: uid('side'), role: 'assistant', content: buildSideAnswer(question) },
      ]);
      setSideBusy(false);
    }, 720);
  };

  /* ── Render ────────────────────────────────────────────────────────────── */

  const messages = activeConversation?.messages ?? [];
  const canSend = input.trim().length > 0 || attachments.length > 0;
  const filterAgent =
    agentFilter === 'all' ? null : agentById(agents, agentFilter);

  const deleteCount = deleteRequest?.ids.length ?? 0;
  const deleteTitle =
    deleteCount === 1
      ? 'Delete conversation?'
      : `Delete ${deleteCount} conversation${deleteCount === 1 ? '' : 's'}?`;

  return (
    <div className={`aw-conv${mobileListOpen ? ' is-list-open' : ''}`}>
      {mobileListOpen ? (
        <button
          type="button"
          className="aw-conv-list-scrim"
          aria-label="Close conversations"
          onClick={() => setMobileListOpen(false)}
        />
      ) : null}

      <aside className="aw-conv-list" aria-label="Conversation list">
        <div className="aw-conv-list-head">
          <div className="aw-conv-list-title">
            <h2>Conversations</h2>
            <span className="aw-count-pill">{conversations.length}</span>
            {runningSessionCount > 0 ? (
              <span className="aw-running-pill" role="status" aria-live="polite">
                <i aria-hidden="true" />
                {runningSessionCount} running
              </span>
            ) : null}
          </div>
          <button
            type="button"
            className="aw-icon-btn aw-conv-list-close"
            aria-label="Close conversations"
            onClick={() => setMobileListOpen(false)}
          >
            <X size={17} aria-hidden="true" />
          </button>
        </div>

        <div className="aw-conv-list-actions">
          <Button
            variant="primary"
            icon={Plus}
            className="aw-new-conv-btn"
            onClick={handleNewConversation}
          >
            New conversation
          </Button>
        </div>

        <div className="aw-conv-toolbar">
          {!selectMode ? (
            <>
              <div className="aw-filter-wrap" ref={filterRef}>
                <button
                  type="button"
                  className="aw-filter-btn"
                  aria-haspopup="listbox"
                  aria-expanded={filterOpen}
                  aria-label={`Filter by agent: ${filterAgent ? filterAgent.name : 'All agents'}`}
                  onClick={() => setFilterOpen((prev) => !prev)}
                >
                  {filterAgent ? (
                    <span
                      className="aw-agent-dot"
                      style={{
                        backgroundColor: filterAgent.accent ?? AGENT_ACCENTS[filterAgent.id],
                      }}
                      aria-hidden="true"
                    />
                  ) : null}
                  <span>{filterAgent ? filterAgent.name : 'All agents'}</span>
                  <ChevronDown size={13} aria-hidden="true" />
                </button>
                {filterOpen ? (
                  <div className="aw-menu aw-filter-menu" role="listbox" aria-label="Filter by agent">
                    <button
                      type="button"
                      role="option"
                      aria-selected={agentFilter === 'all'}
                      className={`aw-menu-item${agentFilter === 'all' ? ' is-selected' : ''}`}
                      onClick={() => {
                        setAgentFilter('all');
                        setFilterOpen(false);
                      }}
                    >
                      <span className="aw-menu-check" aria-hidden="true">
                        {agentFilter === 'all' ? <Check size={13} /> : null}
                      </span>
                      <span>All agents</span>
                      <span className="aw-menu-count">{conversations.length}</span>
                    </button>
                    {agents.map((agent) => {
                      const count = conversations.filter(
                        (conv) => conv.agentId === agent.id,
                      ).length;
                      return (
                        <button
                          key={agent.id}
                          type="button"
                          role="option"
                          aria-selected={agentFilter === agent.id}
                          className={`aw-menu-item${agentFilter === agent.id ? ' is-selected' : ''}`}
                          onClick={() => {
                            setAgentFilter(agent.id);
                            setFilterOpen(false);
                          }}
                        >
                          <span className="aw-menu-check" aria-hidden="true">
                            {agentFilter === agent.id ? <Check size={13} /> : null}
                          </span>
                          <AgentMark agentId={agent.id} agents={agents} size="xs" />
                          <span>{agent.name}</span>
                          <span className="aw-menu-count">{count}</span>
                        </button>
                      );
                    })}
                  </div>
                ) : null}
              </div>
              <span className="aw-conv-total">{filteredConversations.length} total</span>
              <button
                type="button"
                className="aw-text-btn"
                onClick={() => {
                  setSelectMode(true);
                  setBulkSelected([]);
                }}
              >
                Select
              </button>
            </>
          ) : (
            <>
              <button type="button" className="aw-text-btn" onClick={toggleSelectAll}>
                {allVisibleSelected ? 'Clear all' : 'Select all'}
              </button>
              <span className="aw-conv-total">{bulkSelected.length} selected</span>
              <button
                type="button"
                className="aw-text-btn is-danger"
                disabled={bulkSelected.length === 0}
                onClick={() => requestDelete(bulkSelected)}
              >
                Delete
              </button>
              <button
                type="button"
                className="aw-text-btn"
                onClick={() => {
                  setSelectMode(false);
                  setBulkSelected([]);
                }}
              >
                Done
              </button>
            </>
          )}
        </div>

        <div className="aw-conv-scroll">
          {conversations.length === 0 ? (
            <div className="aw-conv-empty">
              <MessagesSquare size={20} aria-hidden="true" />
              <p>No conversations yet</p>
              <span>Start a new conversation with the Main agent.</span>
            </div>
          ) : groups.length === 0 ? (
            <div className="aw-conv-empty">
              <MessagesSquare size={20} aria-hidden="true" />
              <p>No conversations with this agent</p>
              <Button
                variant="secondary"
                size="sm"
                onClick={() => setAgentFilter('all')}
              >
                Show all agents
              </Button>
            </div>
          ) : (
            groups.map((group) => (
              <section className="aw-conv-group" key={group.label}>
                <div className="aw-conv-group-label">
                  <span>{group.label}</span>
                  <span className="aw-conv-group-count">{group.items.length}</span>
                </div>
                {group.items.map((conv) => (
                  <ConversationItem
                    key={conv.id}
                    conversation={conv}
                    agent={agentById(agents, conv.agentId)}
                    agents={agents}
                    active={conv.id === activeConversationId}
                    selectMode={selectMode}
                    bulkSelected={bulkSelected.includes(conv.id)}
                    renaming={renamingId === conv.id}
                    renameDraft={renameDraft}
                    onSelect={() => selectConversation(conv.id)}
                    onToggleBulk={() => toggleBulk(conv.id)}
                    onRenameStart={() => startRename(conv)}
                    onRenameChange={setRenameDraft}
                    onRenameCommit={commitRename}
                    onRenameCancel={cancelRename}
                    onTogglePin={() => handleTogglePin(conv.id)}
                    onDuplicate={() => handleDuplicate(conv)}
                    onDelete={() => requestDelete([conv.id])}
                  />
                ))}
              </section>
            ))
          )}
        </div>
      </aside>

      <section className="aw-chat" aria-label="Agent chat">
        <header className="aw-chat-head">
          <div className="aw-chat-head-left">
            <button
              type="button"
              className="aw-icon-btn aw-chat-list-toggle"
              aria-label="Open conversations"
              onClick={() => setMobileListOpen(true)}
            >
              <MessagesSquare size={18} aria-hidden="true" />
            </button>
            <AgentMark agentId={activeAgent.id} agents={agents} size="md" />
            <div className="aw-chat-head-text">
              <h1>{activeAgent.name}</h1>
              <p>{activeAgent.description}</p>
            </div>
          </div>
          <div className="aw-chat-head-actions">
            {activeConversation && messages.length > 0 ? (
              <>
                <IconButton
                  label={chatFindOpen ? 'Close search in conversation' : 'Search in conversation'}
                  icon={Search}
                  onClick={() => {
                    setChatFindOpen((prev) => !prev);
                    if (chatFindOpen) setChatFindQuery('');
                  }}
                />
                <div className="aw-todo-wrap" ref={exportWrapRef}>
                  <Button
                    variant={exportOpen ? 'primary' : 'secondary'}
                    size="sm"
                    icon={Download}
                    onClick={() => setExportOpen((prev) => !prev)}
                    aria-expanded={exportOpen}
                  >
                    Export
                  </Button>
                  {exportOpen ? (
                    <div className="aw-menu aw-export-menu" role="menu" aria-label="Export conversation">
                      <button
                        type="button"
                        role="menuitem"
                        className="aw-menu-item"
                        onClick={() => {
                          const slug = activeConversation.title
                            .toLowerCase()
                            .replace(/[^a-z0-9]+/g, '-')
                            .replace(/^-|-$/g, '') || 'conversation';
                          const md = [
                            `# ${activeConversation.title}`,
                            '',
                            ...messages.flatMap((m) => [
                              `## ${m.role === 'user' ? 'User' : activeAgent.name} (${formatFullDateTime(m.createdAt)})`,
                              '',
                              m.content,
                              '',
                            ]),
                          ].join('\n');
                          downloadTextFile(`${slug}.md`, md, 'text/markdown;charset=utf-8');
                          setExportOpen(false);
                          toast('Exported conversation as Markdown', 'success');
                        }}
                      >
                        <FileText size={14} aria-hidden="true" />
                        <span>Download Markdown (.md)</span>
                      </button>
                      <button
                        type="button"
                        role="menuitem"
                        className="aw-menu-item"
                        onClick={() => {
                          const slug = activeConversation.title
                            .toLowerCase()
                            .replace(/[^a-z0-9]+/g, '-')
                            .replace(/^-|-$/g, '') || 'conversation';
                          downloadTextFile(
                            `${slug}.json`,
                            JSON.stringify(activeConversation, null, 2),
                            'application/json;charset=utf-8',
                          );
                          setExportOpen(false);
                          toast('Exported conversation as JSON', 'success');
                        }}
                      >
                        <Download size={14} aria-hidden="true" />
                        <span>Download JSON (.json)</span>
                      </button>
                    </div>
                  ) : null}
                </div>
              </>
            ) : null}
            {latestTodos.length > 0 ? (
              <div className="aw-todo-wrap" ref={todoWrapRef}>
                <Button
                  variant={todoOpen ? 'primary' : 'secondary'}
                  size="sm"
                  icon={CheckSquare}
                  onClick={() => setTodoOpen((prev) => !prev)}
                  aria-expanded={todoOpen}
                  className="aw-todo-toggle"
                >
                  {`Todos ${completedTodoCount}/${latestTodos.length}`}
                </Button>
                {todoOpen ? (
                  <div className="aw-todo-popover" role="region" aria-label="Task checklist">
                    <div className="aw-todo-head">
                      <span>Live Checklist</span>
                      <span>
                        {completedTodoCount}/{latestTodos.length} done
                      </span>
                    </div>
                    <ul className="aw-todo-list">
                      {latestTodos.map((item) => (
                        <li key={item.id} className={`aw-todo-item is-${item.status}`}>
                          {item.status === 'completed' ? (
                            <Check size={13} aria-hidden="true" />
                          ) : item.status === 'in_progress' ? (
                            <Loader2 size={13} className="aw-spin" aria-hidden="true" />
                          ) : (
                            <Circle size={13} aria-hidden="true" />
                          )}
                          <span>{item.text}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </div>
            ) : null}
            <Button
              variant={sideOpen ? 'primary' : 'secondary'}
              size="sm"
              icon={MessageCircleQuestion}
              onClick={() => setSideOpen((prev) => !prev)}
              aria-pressed={sideOpen}
              className="aw-side-toggle"
            >
              Side question
            </Button>
          </div>
        </header>

        <div className={`aw-chat-body${sideOpen ? ' has-side' : ''}`}>
          <section className="aw-chat-main">
            {chatFindOpen ? (
              <div className="aw-chat-find-bar" role="search">
                <Search size={13} aria-hidden="true" />
                <input
                  type="text"
                  value={chatFindQuery}
                  onChange={(e) => setChatFindQuery(e.target.value)}
                  placeholder="Filter messages in this conversation…"
                  aria-label="Filter messages in conversation"
                  autoFocus
                />
                {chatFindQuery.trim() ? (
                  <span className="aw-msg-stats-pill">
                    {
                      messages.filter((m) =>
                        m.content.toLowerCase().includes(chatFindQuery.trim().toLowerCase()),
                      ).length
                    }
                    /{messages.length}
                  </span>
                ) : null}
                <button
                  type="button"
                  onClick={() => {
                    setChatFindQuery('');
                    setChatFindOpen(false);
                  }}
                  aria-label="Close conversation search"
                >
                  <X size={13} aria-hidden="true" />
                </button>
              </div>
            ) : null}
            <div
              className="aw-messages"
              ref={messagesRef}
              onScroll={handleMessagesScroll}
              role="log"
              aria-live="polite"
              aria-label={`${activeAgent.name} conversation`}
            >
              <div className="aw-messages-inner">
                {!activeConversation ? (
                  <div className="aw-chat-welcome">
                    <MessagesSquare size={22} aria-hidden="true" />
                    <h2>No conversation selected</h2>
                    <p>Start a new conversation to talk with the Main agent.</p>
                    <Button variant="primary" icon={Plus} onClick={handleNewConversation}>
                      New conversation
                    </Button>
                  </div>
                ) : messages.length === 0 ? (
                  <div className="aw-chat-welcome">
                    <AgentMark agentId={activeAgent.id} agents={agents} size="lg" />
                    <h2>What should we work on?</h2>
                    <p>{activeAgent.description}</p>
                    <div className="aw-starters">
                      {(STARTER_PROMPTS[activeAgent.id] ?? STARTER_PROMPTS.main).map(
                        (prompt) => (
                          <button
                            key={prompt}
                            type="button"
                            className="aw-starter"
                            onClick={() => submitMessage(prompt)}
                          >
                            <Sparkles size={13} aria-hidden="true" />
                            <span>{prompt}</span>
                            <CornerDownLeft size={12} aria-hidden="true" />
                          </button>
                        ),
                      )}
                    </div>
                  </div>
                ) : (
                  (chatFindQuery.trim()
                    ? messages.filter((m) =>
                        m.content.toLowerCase().includes(chatFindQuery.trim().toLowerCase()),
                      )
                    : messages
                  ).map((msg, index, arr) => {
                    const prev = arr[index - 1];
                    const showDivider =
                      index === 0 ||
                      new Date(msg.createdAt).toDateString() !==
                        new Date(prev.createdAt).toDateString();
                    return (
                      <React.Fragment key={msg.id}>
                        {showDivider ? (
                          <div className="aw-date-divider">
                            <span>{dateDividerLabel(msg.createdAt)}</span>
                          </div>
                        ) : null}
                        <MessageBubble
                          message={msg}
                          defaultAgentId={activeConversation.agentId}
                          agents={agents}
                          onCopy={handleCopy}
                          onRedo={handleRedoMessage}
                          redoDisabled={isStreamingHere}
                          ephemeralError={ephemeralErrorIds.has(msg.id)}
                          streamPhase={
                            streamStates[activeConversation.id]?.msgId === msg.id
                              ? streamStates[activeConversation.id].phase
                              : null
                          }
                        />
                      </React.Fragment>
                    );
                  })
                )}
              </div>
            </div>

            {showScrollBottom ? (
              <button
                type="button"
                className="aw-scroll-bottom-btn"
                onClick={jumpToBottom}
                aria-label="Scroll to latest message"
              >
                <ArrowDown size={14} aria-hidden="true" />
                <span>Jump to latest</span>
              </button>
            ) : null}

            {activeConversation ? (
              <div className="aw-composer-zone">
                <form
                  className="aw-composer"
                  onSubmit={(event) => {
                    event.preventDefault();
                    if (isStreamingHere) return;
                    submitMessage();
                  }}
                >
                  {attachments.length > 0 ? (
                    <div className="aw-composer-attachments">
                      {attachments.map((file) => (
                        <span className="aw-composer-chip" key={file.id}>
                          <FileText size={12} aria-hidden="true" />
                          <span className="aw-composer-chip-name">{file.name}</span>
                          <span className="aw-composer-chip-size">{formatBytes(file.size)}</span>
                          <button
                            type="button"
                            aria-label={`Remove ${file.name}`}
                            onClick={() =>
                              setAttachments((prev) =>
                                prev.filter((item) => item.id !== file.id),
                              )
                            }
                          >
                            <X size={11} aria-hidden="true" />
                          </button>
                        </span>
                      ))}
                    </div>
                  ) : null}

                  {input.startsWith('/') && !/\s/.test(input) ? (
                    (() => {
                      const q = input.toLowerCase();
                      const matches = SLASH_COMMANDS.filter((item) => item.cmd.startsWith(q));
                      if (matches.length === 0) return null;
                      const safeIdx = Math.min(slashIndex, matches.length - 1);
                      const runSlash = (cmd: string) => {
                        setSlashIndex(0);
                        if (cmd === '/tree') {
                          setInput('Show the directory tree of this workspace using a ```tree card.');
                        } else if (cmd === '/code') {
                          setInput('Audit the key files for bugs, edge cases, and improvements.');
                        } else if (cmd === '/find') {
                          setInput('');
                          setChatFindOpen(true);
                        } else if (cmd === '/export') {
                          setInput('');
                          setExportOpen(true);
                        } else if (cmd === '/model') {
                          setInput('');
                          setModelOpen(true);
                        } else if (cmd === '/side') {
                          setInput('');
                          setSideOpen(true);
                        } else if (cmd === '/clear') {
                          setInput('');
                          if (activeConversationId) draftsRef.current[activeConversationId] = '';
                        }
                        composerRef.current?.focus();
                      };
                      return (
                        <div className="aw-slash-menu" role="listbox" aria-label="Slash commands">
                          {matches.map((item, idx) => (
                            <button
                              key={item.cmd}
                              type="button"
                              role="option"
                              aria-selected={idx === safeIdx}
                              className={`aw-slash-item${idx === safeIdx ? ' is-active' : ''}`}
                              onMouseDown={(e) => {
                                e.preventDefault();
                                runSlash(item.cmd);
                              }}
                            >
                              <strong>{item.cmd}</strong>
                              <span>{item.label}</span>
                              <em>{item.hint}</em>
                            </button>
                          ))}
                        </div>
                      );
                    })()
                  ) : null}

                  <textarea
                    ref={composerRef}
                    className="aw-composer-input"
                    value={input}
                    rows={1}
                    placeholder={`Ask ${activeAgent.name} anything… use @ to reference context, / for commands`}
                    aria-label={`Message ${activeAgent.name}`}
                    onChange={(event) => {
                      const next = event.target.value;
                      if (activeConversationId) draftsRef.current[activeConversationId] = next;
                      setSlashIndex(0);
                      setInput(next);
                    }}
                    onKeyDown={(event) => {
                      if (input.startsWith('/') && !/\s/.test(input)) {
                        const q = input.toLowerCase();
                        const matches = SLASH_COMMANDS.filter((item) => item.cmd.startsWith(q));
                        if (matches.length > 0) {
                          if (event.key === 'ArrowDown') {
                            event.preventDefault();
                            setSlashIndex((prev) => (prev + 1) % matches.length);
                            return;
                          }
                          if (event.key === 'ArrowUp') {
                            event.preventDefault();
                            setSlashIndex((prev) => (prev - 1 + matches.length) % matches.length);
                            return;
                          }
                          if (event.key === 'Escape') {
                            event.preventDefault();
                            setInput('');
                            return;
                          }
                          if ((event.key === 'Tab' || event.key === 'Enter') && !event.shiftKey) {
                            event.preventDefault();
                            const chosen = matches[Math.min(slashIndex, matches.length - 1)];
                            if (chosen.cmd === '/tree') {
                              setInput('Show the directory tree of this workspace using a ```tree card.');
                            } else if (chosen.cmd === '/code') {
                              setInput('Audit the key files for bugs, edge cases, and improvements.');
                            } else if (chosen.cmd === '/find') {
                              setInput('');
                              setChatFindOpen(true);
                            } else if (chosen.cmd === '/export') {
                              setInput('');
                              setExportOpen(true);
                            } else if (chosen.cmd === '/model') {
                              setInput('');
                              setModelOpen(true);
                            } else if (chosen.cmd === '/side') {
                              setInput('');
                              setSideOpen(true);
                            } else {
                              setInput('');
                            }
                            setSlashIndex(0);
                            return;
                          }
                        }
                      }
                      if (event.key === 'Enter' && !event.shiftKey) {
                        if (event.nativeEvent.isComposing) return;
                        event.preventDefault();
                        if (!isStreamingHere) submitMessage();
                      }
                    }}
                  />

                  <input
                    ref={fileInputRef}
                    type="file"
                    multiple
                    className="aw-visually-hidden"
                    tabIndex={-1}
                    aria-hidden="true"
                    onChange={handleFileChange}
                  />

                  {isVoiceActive || voice.note ? (
                    <div className={`aw-stt-bar${isVoiceActive ? ' is-live' : ' is-note'}`} role="status" aria-live="polite">
                      {isVoiceActive ? (
                        <div className="aw-stt-wave">
                          <WhisperFlowBand levelRef={voice.levelRef} active={isVoiceActive} height={42} />
                        </div>
                      ) : null}
                      <div className="aw-stt-meta">
                        <span className="aw-stt-pill">
                          <i aria-hidden="true" />
                          {voice.state === 'starting'
                            ? 'Starting mic…'
                            : voice.usingRecorder
                              ? sttBackendLabel
                                ? `Recording · ${sttBackendLabel}`
                                : 'Recording audio'
                              : 'Listening · Live STT'}
                        </span>
                        {isVoiceActive ? (
                          <span className="aw-stt-timer" aria-label="Recording duration">
                            {`${String(Math.floor(sttElapsedSec / 60)).padStart(2, '0')}:${String(sttElapsedSec % 60).padStart(2, '0')}`}
                          </span>
                        ) : null}
                        {voice.usingRecorder ? <RecorderBadge /> : null}
                        {sttInterim ? (
                          <span className="aw-stt-interim">“{sttInterim}”</span>
                        ) : voice.note ? (
                          <span className="aw-stt-note">{voice.note}</span>
                        ) : (
                          <span className="aw-stt-hint">Speak naturally — words stream live into the composer</span>
                        )}
                      </div>
                      {isVoiceActive ? (
                        <div className="aw-stt-controls">
                          <select
                            className="aw-stt-lang"
                            value={sttLanguage}
                            onChange={(e) => setSttLanguage(e.target.value)}
                            aria-label="Speech recognition language"
                          >
                            <option value="en-IN">en-IN</option>
                            <option value="en-US">en-US</option>
                            <option value="en-GB">en-GB</option>
                            <option value="hi-IN">hi-IN</option>
                            <option value="es-ES">es-ES</option>
                            <option value="fr-FR">fr-FR</option>
                            <option value="de-DE">de-DE</option>
                            <option value="ja-JP">ja-JP</option>
                          </select>
                          <label className="aw-stt-autosend">
                            <input
                              type="checkbox"
                              checked={sttAutoSend}
                              onChange={(e) => setSttAutoSend(e.target.checked)}
                            />
                            <span>Auto-send</span>
                          </label>
                          <button
                            type="button"
                            className="aw-stt-stop"
                            onClick={() => {
                              setSttInterim('');
                              voice.stop();
                            }}
                          >
                            Stop
                          </button>
                        </div>
                      ) : null}
                    </div>
                  ) : null}

                  <div className="aw-composer-bar">
                    <div className="aw-composer-left">
                      <IconButton
                        label="Attach files"
                        icon={Paperclip}
                        iconSize={16}
                        onClick={() => fileInputRef.current?.click()}
                      />
                      <IconButton
                        label="Reference context (@)"
                        icon={AtSign}
                        iconSize={16}
                        onClick={insertReference}
                      />
                      <div className="aw-model-wrap">
                        <button
                          ref={modelTriggerRef}
                          type="button"
                          className="aw-model-btn"
                          aria-haspopup="listbox"
                          aria-expanded={modelOpen}
                          aria-label={`Model: ${selectedModel.name}`}
                          onClick={() => {
                            setModelOpen((prev) => {
                              if (!prev) recomputeModelMenuPos();
                              return !prev;
                            });
                          }}
                        >
                          <span
                            className={`aw-health-dot is-${modelHealthById[selectedModel.id]?.status ?? 'idle'}`}
                            aria-hidden="true"
                          />
                          <Cpu size={14} aria-hidden="true" />
                          <span>{selectedModel.name}</span>
                          <ChevronDown size={13} aria-hidden="true" />
                        </button>
                        {modelOpen && typeof document !== 'undefined'
                          ? createPortal(
                              <div
                                ref={modelMenuRef}
                                className="aw-menu aw-model-menu is-portal"
                                role="listbox"
                                aria-label="Select model"
                                style={{
                                  left: `${modelMenuPos?.left ?? 16}px`,
                                  width: `${modelMenuPos?.width ?? 360}px`,
                                  ...(modelMenuPos?.bottom !== undefined
                                    ? { bottom: `${modelMenuPos.bottom}px` }
                                    : { top: `${modelMenuPos?.top ?? 16}px` }),
                                  maxHeight: `${modelMenuPos?.maxHeight ?? 420}px`,
                                }}
                              >
                                <div className="aw-model-menu-head">
                                  <span className="aw-menu-label">
                                    Models ({filteredModelOptions.length}/{modelOptions.length})
                                  </span>
                                  <div className="aw-model-head-actions">
                                    <button
                                      type="button"
                                      className={`aw-model-filter-pill${modelHealthFilter === 'healthy' ? ' is-active' : ''}`}
                                      aria-pressed={modelHealthFilter === 'healthy'}
                                      onClick={() =>
                                        setModelHealthFilter((prev) =>
                                          prev === 'healthy' ? 'all' : 'healthy',
                                        )
                                      }
                                    >
                                      Healthy
                                    </button>
                                    <button
                                      type="button"
                                      className="aw-model-refresh"
                                      aria-label="Refresh model catalog"
                                      disabled={modelsRefreshing}
                                      onClick={() => void refreshModels()}
                                    >
                                      <RefreshCw
                                        size={12}
                                        className={modelsRefreshing ? 'aw-spin' : undefined}
                                        aria-hidden="true"
                                      />
                                      <span>Refresh</span>
                                    </button>
                                  </div>
                                </div>
                                <div className="aw-model-search">
                                  <Search size={13} aria-hidden="true" />
                                  <input
                                    type="text"
                                    value={modelQuery}
                                    onChange={(event) => setModelQuery(event.target.value)}
                                    placeholder="Filter NVIDIA NIM & local models…"
                                    aria-label="Filter models"
                                    autoFocus
                                  />
                                  {modelQuery ? (
                                    <button
                                      type="button"
                                      aria-label="Clear model filter"
                                      onClick={() => setModelQuery('')}
                                    >
                                      <X size={12} aria-hidden="true" />
                                    </button>
                                  ) : null}
                                </div>
                                <div className="aw-model-list">
                                  {filteredModelOptions.length === 0 ? (
                                    <div className="aw-model-empty">No models match “{modelQuery}”</div>
                                  ) : (
                                    filteredModelOptions.map((option) => (
                                      <button
                                        key={option.id}
                                        type="button"
                                        role="option"
                                        aria-selected={option.id === selectedModel.id}
                                        className={`aw-model-option${
                                          option.id === selectedModel.id ? ' is-selected' : ''
                                        }`}
                                        onClick={() => {
                                          setModelId(option.id);
                                          setModelOpen(false);
                                          toast(`Model switched to ${option.name}`, 'info');
                                        }}
                                      >
                                        <span className="aw-model-option-main">
                                          <span className="aw-model-option-title">
                                            <span
                                              className={`aw-health-dot is-${modelHealthById[option.id]?.status ?? 'idle'}`}
                                              aria-hidden="true"
                                            />
                                            <strong>{option.name}</strong>
                                            {modelHealthById[option.id]?.is_open ? (
                                              <span className="aw-model-health-badge is-open">
                                                open · {Math.round(modelHealthById[option.id].remaining_cooldown_s)}s
                                              </span>
                                            ) : modelHealthById[option.id]?.status === 'degraded' ? (
                                              <span className="aw-model-health-badge is-degraded">
                                                {modelHealthById[option.id].consecutive_failures} fail
                                              </span>
                                            ) : null}
                                          </span>
                                          <span>
                                            {option.provider} · {option.context}
                                          </span>
                                          {option.description ? (
                                            <em className="aw-model-option-desc">{option.description}</em>
                                          ) : null}
                                        </span>
                                        {option.id === selectedModel.id ? (
                                          <Check size={14} aria-hidden="true" />
                                        ) : null}
                                      </button>
                                    ))
                                  )}
                                </div>
                              </div>,
                              document.body,
                            )
                          : null}
                      </div>
                    </div>

                    <div className="aw-composer-right">
                      {(() => {
                        const convChars = messages.reduce(
                          (acc, item) => acc + (item.content?.length ?? 0),
                          input.length,
                        );
                        const estTokens = Math.ceil(convChars / 4);
                        const win = selectedModel.contextWindow ?? 0;
                        if (estTokens === 0 && win <= 0) return null;
                        const pct = win > 0 ? Math.min(100, Math.round((estTokens / win) * 100)) : 0;
                        const tone =
                          win > 0 && pct >= 85 ? ' is-danger' : win > 0 && pct >= 60 ? ' is-warn' : '';
                        return (
                          <span
                            className={`aw-ctx-meter${tone}`}
                            title={
                              win > 0
                                ? `Estimated ~${estTokens} tokens of ${win.toLocaleString()} context`
                                : `Estimated ~${estTokens} tokens in current conversation`
                            }
                          >
                            {win > 0
                              ? `~${formatCompactTokens(estTokens)}/${formatCompactTokens(win)} · ${pct}%`
                              : `~${formatCompactTokens(estTokens)} tok`}
                          </span>
                        );
                      })()}
                      <span className="aw-composer-hint">Enter to send · Shift+Enter new line</span>
                      <button
                        type="button"
                        className={`aw-mic-btn${isVoiceActive ? ' is-listening' : ''}${
                          voice.state === 'denied' || voice.state === 'unsupported' ? ' is-error' : ''
                        }`}
                        aria-label={isVoiceActive ? 'Stop voice dictation' : 'Start voice dictation (STT)'}
                        aria-pressed={isVoiceActive}
                        title={
                          isVoiceActive
                            ? 'Stop voice dictation'
                            : 'Voice dictation — live Web Speech STT with waveform'
                        }
                        onClick={() => {
                          if (isVoiceActive) {
                            setSttInterim('');
                            voice.stop();
                          } else {
                            void voice.start();
                          }
                        }}
                      >
                        {voice.state === 'denied' || voice.state === 'unsupported' ? (
                          <MicOff size={15} aria-hidden="true" />
                        ) : (
                          <Mic size={15} aria-hidden="true" />
                        )}
                      </button>
                      {isStreamingHere ? (
                        <button
                          type="button"
                          className="aw-send-btn is-stop"
                          aria-label="Stop generating"
                          title="Stop generating"
                          onClick={handleStop}
                        >
                          <Square size={13} fill="currentColor" aria-hidden="true" />
                        </button>
                      ) : (
                        <button
                          type="submit"
                          className="aw-send-btn"
                          aria-label="Send message"
                          title="Send message"
                          disabled={!canSend}
                        >
                          <ArrowUp size={16} aria-hidden="true" />
                        </button>
                      )}
                    </div>
                  </div>
                </form>

                <div className="aw-chat-foot">
                  <span
                    className={`aw-foot-status${isStreamingHere ? ' is-busy' : ''}`}
                    role="status"
                    aria-live="polite"
                  >
                    <i aria-hidden="true" />
                    {statusText}
                  </span>
                  <span className="aw-foot-tokens">
                    {formatNumber(tokenCount)} tokens · {selectedModel.context}
                  </span>
                </div>
              </div>
            ) : null}
          </section>

          {sideOpen ? (
            <aside className="aw-side-panel" aria-label="Side question">
              <header className="aw-side-head">
                <div>
                  <span className="aw-overline">Side thread</span>
                  <h2>Side question</h2>
                  <p>Ask quickly without interrupting the {activeAgent.name}.</p>
                </div>
                <IconButton
                  label="Close side question"
                  icon={X}
                  onClick={() => setSideOpen(false)}
                />
              </header>

              <div className="aw-side-messages" ref={sideScrollRef}>
                {sideMessages.length === 0 ? (
                  <div className="aw-side-intro">
                    <span className="aw-side-icon" aria-hidden="true">
                      <MessageCircleQuestion size={18} />
                    </span>
                    <h3>Quick aside, same context</h3>
                    <p>
                      Side questions don’t add to the main transcript or change what the{' '}
                      {activeAgent.name} is working on.
                    </p>
                    <div className="aw-side-suggestions">
                      {[
                        'Which tools are enabled?',
                        'Summarize this conversation',
                        'What needs approval?',
                      ].map((suggestion) => (
                        <button
                          key={suggestion}
                          type="button"
                          className="aw-side-suggestion"
                          onClick={() => askSideQuestion(suggestion)}
                        >
                          <span>{suggestion}</span>
                          <CornerDownLeft size={12} aria-hidden="true" />
                        </button>
                      ))}
                    </div>
                  </div>
                ) : (
                  sideMessages.map((msg) => (
                    <div key={msg.id} className={`aw-side-msg aw-side-msg-${msg.role}`}>
                      <div className="aw-side-bubble">{msg.content}</div>
                    </div>
                  ))
                )}
                {sideBusy ? (
                  <div className="aw-side-msg aw-side-msg-assistant">
                    <div className="aw-side-bubble aw-side-typing" aria-label="Thinking">
                      <span />
                      <span />
                      <span />
                    </div>
                  </div>
                ) : null}
              </div>

              <form
                className="aw-side-form"
                onSubmit={(event) => {
                  event.preventDefault();
                  askSideQuestion(sideInput);
                }}
              >
                <input
                  type="text"
                  value={sideInput}
                  placeholder="Ask a side question…"
                  aria-label="Side question input"
                  disabled={sideBusy}
                  onChange={(event) => setSideInput(event.target.value)}
                />
                <button
                  type="submit"
                  className="aw-side-send"
                  aria-label="Send side question"
                  disabled={!sideInput.trim() || sideBusy}
                >
                  <ArrowUp size={15} aria-hidden="true" />
                </button>
              </form>
              <p className="aw-side-foot">Kept separate from the main conversation</p>
            </aside>
          ) : null}
        </div>
      </section>

      <Modal
        open={Boolean(deleteRequest)}
        title={deleteTitle}
        description={
          liveHistoryMode
            ? deleteCount === 1
              ? "This removes the conversation and its messages from synced workspace history. This can't be undone."
              : "This removes the selected conversations and their messages from synced workspace history. This can't be undone."
            : deleteCount === 1
              ? "This removes the conversation and its messages from this browser. This can't be undone."
              : "This removes the selected conversations and their messages from this browser. This can't be undone."
        }
        onClose={() => setDeleteRequest(null)}
        size="sm"
        footer={
          <>
            <Button variant="secondary" onClick={() => setDeleteRequest(null)}>
              Cancel
            </Button>
            <Button variant="danger" icon={Trash2} onClick={confirmDelete}>
              Delete{deleteCount > 1 ? ` ${deleteCount}` : ''}
            </Button>
          </>
        }
      >
        {deleteRequest && deleteRequest.ids.length === 1 ? (
          <p className="aw-modal-note">
            <strong>{conversations.find((conv) => conv.id === deleteRequest.ids[0])?.title}</strong>
          </p>
        ) : (
          <p className="aw-modal-note">The pinned and grouped list will update immediately.</p>
        )}
      </Modal>
    </div>
  );
};

export default ConversationWorkspace;
