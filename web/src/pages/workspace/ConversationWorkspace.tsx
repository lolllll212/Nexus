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
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  ArrowUp,
  AtSign,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  CornerDownLeft,
  Cpu,
  FileText,
  Loader2,
  MessageCircleQuestion,
  MessagesSquare,
  MoreHorizontal,
  Paperclip,
  Pencil,
  Pin,
  PinOff,
  Plus,
  ShieldAlert,
  Sparkles,
  Square,
  Trash2,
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
  formatBytes,
  formatClock,
  formatDuration,
  formatFullDateTime,
  formatListTime,
  formatNumber,
  modelById,
  nowIso,
  uid,
  type AgentConfig,
  type AgentId,
  type ChatMessage,
  type Conversation,
  type MessageAttachment,
  type ToolRun,
} from './workspaceData';
import {
  AgentMark,
  Button,
  IconButton,
  Modal,
  copyText,
  useDismissable,
  useStoredState,
  useToast,
} from './ViewPrimitives';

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

/* ── Markdown body ────────────────────────────────────────────────────────── */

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
        table: ({ children }) => (
          <div className="aw-md-table">
            <table>{children}</table>
          </div>
        ),
      }}
    >
      {content}
    </ReactMarkdown>
  </div>
);

/* ── Inline tool execution row ────────────────────────────────────────────── */

const ToolRunRow: React.FC<{ run: ToolRun }> = ({ run }) => {
  const [open, setOpen] = useState(false);

  let statusLabel = 'Done';
  let StatusIcon = Check;
  if (run.status === 'running') {
    statusLabel = 'Running';
    StatusIcon = Loader2;
  } else if (run.status === 'error') {
    statusLabel = 'Failed';
    StatusIcon = X;
  } else if (run.status === 'awaiting') {
    statusLabel = 'Awaiting approval';
    StatusIcon = ShieldAlert;
  } else if (run.status === 'stopped') {
    statusLabel = 'Stopped';
    StatusIcon = Square;
  }

  return (
    <div className={`aw-tool-run aw-tool-run-${run.status}${open ? ' is-open' : ''}`}>
      <button
        type="button"
        className="aw-tool-row"
        aria-expanded={open}
        onClick={() => setOpen((prev) => !prev)}
      >
        <span className={`aw-tool-status is-${run.status}`} aria-hidden="true">
          <StatusIcon size={12} className={run.status === 'running' ? 'aw-spin' : undefined} />
        </span>
        <span className="aw-tool-name">{run.tool}</span>
        <span className="aw-tool-summary">{run.summary}</span>
        <span className="aw-tool-duration">
          {run.status === 'running'
            ? 'running…'
            : run.durationMs !== undefined
              ? formatDuration(run.durationMs)
              : statusLabel}
        </span>
        <ChevronRight size={14} className="aw-tool-chevron" aria-hidden="true" />
      </button>
      {open ? (
        <div className="aw-tool-detail">
          <div className="aw-tool-detail-head">
            <span className={`aw-tool-detail-state is-${run.status}`}>{statusLabel}</span>
            <span>tool output</span>
          </div>
          {run.output ? (
            <pre className="aw-tool-output">{run.output}</pre>
          ) : (
            <p className="aw-tool-pending">No output captured yet.</p>
          )}
        </div>
      ) : null}
    </div>
  );
};

/* ── Message bubbles ──────────────────────────────────────────────────────── */

const MessageBubble: React.FC<{
  message: ChatMessage;
  defaultAgentId: AgentId;
  agents: AgentConfig[];
  onCopy: (content: string) => void;
}> = ({ message, defaultAgentId, agents, onCopy }) => {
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
        </div>
      </article>
    );
  }

  const agent = agentById(agents, message.agentId ?? defaultAgentId);
  const hasContent = Boolean(message.content);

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
              Working…
            </span>
          ) : null}
        </div>

        {message.toolRuns && message.toolRuns.length > 0 ? (
          <div className="aw-tool-stack" aria-label="Tool executions">
            {message.toolRuns.map((run) => (
              <ToolRunRow key={run.id} run={run} />
            ))}
          </div>
        ) : null}

        {hasContent ? (
          <div className="aw-bubble aw-bubble-assistant">
            <MarkdownBody content={message.content} />
          </div>
        ) : message.streaming ? (
          <div className="aw-typing" aria-label="Assistant is typing">
            <span />
            <span />
            <span />
          </div>
        ) : null}

        {hasContent && !message.streaming ? (
          <div className="aw-msg-actions">
            <button
              type="button"
              className="aw-msg-action"
              onClick={() => onCopy(message.content)}
              aria-label="Copy message"
            >
              <Copy size={12} aria-hidden="true" />
              <span>Copy</span>
            </button>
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

export const ConversationWorkspace: React.FC = () => {
  const toast = useToast();
  const [agents] = useStoredState<AgentConfig[]>(STORAGE_KEYS.agents, SEED_AGENTS);
  const [conversations, setConversations] = useStoredState<Conversation[]>(
    STORAGE_KEYS.conversations,
    () => SEED_CONVERSATIONS,
  );
  const [selectedId, setSelectedId] = useState<string>(() => {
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

  useEffect(() => {
    try {
      window.localStorage.setItem(SELECTED_KEY, JSON.stringify(selectedId));
    } catch {
      /* storage unavailable */
    }
  }, [selectedId]);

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
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);
  const messagesRef = useRef<HTMLDivElement | null>(null);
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
  const selectedModel = modelById(modelId);
  const [modelOpen, setModelOpen] = useState(false);
  const modelRef = useDismissable<HTMLDivElement>(modelOpen, () => setModelOpen(false));

  const [streamState, setStreamState] = useState<{
    convId: string;
    msgId: string;
    phase: 'thinking' | 'tools' | 'writing';
  } | null>(null);
  const streamRef = useRef<{ convId: string; msgId: string } | null>(null);
  const timersRef = useRef<number[]>([]);

  const clearTimers = useCallback(() => {
    timersRef.current.forEach((id) => window.clearTimeout(id));
    timersRef.current = [];
  }, []);

  const schedule = useCallback((fn: () => void, ms: number) => {
    const id = window.setTimeout(() => {
      timersRef.current = timersRef.current.filter((timer) => timer !== id);
      fn();
    }, ms);
    timersRef.current.push(id);
  }, []);

  const finalizeStream = useCallback(
    (convId: string, msgId: string, toolStatus: 'success' | 'stopped') => {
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

  const abortActiveStream = useCallback(
    (notify: boolean) => {
      clearTimers();
      const active = streamRef.current;
      streamRef.current = null;
      setStreamState(null);
      if (active) {
        finalizeStream(active.convId, active.msgId, 'stopped');
        if (notify) toast('Generation stopped', 'info');
      }
    },
    [clearTimers, finalizeStream, toast],
  );

  /* Cleanup on unmount. */
  useEffect(
    () => () => {
      timersRef.current.forEach((id) => window.clearTimeout(id));
      timersRef.current = [];
      if (sideTimerRef.current) window.clearTimeout(sideTimerRef.current);
      streamRef.current = null;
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

  const isStreamingHere = Boolean(
    streamState && activeConversationId && streamState.convId === activeConversationId,
  );
  const phase = isStreamingHere && streamState ? streamState.phase : null;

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
    ? lastMessage.content.length + (lastMessage.toolRuns?.length ?? 0) * 7
    : 0;

  useEffect(() => {
    const el = messagesRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [
    activeConversationId,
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
    if (prevActiveRef.current === activeConversationId) return;
    prevActiveRef.current = activeConversationId;
    setInput('');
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
    setConversations((prev) => [conversation, ...prev]);
    setSelectedId(conversation.id);
    setAgentFilter('all');
    setSelectMode(false);
    setBulkSelected([]);
    setRenamingId(null);
    setMobileListOpen(false);
    pendingFocusRef.current = true;
    toast('New conversation started', 'info');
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
    const current = conversations.find((conv) => conv.id === renamingId);
    const nextTitle = renameDraft.trim();
    if (current && nextTitle && nextTitle !== current.title) {
      setConversations((prev) =>
        prev.map((conv) => (conv.id === renamingId ? { ...conv, title: nextTitle } : conv)),
      );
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
      messages: conv.messages.map((msg) => ({
        ...msg,
        id: uid('msg'),
        streaming: false,
        toolRuns: msg.toolRuns?.map((run) => ({
          ...run,
          id: uid('run'),
          status: run.status === 'running' ? ('stopped' as const) : run.status,
        })),
      })),
    };
    setConversations((prev) => [copy, ...prev]);
    setSelectedId(copy.id);
    toast('Conversation duplicated', 'success');
  };

  const requestDelete = (ids: string[]) => {
    if (ids.length === 0) return;
    setDeleteRequest({ ids });
  };

  const confirmDelete = () => {
    if (!deleteRequest) return;
    const ids = deleteRequest.ids;
    const activeStream = streamRef.current;
    if (activeStream && ids.includes(activeStream.convId)) {
      clearTimers();
      streamRef.current = null;
      setStreamState(null);
    }
    const remaining = conversations.filter((conv) => !ids.includes(conv.id));
    setConversations(remaining);
    if (selectedId && ids.includes(selectedId)) {
      setSelectedId(remaining[0]?.id ?? '');
    }
    setBulkSelected((prev) => prev.filter((id) => !ids.includes(id)));
    if (renamingId && ids.includes(renamingId)) setRenamingId(null);
    if (remaining.length === 0) setSelectMode(false);
    setDeleteRequest(null);
    toast(
      ids.length === 1 ? 'Conversation deleted' : `${ids.length} conversations deleted`,
      'success',
    );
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

  const submitMessage = (textOverride?: string) => {
    if (!activeConversation) return;
    const usingOverride = typeof textOverride === 'string';
    const text = (usingOverride ? textOverride : input).trim();
    const files = usingOverride ? [] : attachments;
    if (!text && files.length === 0) return;

    if (streamRef.current) abortActiveStream(false);

    const convId = activeConversation.id;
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
    const simulated = buildSimulatedTools(activeConversation.agentId, userContent);
    const toolRuns: ToolRun[] = simulated.map((tool) => ({
      id: uid('run'),
      tool: tool.tool,
      summary: tool.summary,
      status: 'running',
      output: tool.output,
    }));
    const msgId = uid('msg');
    const assistantMsg: ChatMessage = {
      id: msgId,
      role: 'assistant',
      agentId: activeConversation.agentId,
      content: '',
      createdAt: now,
      streaming: true,
      toolRuns,
    };

    setConversations((prev) =>
      prev.map((conv) => {
        if (conv.id !== convId) return conv;
        const shouldAutoTitle = conv.title === 'New conversation' || !conv.title.trim();
        return {
          ...conv,
          title: shouldAutoTitle ? deriveConversationTitle(userContent) : conv.title,
          updatedAt: now,
          messages: [...conv.messages, userMsg, assistantMsg],
        };
      }),
    );
    setInput('');
    setAttachments([]);
    setModelOpen(false);
    streamRef.current = { convId, msgId };
    setStreamState({ convId, msgId, phase: 'thinking' });

    const completeTool = (index: number) => {
      if (!streamRef.current || streamRef.current.msgId !== msgId) return;
      const tool = simulated[index];
      if (!tool) return;
      setConversations((prev) =>
        prev.map((conv) => {
          if (conv.id !== convId) return conv;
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

    schedule(() => {
      completeTool(0);
      setStreamState((prev) =>
        prev && prev.msgId === msgId ? { ...prev, phase: 'tools' } : prev,
      );
    }, 620);

    schedule(() => {
      completeTool(1);
    }, 1220);

    const answer = buildSimulatedAnswer(agentById(agents, activeConversation.agentId).name, userContent);
    const parts = answer.match(/\S+\s*/g) ?? [answer];
    let cursor = 0;

    const chunkStep = () => {
      if (!streamRef.current || streamRef.current.msgId !== msgId) return;
      if (cursor >= parts.length) {
        finalizeStream(convId, msgId, 'success');
        streamRef.current = null;
        setStreamState(null);
        return;
      }
      const chunk = parts.slice(cursor, cursor + 2).join('');
      cursor += 2;
      setConversations((prev) =>
        prev.map((conv) =>
          conv.id === convId
            ? {
                ...conv,
                messages: conv.messages.map((msg) =>
                  msg.id === msgId ? { ...msg, content: msg.content + chunk } : msg,
                ),
              }
            : conv,
        ),
      );
      schedule(chunkStep, 34);
    };

    schedule(() => {
      if (!streamRef.current || streamRef.current.msgId !== msgId) return;
      setStreamState((prev) =>
        prev && prev.msgId === msgId ? { ...prev, phase: 'writing' } : prev,
      );
      chunkStep();
    }, 1460);
  };

  const handleStop = () => {
    abortActiveStream(true);
  };

  const handleCopy = async (content: string) => {
    const ok = await copyText(content);
    toast(ok ? 'Copied to clipboard' : 'Could not access the clipboard', ok ? 'success' : 'error');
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
    if (sideTimerRef.current) window.clearTimeout(sideTimerRef.current);
    sideTimerRef.current = window.setTimeout(() => {
      setSideMessages((prev) => [
        ...prev,
        { id: uid('side'), role: 'assistant', content: buildSideAnswer(question) },
      ]);
      setSideBusy(false);
      sideTimerRef.current = null;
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
            <div
              className="aw-messages"
              ref={messagesRef}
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
                  messages.map((msg, index) => {
                    const prev = messages[index - 1];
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
                        />
                      </React.Fragment>
                    );
                  })
                )}
              </div>
            </div>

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

                  <textarea
                    ref={composerRef}
                    className="aw-composer-input"
                    value={input}
                    rows={1}
                    placeholder={`Ask ${activeAgent.name} anything… use @ to reference context, / for commands`}
                    aria-label={`Message ${activeAgent.name}`}
                    onChange={(event) => setInput(event.target.value)}
                    onKeyDown={(event) => {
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
                      <div className="aw-model-wrap" ref={modelRef}>
                        <button
                          type="button"
                          className="aw-model-btn"
                          aria-haspopup="listbox"
                          aria-expanded={modelOpen}
                          aria-label={`Model: ${selectedModel.name}`}
                          onClick={() => setModelOpen((prev) => !prev)}
                        >
                          <Cpu size={14} aria-hidden="true" />
                          <span>{selectedModel.name}</span>
                          <ChevronDown size={13} aria-hidden="true" />
                        </button>
                        {modelOpen ? (
                          <div className="aw-menu aw-model-menu" role="listbox" aria-label="Select model">
                            <p className="aw-menu-label">Model</p>
                            {MODEL_OPTIONS.map((option) => (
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
                                  <strong>{option.name}</strong>
                                  <span>
                                    {option.provider} · {option.context}
                                  </span>
                                </span>
                                {option.id === selectedModel.id ? (
                                  <Check size={14} aria-hidden="true" />
                                ) : null}
                              </button>
                            ))}
                          </div>
                        ) : null}
                      </div>
                    </div>

                    <div className="aw-composer-right">
                      <span className="aw-composer-hint">Enter to send · Shift+Enter new line</span>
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
          deleteCount === 1
            ? 'This removes the conversation and its messages from this browser. This can’t be undone.'
            : 'This removes the selected conversations and their messages from this browser. This can’t be undone.'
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
