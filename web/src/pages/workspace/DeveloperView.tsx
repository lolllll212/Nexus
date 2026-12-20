/**
 * Developer workbench view.
 *
 * A workspace IDE surface: confined file explorer with directory navigation,
 * multi-tab line-numbered editor with custom undo/redo history, find and
 * replace, new/rename/delete operations, workspace search, Python and
 * approval-gated shell runners, tool-approval grants, and live fast-execution
 * engine status.
 *
 * Every feature is feature-detected against the API client so an older client
 * or a partial test mock still renders the guidance state instead of throwing.
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Braces,
  CircleAlert,
  Code2,
  Copy,
  FileCode2,
  FilePlus,
  FileText,
  Folder,
  FolderOpen,
  FolderPlus,
  FolderUp,
  Keyboard,
  Loader2,
  Pencil,
  Play,
  RefreshCw,
  Replace,
  RotateCcw,
  Save,
  Search,
  ShieldCheck,
  SquareTerminal,
  Trash2,
  Undo2,
  Redo2,
  X,
} from 'lucide-react';
import {
  api,
  type DeveloperDirectoryListing,
  type DeveloperEntry,
  type DeveloperFileContent,
  type DeveloperMutationResult,
  type DeveloperRunResult,
  type DeveloperSearchResult,
  type DeveloperStatus,
  type ToolApprovalInfo,
} from '../../services/api';
import { formatBytes, formatDuration, formatNumber } from './workspaceData';
import {
  Badge,
  Button,
  EmptyBlock,
  FilterChips,
  FormField,
  IconButton,
  Modal,
  SearchField,
  StatCard,
  ViewHeader,
  useToast,
} from './ViewPrimitives';

/* ── Optional API surface (feature-detected) ─────────────────────────────── */

interface DeveloperApi {
  getDeveloperStatus?: () => Promise<DeveloperStatus>;
  listDeveloperFiles?: (
    path?: string,
    includeHidden?: boolean,
    maxEntries?: number,
  ) => Promise<DeveloperDirectoryListing>;
  readDeveloperFile?: (path: string, maxChars?: number) => Promise<DeveloperFileContent>;
  searchDeveloperFiles?: (
    pattern: string,
    path?: string,
    include?: string,
    maxResults?: number,
  ) => Promise<DeveloperSearchResult>;
  saveDeveloperFile?: (payload: {
    path: string;
    content: string;
    validate?: boolean;
    dry_run?: boolean;
  }) => Promise<DeveloperMutationResult>;
  deleteDeveloperFile?: (path: string, confirm?: boolean) => Promise<DeveloperMutationResult>;
  createDeveloperDirectory?: (path: string, parents?: boolean) => Promise<DeveloperMutationResult>;
  moveDeveloperPath?: (
    source: string,
    destination: string,
    overwrite?: boolean,
  ) => Promise<DeveloperMutationResult>;
  runDeveloperPython?: (code: string, timeout?: number) => Promise<DeveloperRunResult>;
  runDeveloperShell?: (command: string, timeout?: number) => Promise<DeveloperRunResult>;
  getToolApprovals?: () => Promise<ToolApprovalInfo[]>;
  grantToolApprovals?: (toolIds: string[]) => Promise<ToolApprovalInfo[]>;
}

const devApi = api as unknown as DeveloperApi;

/* ── Local types ─────────────────────────────────────────────────────────── */

interface EditorTab {
  path: string;
  name: string;
  content: string;
  savedContent: string;
  past: string[];
  future: string[];
}

type FileDialogMode = 'new-file' | 'new-folder' | 'rename' | 'delete';

interface FileDialogState {
  mode: FileDialogMode;
  value: string;
  target?: string;
}

interface ApprovalInfo {
  error?: string;
  action?: string;
}

interface RunSummary {
  kind: 'python' | 'shell';
  label: string;
  stdout: string;
  stderr: string;
  returncode: number;
  durationMs: number | null;
  timedOut: boolean;
  truncated: boolean;
}

interface NormalizedRun {
  stdout: string;
  stderr: string;
  returncode: number;
  durationMs: number | null;
  timedOut: boolean;
  truncated: boolean;
}

/* ── Pure helpers ────────────────────────────────────────────────────────── */

function normalizePath(value: string): string {
  const cleaned = value.replace(/\\/g, '/').replace(/^\.\/+/, '').replace(/\/+$/, '');
  return cleaned || '.';
}

function basenameOf(path: string): string {
  const parts = normalizePath(path).split('/');
  return parts[parts.length - 1] || path;
}

function dirnameOf(path: string): string {
  const normalized = normalizePath(path);
  if (normalized === '.' || !normalized.includes('/')) return '.';
  return normalized.slice(0, normalized.lastIndexOf('/')) || '.';
}

function truncateMiddle(value: string, max: number): string {
  if (!value || value.length <= max) return value;
  const head = Math.ceil((max - 1) / 2);
  const tail = Math.floor((max - 1) / 2);
  return `${value.slice(0, head)}…${value.slice(value.length - tail)}`;
}

function errorDetailValue(err: unknown): unknown {
  if (err && typeof err === 'object') {
    if ('detail' in err) return (err as { detail?: unknown }).detail;
    if ('response' in err) {
      const response = (err as { response?: { data?: { detail?: unknown } } }).response;
      if (response?.data && typeof response.data === 'object' && 'detail' in response.data) {
        return response.data.detail;
      }
    }
  }
  return undefined;
}

function parseApprovalError(err: unknown): ApprovalInfo | null {
  const detail = errorDetailValue(err);
  if (!detail) return null;
  let candidate: unknown = detail;
  if (typeof detail === 'string') {
    const trimmed = detail.trim();
    if (!trimmed.startsWith('{')) return null;
    try {
      candidate = JSON.parse(trimmed);
    } catch {
      return null;
    }
  }
  if (
    candidate &&
    typeof candidate === 'object' &&
    (candidate as { approval_required?: unknown }).approval_required
  ) {
    const obj = candidate as { error?: unknown; action?: unknown };
    return {
      error: typeof obj.error === 'string' ? obj.error : undefined,
      action: typeof obj.action === 'string' ? obj.action : undefined,
    };
  }
  return null;
}

function describeError(err: unknown): string {
  const detail = errorDetailValue(err);
  if (typeof detail === 'string' && detail.trim()) {
    const parsed = parseApprovalError({ detail });
    if (parsed) return parsed.error || detail;
    return detail;
  }
  if (detail && typeof detail === 'object') {
    const message = (detail as { error?: unknown }).error;
    if (typeof message === 'string' && message.trim()) return message;
    try {
      return JSON.stringify(detail);
    } catch {
      return 'Request failed';
    }
  }
  if (err instanceof Error && err.message) return err.message;
  return typeof err === 'string' && err ? err : 'Request failed';
}

function approvalToolId(action: string | undefined, fallback: string): string {
  if (!action) return fallback;
  const parts = action.split(':');
  return parts[1] || fallback;
}

function normalizeRunResult(result: DeveloperRunResult | undefined): NormalizedRun {
  const raw = (result ?? {}) as Record<string, unknown>;
  const stdout =
    typeof raw.output === 'string'
      ? raw.output
      : typeof raw.stdout === 'string'
        ? raw.stdout
        : '';
  let stderr =
    typeof raw.stderr === 'string'
      ? raw.stderr
      : typeof raw.error === 'string'
        ? raw.error
        : '';
  let out = stdout;
  if (!out && !stderr) {
    const ignored = new Set([
      'output',
      'stdout',
      'stderr',
      'error',
      'returncode',
      'duration_ms',
      'timed_out',
      'truncated',
      'approval_required',
      'security',
    ]);
    const extras: Record<string, unknown> = {};
    for (const [key, value] of Object.entries(raw)) {
      if (!ignored.has(key)) extras[key] = value;
    }
    if (Object.keys(extras).length > 0) {
      try {
        out = JSON.stringify(extras, null, 2);
      } catch {
        out = '';
      }
    }
  }
  if (!stderr && typeof raw.error === 'string' && raw.error) stderr = raw.error;
  const errorFlag = typeof raw.error === 'string' && raw.error.length > 0;
  const returncode =
    typeof raw.returncode === 'number' ? raw.returncode : errorFlag ? 1 : 0;
  const durationMs = typeof raw.duration_ms === 'number' ? raw.duration_ms : null;
  return {
    stdout: out,
    stderr,
    returncode,
    durationMs,
    timedOut: Boolean(raw.timed_out),
    truncated: Boolean(raw.truncated),
  };
}

function durationText(ms: number | null): string {
  if (ms === null) return '';
  return formatDuration(ms);
}

function fileDialogTitle(dialog: FileDialogState | null): string {
  if (!dialog) return '';
  if (dialog.mode === 'new-file') return 'New file';
  if (dialog.mode === 'new-folder') return 'New folder';
  if (dialog.mode === 'rename') return 'Rename or move file';
  return 'Delete file';
}

function fileDialogConfirmLabel(mode: FileDialogMode | undefined): string {
  if (mode === 'new-file') return 'Create file';
  if (mode === 'new-folder') return 'Create folder';
  if (mode === 'rename') return 'Move file';
  return 'Delete file';
}

function fileDialogFieldLabel(mode: FileDialogMode | undefined): string {
  if (mode === 'new-folder') return 'Folder path';
  if (mode === 'rename') return 'New path';
  return 'File path';
}

/* ── Component ───────────────────────────────────────────────────────────── */

export const DeveloperView: React.FC = () => {
  const toast = useToast();
  const aliveRef = useRef(true);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const gutterRef = useRef<HTMLDivElement | null>(null);

  // Engine status
  const [status, setStatus] = useState<DeveloperStatus | null>(null);
  const [statusLoading, setStatusLoading] = useState(true);
  const [statusError, setStatusError] = useState<string | null>(null);

  // Explorer
  const [explorerPath, setExplorerPath] = useState('.');
  const explorerPathRef = useRef('.');
  explorerPathRef.current = explorerPath;
  const [entries, setEntries] = useState<DeveloperEntry[]>([]);
  const [listingLoading, setListingLoading] = useState(true);
  const [listingError, setListingError] = useState<string | null>(null);
  const [explorerFilter, setExplorerFilter] = useState('');

  // Editor tabs / history
  const [tabs, setTabs] = useState<EditorTab[]>([]);
  const tabsRef = useRef<EditorTab[]>(tabs);
  tabsRef.current = tabs;
  const [activePath, setActivePath] = useState<string | null>(null);
  const activePathRef = useRef<string | null>(activePath);
  activePathRef.current = activePath;
  const [openingPath, setOpeningPath] = useState<string | null>(null);
  const [editorNotice, setEditorNotice] = useState<string | null>(null);
  const [cursor, setCursor] = useState({ line: 1, col: 1 });
  const [saving, setSaving] = useState(false);

  // Find & replace
  const [findOpen, setFindOpen] = useState(false);
  const [findText, setFindText] = useState('');
  const [replaceText, setReplaceText] = useState('');

  // Dialogs / help
  const [fileDialog, setFileDialog] = useState<FileDialogState | null>(null);
  const [dialogBusy, setDialogBusy] = useState(false);
  const [dialogError, setDialogError] = useState<string | null>(null);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const [pendingApproval, setPendingApproval] = useState<ApprovalInfo | null>(null);

  // Runner
  const [runnerMode, setRunnerMode] = useState<'python' | 'shell'>('python');
  const [pythonCode, setPythonCode] = useState("print('Hello from NEXUS')\n");
  const [shellCommand, setShellCommand] = useState('echo hello');
  const [runBusy, setRunBusy] = useState<'python' | 'shell' | null>(null);
  const [runSummary, setRunSummary] = useState<RunSummary | null>(null);
  const [runError, setRunError] = useState<string | null>(null);
  const [runnerApproval, setRunnerApproval] = useState<ApprovalInfo | null>(null);

  // Workspace search
  const [searchQuery, setSearchQuery] = useState('');
  const [searchResult, setSearchResult] = useState<DeveloperSearchResult | null>(null);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);

  // Approvals
  const [approvals, setApprovals] = useState<ToolApprovalInfo[]>([]);
  const [approvalsError, setApprovalsError] = useState<string | null>(null);
  const [approvalsUnavailable, setApprovalsUnavailable] = useState(false);
  const [grantingIds, setGrantingIds] = useState<string[]>([]);

  const [refreshing, setRefreshing] = useState(false);

  const activeTab = useMemo(
    () => (activePath ? tabs.find((tab) => tab.path === activePath) ?? null : null),
    [tabs, activePath],
  );
  const dirty = Boolean(activeTab && activeTab.content !== activeTab.savedContent);
  const canUndo = Boolean(activeTab && activeTab.past.length > 0);
  const canRedo = Boolean(activeTab && activeTab.future.length > 0);
  const totalLines = activeTab ? Math.max(1, activeTab.content.split('\n').length) : 0;
  const lineNumbers = useMemo(() => {
    const count = Math.min(Math.max(1, totalLines), 4000);
    return Array.from({ length: count }, (_, index) => index + 1);
  }, [totalLines]);
  const visibleEntries = entries.filter((entry) => {
    const query = explorerFilter.trim().toLowerCase();
    if (!query) return true;
    return entry.name.toLowerCase().includes(query);
  });
  const matchCount = useMemo(() => {
    if (!activeTab || !findText) return 0;
    return activeTab.content.split(findText).length - 1;
  }, [activeTab, findText]);

  /* ── Fetchers ─────────────────────────────────────────────────────────── */

  const refreshStatus = useCallback(async () => {
    if (typeof devApi.getDeveloperStatus !== 'function') {
      setStatus(null);
      setStatusError('Engine status is unavailable in this client build.');
      setStatusLoading(false);
      return;
    }
    setStatusLoading(true);
    try {
      const result = await devApi.getDeveloperStatus();
      if (!aliveRef.current) return;
      setStatus(result ?? null);
      setStatusError(null);
    } catch (err) {
      if (!aliveRef.current) return;
      setStatusError(describeError(err));
    } finally {
      if (aliveRef.current) setStatusLoading(false);
    }
  }, []);

  const refreshFiles = useCallback(async (targetPath?: string) => {
    const path = targetPath ?? explorerPathRef.current ?? '.';
    if (typeof devApi.listDeveloperFiles !== 'function') {
      setListingError('Workspace file listing is unavailable in this client build.');
      setListingLoading(false);
      return;
    }
    setListingLoading(true);
    try {
      const result = await devApi.listDeveloperFiles(path);
      if (!aliveRef.current) return;
      const listing = result ?? ({ entries: [], path } as DeveloperDirectoryListing);
      setExplorerPath(listing.path ? normalizePath(String(listing.path)) : normalizePath(path));
      setEntries(Array.isArray(listing.entries) ? listing.entries : []);
      setListingError(null);
    } catch (err) {
      if (!aliveRef.current) return;
      setListingError(describeError(err));
      setEntries([]);
    } finally {
      if (aliveRef.current) setListingLoading(false);
    }
  }, []);

  const refreshApprovals = useCallback(async () => {
    if (typeof devApi.getToolApprovals !== 'function') {
      setApprovalsUnavailable(true);
      return;
    }
    setApprovalsUnavailable(false);
    try {
      const list = await devApi.getToolApprovals();
      if (!aliveRef.current) return;
      setApprovals(Array.isArray(list) ? list : []);
      setApprovalsError(null);
    } catch (err) {
      if (!aliveRef.current) return;
      setApprovalsError(describeError(err));
    }
  }, []);

  const refreshAll = useCallback(async () => {
    setRefreshing(true);
    try {
      await Promise.all([refreshStatus(), refreshFiles(), refreshApprovals()]);
    } finally {
      if (aliveRef.current) setRefreshing(false);
    }
  }, [refreshStatus, refreshFiles, refreshApprovals]);

  /* ── File open / edit / history ──────────────────────────────────────── */

  const openFile = useCallback(
    async (rawPath: string) => {
      const path = normalizePath(rawPath);
      if (!path || path === '.') return;
      if (tabsRef.current.some((tab) => tab.path === path)) {
        setActivePath(path);
        return;
      }
      if (typeof devApi.readDeveloperFile !== 'function') {
        toast('File loading is unavailable in this client build.', 'error');
        return;
      }
      setOpeningPath(path);
      try {
        const result = await devApi.readDeveloperFile(path);
        if (!aliveRef.current) return;
        const content = typeof result?.content === 'string' ? result.content : '';
        const resolvedPath = result?.path ? normalizePath(String(result.path)) : path;
        setTabs((prev) => {
          if (prev.some((tab) => tab.path === resolvedPath)) return prev;
          return [
            ...prev,
            {
              path: resolvedPath,
              name: basenameOf(resolvedPath),
              content,
              savedContent: content,
              past: [],
              future: [],
            },
          ];
        });
        setActivePath(resolvedPath);
        setEditorNotice(
          result?.truncated
            ? `Preview truncated at ${content.length.toLocaleString()} characters; saving may write only the preview.`
            : null,
        );
        setCursor({ line: 1, col: 1 });
        if (result?.error) toast(String(result.error), 'error');
      } catch (err) {
        if (!aliveRef.current) return;
        toast(describeError(err), 'error');
      } finally {
        if (aliveRef.current) setOpeningPath(null);
      }
    },
    [toast],
  );

  const updateActiveContent = useCallback((nextContent: string) => {
    const path = activePathRef.current;
    if (!path) return;
    setTabs((prev) =>
      prev.map((tab) => {
        if (tab.path !== path || tab.content === nextContent) return tab;
        return {
          ...tab,
          content: nextContent,
          past: [...tab.past.slice(-99), tab.content],
          future: [],
        };
      }),
    );
  }, []);

  const undoActive = useCallback(() => {
    const path = activePathRef.current;
    if (!path) return;
    setTabs((prev) =>
      prev.map((tab) => {
        if (tab.path !== path || tab.past.length === 0) return tab;
        const previous = tab.past[tab.past.length - 1];
        return {
          ...tab,
          content: previous,
          past: tab.past.slice(0, -1),
          future: [tab.content, ...tab.future].slice(0, 100),
        };
      }),
    );
  }, []);

  const redoActive = useCallback(() => {
    const path = activePathRef.current;
    if (!path) return;
    setTabs((prev) =>
      prev.map((tab) => {
        if (tab.path !== path || tab.future.length === 0) return tab;
        const next = tab.future[0];
        return {
          ...tab,
          content: next,
          past: [...tab.past, tab.content].slice(-100),
          future: tab.future.slice(1),
        };
      }),
    );
  }, []);

  const closeTab = useCallback(
    (path: string) => {
      const currentTabs = tabsRef.current;
      const index = currentTabs.findIndex((tab) => tab.path === path);
      const closing = index >= 0 ? currentTabs[index] : null;
      const next = currentTabs.filter((tab) => tab.path !== path);
      setTabs(next);
      if (activePathRef.current === path) {
        const fallback = next[Math.min(index, next.length - 1)] ?? null;
        setActivePath(fallback ? fallback.path : null);
        setEditorNotice(null);
      }
      if (closing && closing.content !== closing.savedContent) {
        toast(`Closed ${closing.name}; unsaved changes were discarded.`, 'info');
      }
    },
    [toast],
  );

  const saveActiveFile = useCallback(async () => {
    const path = activePathRef.current;
    const tab = path ? tabsRef.current.find((item) => item.path === path) : null;
    if (!tab) {
      toast('No file is open to save.', 'info');
      return;
    }
    if (tab.content === tab.savedContent) {
      toast(`${tab.name} is already saved.`, 'info');
      return;
    }
    if (typeof devApi.saveDeveloperFile !== 'function') {
      toast('Saving files is unavailable in this client build.', 'error');
      return;
    }
    setSaving(true);
    try {
      const result = await devApi.saveDeveloperFile({
        path: tab.path,
        content: tab.content,
        validate: true,
      });
      if (!aliveRef.current) return;
      if (result?.error) {
        toast(String(result.error), 'error');
        return;
      }
      const savedContent = tab.content;
      setTabs((prev) =>
        prev.map((item) =>
          item.path === tab.path && item.content === savedContent
            ? { ...item, savedContent }
            : item,
        ),
      );
      setEditorNotice(null);
      setPendingApproval(null);
      const written =
        typeof result?.bytes_written === 'number' ? result.bytes_written : savedContent.length;
      toast(`Saved ${tab.name} (${formatBytes(written)}).`, 'success');
    } catch (err) {
      if (!aliveRef.current) return;
      const approval = parseApprovalError(err);
      if (approval) {
        setPendingApproval(approval);
        toast(
          `Approval required: ${approvalToolId(approval.action, 'write_file')}`,
          'error',
        );
      } else {
        toast(describeError(err), 'error');
      }
    } finally {
      if (aliveRef.current) setSaving(false);
    }
  }, [toast]);

  const copyActiveContent = useCallback(async () => {
    const path = activePathRef.current;
    const tab = path ? tabsRef.current.find((item) => item.path === path) : null;
    if (!tab) return;
    try {
      if (
        typeof navigator !== 'undefined' &&
        navigator.clipboard &&
        typeof navigator.clipboard.writeText === 'function'
      ) {
        await navigator.clipboard.writeText(tab.content);
        toast(`Copied ${tab.name} to the clipboard.`, 'success');
      } else {
        toast('Clipboard access is unavailable in this browser context.', 'error');
      }
    } catch (err) {
      toast(describeError(err), 'error');
    }
  }, [toast]);

  /* ── Find / replace / cursor ─────────────────────────────────────────── */

  const updateCursorFromTextarea = (el: HTMLTextAreaElement) => {
    const content = el.value;
    const pos = el.selectionStart ?? 0;
    const before = content.slice(0, Math.max(0, pos));
    const line = before.split('\n').length;
    const lastBreak = before.lastIndexOf('\n');
    const col = pos - lastBreak;
    setCursor({ line, col });
  };

  const handleEditorKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key !== 'Tab' || event.shiftKey) return;
    const active = activePathRef.current
      ? tabsRef.current.find((tab) => tab.path === activePathRef.current) ?? null
      : null;
    if (!active) return;
    event.preventDefault();
    const el = event.currentTarget;
    const start = el.selectionStart ?? 0;
    const end = el.selectionEnd ?? 0;
    const next = `${active.content.slice(0, start)}  ${active.content.slice(end)}`;
    updateActiveContent(next);
    if (typeof window !== 'undefined' && typeof window.requestAnimationFrame === 'function') {
      window.requestAnimationFrame(() => {
        try {
          el.setSelectionRange(start + 2, start + 2);
        } catch {
          /* ignore */
        }
      });
    }
  };

  const handleFindNext = () => {
    if (!activeTab || !findText) return;
    const content = activeTab.content;
    const el = textareaRef.current;
    const start = el ? el.selectionEnd ?? 0 : 0;
    let index = content.indexOf(findText, start);
    if (index === -1) index = content.indexOf(findText);
    if (index === -1) {
      toast(`No matches for "${findText}".`, 'info');
      return;
    }
    if (el) {
      el.focus();
      el.setSelectionRange(index, index + findText.length);
      updateCursorFromTextarea(el);
    }
  };

  const replaceOne = () => {
    if (!activeTab || !findText) return;
    const content = activeTab.content;
    const el = textareaRef.current;
    const from = el ? el.selectionStart ?? 0 : 0;
    let index = content.indexOf(findText, from);
    if (index === -1) index = content.indexOf(findText);
    if (index === -1) {
      toast(`No matches for "${findText}".`, 'info');
      return;
    }
    updateActiveContent(
      content.slice(0, index) + replaceText + content.slice(index + findText.length),
    );
  };

  const replaceAll = () => {
    if (!activeTab || !findText) return;
    const content = activeTab.content;
    const count = content.split(findText).length - 1;
    if (count === 0) {
      toast(`No matches for "${findText}".`, 'info');
      return;
    }
    updateActiveContent(content.split(findText).join(replaceText));
    toast(`Replaced ${count} occurrence${count === 1 ? '' : 's'}.`, 'success');
  };

  /* ── Approvals ───────────────────────────────────────────────────────── */

  const grantApproval = useCallback(
    async (toolId: string) => {
      if (typeof devApi.grantToolApprovals !== 'function') {
        toast('Approval grants are unavailable in this client build.', 'error');
        return;
      }
      setGrantingIds((prev) => (prev.includes(toolId) ? prev : [...prev, toolId]));
      try {
        const granted = await devApi.grantToolApprovals([toolId]);
        if (!aliveRef.current) return;
        if (Array.isArray(granted) && granted.length > 0) {
          setApprovals((prev) => {
            const map = new Map(prev.map((item) => [item.tool_id, item]));
            for (const item of granted) {
              if (item && typeof item.tool_id === 'string') map.set(item.tool_id, item);
            }
            if (!map.has(toolId)) {
              map.set(toolId, { tool_id: toolId, action: `tool:${toolId}`, approved: true });
            }
            return Array.from(map.values());
          });
        } else {
          setApprovals((prev) =>
            prev.map((item) => (item.tool_id === toolId ? { ...item, approved: true } : item)),
          );
        }
        setApprovalsError(null);
        const clearsRunnerApproval = Boolean(
          runnerApproval && approvalToolId(runnerApproval.action, 'run_shell') === toolId,
        );
        if (clearsRunnerApproval) {
          setRunnerApproval(null);
          setRunError(null);
        } else {
          setRunnerApproval((prev) => {
            if (!prev) return prev;
            return approvalToolId(prev.action, 'run_shell') === toolId ? null : prev;
          });
        }
        setPendingApproval((prev) => {
          if (!prev) return prev;
          return approvalToolId(prev.action, 'file') === toolId ? null : prev;
        });
        toast(`${toolId} approved.`, 'success');
      } catch (err) {
        if (!aliveRef.current) return;
        toast(describeError(err), 'error');
      } finally {
        if (aliveRef.current) {
          setGrantingIds((prev) => prev.filter((id) => id !== toolId));
        }
      }
    },
    [toast, runnerApproval],
  );

  /* ── Runner ──────────────────────────────────────────────────────────── */

  const runPython = useCallback(async () => {
    const code = pythonCode;
    if (!code.trim()) {
      toast('Write Python code before running.', 'info');
      return;
    }
    if (typeof devApi.runDeveloperPython !== 'function') {
      setRunError('Python execution is unavailable in this client build.');
      return;
    }
    setRunBusy('python');
    setRunError(null);
    setRunnerApproval(null);
    try {
      const raw = await devApi.runDeveloperPython(code, 30);
      if (!aliveRef.current) return;
      if (raw?.approval_required) {
        const message =
          typeof raw.error === 'string' ? raw.error : 'Approval required to run Python.';
        setRunnerApproval({ action: 'tool:run_python', error: message });
        setRunError(message);
        return;
      }
      const normalized = normalizeRunResult(raw);
      setRunSummary({ kind: 'python', label: 'python', ...normalized });
      const elapsed = durationText(normalized.durationMs);
      toast(
        normalized.returncode === 0
          ? `Python finished${elapsed ? ` in ${elapsed}` : ''}.`
          : `Python exited with code ${normalized.returncode}.`,
        normalized.returncode === 0 ? 'success' : 'error',
      );
    } catch (err) {
      if (!aliveRef.current) return;
      const approval = parseApprovalError(err);
      if (approval) {
        setRunnerApproval(approval);
        setRunError(approval.error || 'Approval required to run Python.');
        toast('Approval required to run Python.', 'error');
      } else {
        const message = describeError(err);
        setRunError(message);
        toast(message, 'error');
      }
    } finally {
      if (aliveRef.current) setRunBusy(null);
    }
  }, [pythonCode, toast]);

  const runShell = useCallback(async () => {
    const command = shellCommand.trim();
    if (!command) {
      toast('Enter a shell command before running.', 'info');
      return;
    }
    if (typeof devApi.runDeveloperShell !== 'function') {
      setRunError('Shell execution is unavailable in this client build.');
      return;
    }
    setRunBusy('shell');
    setRunError(null);
    setRunnerApproval(null);
    try {
      const raw = await devApi.runDeveloperShell(command, 30);
      if (!aliveRef.current) return;
      if (raw?.approval_required) {
        const message =
          typeof raw.error === 'string' ? raw.error : 'Approval required to run this command.';
        setRunnerApproval({ action: 'tool:run_shell', error: message });
        setRunError(message);
        return;
      }
      const normalized = normalizeRunResult(raw);
      setRunSummary({ kind: 'shell', label: command, ...normalized });
      const elapsed = durationText(normalized.durationMs);
      toast(
        normalized.returncode === 0
          ? `Shell command finished${elapsed ? ` in ${elapsed}` : ''}.`
          : `Shell command exited with code ${normalized.returncode}.`,
        normalized.returncode === 0 ? 'success' : 'error',
      );
    } catch (err) {
      if (!aliveRef.current) return;
      const approval = parseApprovalError(err);
      if (approval) {
        setRunnerApproval(approval);
        setRunError(approval.error || 'Approval required to run shell commands.');
        toast('Approval required to run shell commands.', 'error');
      } else {
        const message = describeError(err);
        setRunError(message);
        toast(message, 'error');
      }
    } finally {
      if (aliveRef.current) setRunBusy(null);
    }
  }, [shellCommand, toast]);

  /* ── Workspace search ────────────────────────────────────────────────── */

  const runWorkspaceSearch = useCallback(async () => {
    const pattern = searchQuery.trim();
    if (!pattern) {
      toast('Enter a search pattern first.', 'info');
      return;
    }
    if (typeof devApi.searchDeveloperFiles !== 'function') {
      setSearchError('Workspace search is unavailable in this client build.');
      return;
    }
    setSearching(true);
    setSearchError(null);
    try {
      const result = await devApi.searchDeveloperFiles(pattern, '.', '', 100);
      if (!aliveRef.current) return;
      setSearchResult({
        matches: Array.isArray(result?.matches) ? result.matches : [],
        files_scanned: result?.files_scanned,
        truncated: result?.truncated,
      });
    } catch (err) {
      if (!aliveRef.current) return;
      setSearchResult(null);
      setSearchError(describeError(err));
    } finally {
      if (aliveRef.current) setSearching(false);
    }
  }, [searchQuery, toast]);

  /* ── File dialogs ────────────────────────────────────────────────────── */

  const openFileDialog = (mode: FileDialogMode) => {
    const target = activePathRef.current ?? undefined;
    if ((mode === 'rename' || mode === 'delete') && !target) return;
    let value = '';
    if (mode === 'rename' && target) {
      value = target;
    } else if (mode === 'new-file' || mode === 'new-folder') {
      const current = explorerPathRef.current;
      value = current && current !== '.' ? `${current}/` : '';
    }
    setDialogError(null);
    setFileDialog({
      mode,
      value,
      target: mode === 'rename' || mode === 'delete' ? target : undefined,
    });
  };

  const submitFileDialog = async () => {
    if (!fileDialog || dialogBusy) return;
    const mode = fileDialog.mode;
    const target = fileDialog.target;
    const value = fileDialog.value.trim();
    if (mode !== 'delete' && !value) return;
    setDialogBusy(true);
    setDialogError(null);
    try {
      if (mode === 'new-file') {
        if (typeof devApi.saveDeveloperFile !== 'function') {
          throw new Error('Saving files is unavailable in this client build.');
        }
        const result = await devApi.saveDeveloperFile({ path: value, content: '' });
        if (result?.error) throw new Error(String(result.error));
        if (!aliveRef.current) return;
        setFileDialog(null);
        toast(`Created ${value}.`, 'success');
        await refreshFiles();
        await openFile(value);
      } else if (mode === 'new-folder') {
        if (typeof devApi.createDeveloperDirectory !== 'function') {
          throw new Error('Creating folders is unavailable in this client build.');
        }
        const result = await devApi.createDeveloperDirectory(value, true);
        if (result?.error) throw new Error(String(result.error));
        if (!aliveRef.current) return;
        setFileDialog(null);
        toast(`Created folder ${value}.`, 'success');
        await refreshFiles();
      } else if (mode === 'rename' && target) {
        if (typeof devApi.moveDeveloperPath !== 'function') {
          throw new Error('Moving files is unavailable in this client build.');
        }
        const result = await devApi.moveDeveloperPath(target, value, false);
        if (result?.error) throw new Error(String(result.error));
        if (!aliveRef.current) return;
        const nextPath = normalizePath(value);
        setTabs((prev) =>
          prev.map((tab) =>
            tab.path === target ? { ...tab, path: nextPath, name: basenameOf(nextPath) } : tab,
          ),
        );
        setActivePath((prev) => (prev === target ? nextPath : prev));
        setFileDialog(null);
        toast(`Moved ${target} to ${nextPath}.`, 'success');
        await refreshFiles();
      } else if (mode === 'delete' && target) {
        if (typeof devApi.deleteDeveloperFile !== 'function') {
          throw new Error('Deleting files is unavailable in this client build.');
        }
        const result = await devApi.deleteDeveloperFile(target, true);
        if (result?.error) throw new Error(String(result.error));
        if (!aliveRef.current) return;
        const remaining = tabsRef.current.filter((tab) => tab.path !== target);
        setTabs(remaining);
        if (activePathRef.current === target) {
          const fallback = remaining[remaining.length - 1] ?? null;
          setActivePath(fallback ? fallback.path : null);
        }
        setFileDialog(null);
        toast(`Deleted ${target}.`, 'success');
        await refreshFiles();
      }
    } catch (err) {
      if (!aliveRef.current) return;
      const approval = parseApprovalError(err);
      if (approval) {
        setPendingApproval(approval);
        setFileDialog(null);
        toast(
          `Approval required: ${approvalToolId(approval.action, 'write_file')}`,
          'error',
        );
      } else {
        const message = describeError(err);
        setDialogError(message);
        toast(message, 'error');
      }
    } finally {
      if (aliveRef.current) setDialogBusy(false);
    }
  };

  /* ── Global keyboard shortcuts ───────────────────────────────────────── */

  const shortcutHandlerRef = useRef<(event: KeyboardEvent) => void>(() => undefined);
  shortcutHandlerRef.current = (event: KeyboardEvent) => {
    const mod = event.ctrlKey || event.metaKey;
    if (!mod) return;
    const key = event.key.toLowerCase();
    const target = event.target as HTMLElement | null;
    const tag = (target?.tagName ?? '').toLowerCase();
    const inField =
      tag === 'input' || tag === 'textarea' || tag === 'select' || Boolean(target?.isContentEditable);
    const inEditor =
      typeof target?.getAttribute === 'function' &&
      target.getAttribute('data-dev-editor') === 'true';
    if (key === 's') {
      event.preventDefault();
      void saveActiveFile();
      return;
    }
    if (key === 'f' && (!inField || inEditor)) {
      event.preventDefault();
      if (activePathRef.current) setFindOpen(true);
      return;
    }
    if (key === 'z') {
      if (inField && !inEditor) return;
      event.preventDefault();
      if (event.shiftKey) redoActive();
      else undoActive();
      return;
    }
    if (key === 'y') {
      if (inField && !inEditor) return;
      event.preventDefault();
      redoActive();
    }
  };

  useEffect(() => {
    aliveRef.current = true;
    void refreshStatus();
    void refreshFiles();
    void refreshApprovals();
    const onKeyDown = (event: KeyboardEvent) => shortcutHandlerRef.current(event);
    window.addEventListener('keydown', onKeyDown);
    return () => {
      aliveRef.current = false;
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [refreshStatus, refreshFiles, refreshApprovals]);

  const bannerToolId = approvalToolId(
    pendingApproval?.action,
    'write_file',
  );
  const runnerApprovalTool = approvalToolId(
    runnerApproval?.action,
    runnerMode === 'shell' ? 'run_shell' : 'run_python',
  );

  return (
    <div className="aw-view aw-dev-view">
      <ViewHeader
        eyebrow="Workspace tooling"
        title="Developer"
        description="Browse and edit workspace files with undo and redo, find and replace, workspace search, Python and approval-gated shell runners, tool-approval grants, and live fast-execution engine status."
        actions={
          <>
            <Button
              variant="secondary"
              size="sm"
              icon={RefreshCw}
              onClick={() => void refreshAll()}
              disabled={refreshing}
            >
              {refreshing ? 'Refreshing…' : 'Refresh'}
            </Button>
            <Button
              variant="secondary"
              size="sm"
              icon={Keyboard}
              onClick={() => setShortcutsOpen(true)}
            >
              Shortcuts
            </Button>
          </>
        }
      />

      {statusError ? (
        <div className="aw-banner is-warning" role="status">
          <CircleAlert size={15} aria-hidden="true" />
          <div>
            <strong>Engine status unavailable</strong>
            <p>{statusError}</p>
          </div>
        </div>
      ) : null}

      {pendingApproval ? (
        <div className="aw-banner is-warning aw-dev-approval-banner" role="status">
          <ShieldCheck size={15} aria-hidden="true" />
          <div>
            <strong>{`Approval required for ${bannerToolId}`}</strong>
            <p>
              {pendingApproval.error ||
                `Grant ${bannerToolId} approval for this tenant, then retry the action.`}
            </p>
            {pendingApproval.action ? (
              <code className="aw-dev-action-code">{pendingApproval.action}</code>
            ) : null}
          </div>
          <div className="aw-banner-actions">
            <Button
              size="sm"
              variant="primary"
              icon={ShieldCheck}
              disabled={grantingIds.includes(bannerToolId)}
              onClick={() => void grantApproval(bannerToolId)}
            >
              {`Grant ${bannerToolId} approval`}
            </Button>
          </div>
        </div>
      ) : null}

      <section className="aw-card aw-dev-status-card" aria-label="Execution engine status">
        <div className="aw-dev-card-head">
          <div>
            <span className="aw-overline">Runtime</span>
            <h2>Fast execution engine</h2>
            <p className="aw-dev-card-sub">
              Live sandbox, worker pool, native C helper, and unlimited-mode configuration.
            </p>
          </div>
          <div className="aw-dev-status-badges">
            {statusLoading ? (
              <Loader2 size={16} className="aw-spin" aria-hidden="true" />
            ) : null}
            <Badge tone={status?.unlimited_enabled ? 'info' : 'neutral'} dot>
              {status?.unlimited_enabled ? 'Unlimited mode' : 'Bounded mode'}
            </Badge>
            <Badge
              tone={status?.sandbox?.fast_available ? 'success' : 'warning'}
              dot
            >
              {status?.sandbox?.fast_available
                ? 'Fast engine ready'
                : 'Fast engine unavailable'}
            </Badge>
          </div>
        </div>
        <div className="aw-dev-status-grid">
          <StatCard
            label="Active sandbox"
            value={status?.sandbox?.active_backend || '—'}
            hint={
              status
                ? `Configured: ${status.sandbox?.configured_backend || 'unknown'}`
                : 'Waiting for /v1/dev/status'
            }
            icon={SquareTerminal}
          />
          <StatCard
            label="Worker pool"
            value={status ? formatNumber(status.sandbox?.workers ?? 0) : '—'}
            hint={
              status?.sandbox?.binary_path
                ? truncateMiddle(status.sandbox.binary_path, 44)
                : 'Native binary path'
            }
            icon={Braces}
          />
          <StatCard
            label="Native helper"
            value={
              status
                ? status.native_helper?.available
                  ? `v${status.native_helper.version}`
                  : 'Unavailable'
                : '—'
            }
            hint={
              status
                ? `${formatNumber(status.native_helper?.parallelism ?? 0)} parallel slots`
                : 'C execution helper'
            }
            icon={Code2}
          />
          <StatCard
            label="Workspace root"
            value={
              <span className="aw-dev-path" title={status?.workspace_root}>
                {status?.workspace_root
                  ? truncateMiddle(status.workspace_root, 36)
                  : '—'}
              </span>
            }
            hint={
              status?.native_helper?.path
                ? truncateMiddle(status.native_helper.path, 44)
                : 'Confined working directory'
            }
            icon={FolderOpen}
          />
        </div>
        <div className="aw-dev-status-foot">
          <span>
            Configured backend{' '}
            <code>{status?.sandbox?.configured_backend || 'unknown'}</code>
          </span>
          <span>
            Fast engine{' '}
            <strong>{status?.sandbox?.fast_available ? 'available' : 'unavailable'}</strong>
          </span>
          <span>
            Native helper{' '}
            <strong>
              {status?.native_helper?.available
                ? `${status.native_helper.version} (${status.native_helper.parallelism} slots)`
                : 'offline'}
            </strong>
          </span>
          <span>
            Unlimited execution{' '}
            <strong>{status?.unlimited_enabled ? 'enabled' : 'disabled'}</strong>
          </span>
        </div>
      </section>

      <div className="aw-dev-workbench">
        <section className="aw-card aw-dev-explorer" aria-label="File explorer">
          <div className="aw-dev-card-head">
            <div>
              <span className="aw-overline">Workspace</span>
              <h2>File explorer</h2>
            </div>
            <div className="aw-dev-head-actions">
              <Button
                size="sm"
                variant="secondary"
                icon={FilePlus}
                onClick={() => openFileDialog('new-file')}
              >
                New file
              </Button>
              <Button
                size="sm"
                variant="secondary"
                icon={FolderPlus}
                onClick={() => openFileDialog('new-folder')}
              >
                New folder
              </Button>
              <IconButton
                label="Refresh files"
                icon={RefreshCw}
                onClick={() => void refreshFiles()}
                disabled={listingLoading}
              />
            </div>
          </div>
          <div className="aw-dev-explorer-bar">
            <code className="aw-dev-crumb" title={explorerPath}>
              {explorerPath === '.' ? 'Workspace root' : explorerPath}
            </code>
            <SearchField
              value={explorerFilter}
              onChange={setExplorerFilter}
              placeholder="Filter files…"
              label="Filter files"
            />
          </div>
          {listingError ? (
            <div className="aw-banner is-warning" role="status">
              <CircleAlert size={15} aria-hidden="true" />
              <div>
                <strong>File list unavailable</strong>
                <p>{listingError}</p>
              </div>
            </div>
          ) : null}
          <div className="aw-dev-entries" role="list" aria-label="Workspace files">
            {explorerPath !== '.' && explorerPath !== '' ? (
              <button
                type="button"
                className="aw-dev-entry"
                onClick={() => void refreshFiles(dirnameOf(explorerPath))}
              >
                <FolderUp size={15} aria-hidden="true" />
                <span className="aw-dev-entry-name">..</span>
                <span className="aw-dev-entry-meta">Parent folder</span>
              </button>
            ) : null}
            {listingLoading && entries.length === 0 ? (
              <div className="aw-dev-loading">
                <Loader2 size={15} className="aw-spin" aria-hidden="true" />
                Loading workspace files…
              </div>
            ) : null}
            {!listingLoading && entries.length === 0 && !listingError ? (
              <p className="aw-dev-muted">
                This directory is empty. Use New file or New folder to add something.
              </p>
            ) : null}
            {visibleEntries.map((entry) => {
              const entryPath = normalizePath(entry.path);
              const isDir = entry.type === 'dir';
              const isOpening = openingPath === entryPath;
              return (
                <button
                  key={entryPath}
                  type="button"
                  role="listitem"
                  className={`aw-dev-entry${entryPath === activePath ? ' is-active' : ''}`}
                  onClick={() => {
                    if (isDir) void refreshFiles(entryPath);
                    else void openFile(entryPath);
                  }}
                  title={entryPath}
                >
                  {isOpening ? (
                    <Loader2 size={15} className="aw-spin" aria-hidden="true" />
                  ) : isDir ? (
                    <Folder size={15} aria-hidden="true" />
                  ) : (
                    <FileText size={15} aria-hidden="true" />
                  )}
                  <span className="aw-dev-entry-name">{entry.name}</span>
                  <span className="aw-dev-entry-meta">
                    {isDir ? 'Folder' : formatBytes(entry.size ?? 0)}
                  </span>
                </button>
              );
            })}
          </div>
        </section>

        <section className="aw-card aw-dev-editor-card" aria-label="Code editor">
          <div className="aw-dev-card-head">
            <div>
              <span className="aw-overline">Editor</span>
              <h2>{activeTab ? activeTab.name : 'Code editor'}</h2>
              <p className="aw-dev-card-sub">
                {activeTab
                  ? activeTab.path
                  : 'Open a file from the explorer to start editing.'}
              </p>
            </div>
            <div className="aw-dev-editor-actions">
              <Button
                size="sm"
                variant="secondary"
                icon={Undo2}
                onClick={undoActive}
                disabled={!canUndo}
                aria-label="Undo"
                title="Undo (Ctrl/Cmd+Z)"
              >
                Undo
              </Button>
              <Button
                size="sm"
                variant="secondary"
                icon={Redo2}
                onClick={redoActive}
                disabled={!canRedo}
                aria-label="Redo"
                title="Redo (Ctrl/Cmd+Shift+Z)"
              >
                Redo
              </Button>
              <Button
                size="sm"
                variant="primary"
                icon={Save}
                onClick={() => void saveActiveFile()}
                disabled={!activeTab || !dirty || saving}
                aria-label="Save file"
              >
                {saving ? 'Saving…' : 'Save'}
              </Button>
              <Button
                size="sm"
                variant="secondary"
                icon={Replace}
                onClick={() => setFindOpen((prev) => !prev)}
                disabled={!activeTab}
                aria-label="Find & replace"
              >
                Find &amp; replace
              </Button>
              <IconButton
                label="Copy file content"
                icon={Copy}
                onClick={() => void copyActiveContent()}
                disabled={!activeTab}
              />
              <IconButton
                label="Rename or move file"
                icon={Pencil}
                onClick={() => openFileDialog('rename')}
                disabled={!activeTab}
              />
              <IconButton
                label="Delete file"
                icon={Trash2}
                tone="danger"
                onClick={() => openFileDialog('delete')}
                disabled={!activeTab}
              />
            </div>
          </div>

          {tabs.length > 0 ? (
            <div className="aw-dev-tabs" role="tablist" aria-label="Open files">
              {tabs.map((tab) => {
                const isActive = tab.path === activePath;
                const isDirty = tab.content !== tab.savedContent;
                return (
                  <div
                    key={tab.path}
                    className={`aw-dev-tab${isActive ? ' is-active' : ''}`}
                  >
                    <button
                      type="button"
                      role="tab"
                      aria-selected={isActive}
                      className="aw-dev-tab-main"
                      onClick={() => setActivePath(tab.path)}
                      title={tab.path}
                    >
                      <FileCode2 size={14} aria-hidden="true" />
                      <span>{tab.name}</span>
                      {isDirty ? (
                        <i
                          className="aw-dev-dirty-dot"
                          aria-label="Unsaved changes"
                        />
                      ) : null}
                    </button>
                    <button
                      type="button"
                      className="aw-dev-tab-close"
                      aria-label={`Close ${tab.name}`}
                      onClick={() => closeTab(tab.path)}
                    >
                      <X size={13} aria-hidden="true" />
                    </button>
                  </div>
                );
              })}
            </div>
          ) : null}

          {editorNotice ? (
            <div className="aw-banner is-warning" role="status">
              <CircleAlert size={15} aria-hidden="true" />
              <div>
                <strong>Preview notice</strong>
                <p>{editorNotice}</p>
              </div>
            </div>
          ) : null}

          {activeTab ? (
            <>
              {findOpen ? (
                <div className="aw-dev-findbar" role="group" aria-label="Find and replace">
                  <input
                    type="text"
                    className="aw-input"
                    aria-label="Find in file"
                    placeholder="Find"
                    value={findText}
                    onChange={(event) => setFindText(event.target.value)}
                  />
                  <input
                    type="text"
                    className="aw-input"
                    aria-label="Replace with"
                    placeholder="Replace with"
                    value={replaceText}
                    onChange={(event) => setReplaceText(event.target.value)}
                  />
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={handleFindNext}
                    disabled={!findText}
                  >
                    Find next
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={replaceOne}
                    disabled={!findText}
                  >
                    Replace
                  </Button>
                  <Button
                    size="sm"
                    variant="secondary"
                    onClick={replaceAll}
                    disabled={!findText}
                  >
                    Replace all
                  </Button>
                  <span className="aw-dev-match-count" aria-live="polite">
                    {findText
                      ? `${matchCount} match${matchCount === 1 ? '' : 'es'}`
                      : 'Type to search'}
                  </span>
                  <IconButton
                    label="Close find and replace"
                    icon={X}
                    onClick={() => setFindOpen(false)}
                  />
                </div>
              ) : null}
              <div className="aw-dev-editor" data-dirty={dirty ? 'true' : 'false'}>
                <div className="aw-dev-gutter" ref={gutterRef} aria-hidden="true">
                  {lineNumbers.map((line) => (
                    <span key={line}>{line}</span>
                  ))}
                </div>
                <textarea
                  ref={textareaRef}
                  className="aw-dev-textarea"
                  data-dev-editor="true"
                  aria-label={`Editing ${activeTab.name}`}
                  value={activeTab.content}
                  onChange={(event) => updateActiveContent(event.target.value)}
                  onScroll={(event) => {
                    if (gutterRef.current) {
                      gutterRef.current.scrollTop = event.currentTarget.scrollTop;
                    }
                  }}
                  onKeyDown={handleEditorKeyDown}
                  onClick={(event) => updateCursorFromTextarea(event.currentTarget)}
                  onKeyUp={(event) => updateCursorFromTextarea(event.currentTarget)}
                  onSelect={(event) => updateCursorFromTextarea(event.currentTarget)}
                  spellCheck={false}
                  wrap="off"
                />
              </div>
              <div className="aw-dev-editor-status">
                <span>{activeTab.path}</span>
                <span>{`${formatNumber(totalLines)} lines · ${formatNumber(activeTab.content.length)} chars`}</span>
                <span>{`Ln ${cursor.line}, Col ${cursor.col}`}</span>
                <Badge tone={dirty ? 'warning' : 'success'} dot>
                  {dirty ? 'Unsaved changes' : 'All changes saved'}
                </Badge>
              </div>
            </>
          ) : (
            <EmptyBlock
              icon={FileCode2}
              title="No file open"
              body="Pick a file from the explorer, or create a new one to start editing with undo, redo, find and replace, and save."
              action={
                <div className="aw-dev-empty-actions">
                  <Button
                    variant="primary"
                    size="sm"
                    icon={FilePlus}
                    onClick={() => openFileDialog('new-file')}
                  >
                    New file
                  </Button>
                  <Button
                    variant="secondary"
                    size="sm"
                    icon={FolderPlus}
                    onClick={() => openFileDialog('new-folder')}
                  >
                    New folder
                  </Button>
                </div>
              }
            />
          )}
        </section>
      </div>

      <section className="aw-card aw-dev-runner" aria-label="Code and shell runner">
        <div className="aw-dev-card-head">
          <div>
            <span className="aw-overline">Execution</span>
            <h2>Code &amp; shell runner</h2>
            <p className="aw-dev-card-sub">
              Run Python in the active sandbox or an approval-gated shell command in the confined workspace.
            </p>
          </div>
          <FilterChips
            label="Runner mode"
            value={runnerMode}
            onChange={(id) => setRunnerMode(id === 'shell' ? 'shell' : 'python')}
            options={[
              { id: 'python', label: 'Python' },
              { id: 'shell', label: 'Shell' },
            ]}
          />
        </div>

        {runnerMode === 'python' ? (
          <div className="aw-dev-runner-body">
            <FormField
              label="Python code"
              hint="Executes through POST /v1/dev/run/python inside the configured sandbox."
            >
              <textarea
                className="aw-textarea aw-dev-runner-input"
                aria-label="Python code"
                value={pythonCode}
                onChange={(event) => setPythonCode(event.target.value)}
                rows={6}
                spellCheck={false}
              />
            </FormField>
            <div className="aw-dev-runner-actions">
              <Button
                variant="primary"
                size="sm"
                icon={Play}
                onClick={() => void runPython()}
                disabled={runBusy === 'python' || !pythonCode.trim()}
              >
                {runBusy === 'python' ? 'Running Python…' : 'Run Python'}
              </Button>
              <Button
                variant="ghost"
                size="sm"
                icon={RotateCcw}
                onClick={() => {
                  setRunSummary(null);
                  setRunError(null);
                  setRunnerApproval(null);
                }}
              >
                Clear output
              </Button>
            </div>
          </div>
        ) : (
          <div className="aw-dev-runner-body">
            <FormField
              label="Shell command"
              hint="Approval-gated through tool:run_shell; runs in the workspace root with a scrubbed environment."
            >
              <input
                type="text"
                className="aw-input"
                aria-label="Shell command"
                value={shellCommand}
                onChange={(event) => setShellCommand(event.target.value)}
                placeholder="echo hello"
                spellCheck={false}
              />
            </FormField>
            <div className="aw-dev-runner-actions">
              <Button
                variant="primary"
                size="sm"
                icon={Play}
                onClick={() => void runShell()}
                disabled={runBusy === 'shell' || !shellCommand.trim()}
              >
                {runBusy === 'shell' ? 'Running shell…' : 'Run shell'}
              </Button>
              <Button
                variant="ghost"
                size="sm"
                icon={RotateCcw}
                onClick={() => {
                  setRunSummary(null);
                  setRunError(null);
                  setRunnerApproval(null);
                }}
              >
                Clear output
              </Button>
            </div>
          </div>
        )}

        {runnerApproval ? (
          <div className="aw-banner is-warning" role="status">
            <ShieldCheck size={15} aria-hidden="true" />
            <div>
              <strong>{`Approval required for ${runnerApprovalTool}`}</strong>
              <p>
                {runnerApproval.error ||
                  `Grant ${runnerApprovalTool} approval, then run the command again.`}
              </p>
              {runnerApproval.action ? (
                <code className="aw-dev-action-code">{runnerApproval.action}</code>
              ) : null}
            </div>
            <div className="aw-banner-actions">
              <Button
                size="sm"
                variant="primary"
                icon={ShieldCheck}
                disabled={grantingIds.includes(runnerApprovalTool)}
                onClick={() => void grantApproval(runnerApprovalTool)}
              >
                {`Grant ${runnerApprovalTool} approval`}
              </Button>
            </div>
          </div>
        ) : null}

        {runError && !runnerApproval ? (
          <div className="aw-banner is-error" role="alert">
            <CircleAlert size={15} aria-hidden="true" />
            <div>
              <strong>Run failed</strong>
              <p>{runError}</p>
            </div>
          </div>
        ) : null}

        <div className="aw-dev-run-output" aria-live="polite">
          {runSummary ? (
            <>
              <div className="aw-dev-run-meta">
                <strong>
                  {runSummary.kind === 'python'
                    ? 'Python output'
                    : `Shell: ${runSummary.label}`}
                </strong>
                <Badge tone={runSummary.returncode === 0 ? 'success' : 'danger'} dot>
                  {`Exit code ${runSummary.returncode}`}
                </Badge>
                {runSummary.durationMs !== null ? (
                  <Badge tone="neutral">{formatDuration(runSummary.durationMs)}</Badge>
                ) : null}
                {runSummary.timedOut ? <Badge tone="warning">Timed out</Badge> : null}
                {runSummary.truncated ? <Badge tone="warning">Truncated</Badge> : null}
              </div>
              {runSummary.stdout ? (
                <div>
                  <span className="aw-dev-output-label">stdout</span>
                  <pre className="aw-code aw-dev-stdout" aria-label="Run stdout">
                    {runSummary.stdout}
                  </pre>
                </div>
              ) : (
                <p className="aw-dev-muted">No stdout was produced.</p>
              )}
              {runSummary.stderr ? (
                <div>
                  <span className="aw-dev-output-label">stderr</span>
                  <pre className="aw-code aw-dev-stderr" aria-label="Run stderr">
                    {runSummary.stderr}
                  </pre>
                </div>
              ) : null}
            </>
          ) : (
            <p className="aw-dev-muted">
              Run Python or an approved shell command to see stdout, stderr, exit code, and duration.
            </p>
          )}
        </div>
      </section>

      <div className="aw-grid-2 aw-dev-side-grid">
        <section className="aw-card aw-dev-search-card" aria-label="Workspace search">
          <div className="aw-dev-card-head">
            <div>
              <span className="aw-overline">Search</span>
              <h2>Workspace search</h2>
              <p className="aw-dev-card-sub">
                Find text across workspace files through the authenticated developer API.
              </p>
            </div>
          </div>
          <div className="aw-dev-search-bar">
            <input
              type="text"
              className="aw-input"
              aria-label="Search workspace files"
              placeholder="Regex or text, e.g. TODO"
              value={searchQuery}
              onChange={(event) => setSearchQuery(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter') {
                  event.preventDefault();
                  void runWorkspaceSearch();
                }
              }}
            />
            <Button
              variant="primary"
              size="sm"
              icon={Search}
              onClick={() => void runWorkspaceSearch()}
              disabled={searching || !searchQuery.trim()}
            >
              {searching ? 'Searching…' : 'Search files'}
            </Button>
          </div>
          {searchError ? (
            <div className="aw-banner is-warning" role="status">
              <CircleAlert size={15} aria-hidden="true" />
              <div>
                <strong>Search failed</strong>
                <p>{searchError}</p>
              </div>
            </div>
          ) : null}
          {searchResult ? (
            <div className="aw-dev-search-results">
              <p className="aw-dev-muted">
                {`${searchResult.matches.length} match${searchResult.matches.length === 1 ? '' : 'es'}${
                  typeof searchResult.files_scanned === 'number'
                    ? ` across ${formatNumber(searchResult.files_scanned)} files`
                    : ''
                }${searchResult.truncated ? ' (truncated)' : ''}`}
              </p>
              {searchResult.matches.length === 0 ? (
                <p className="aw-dev-muted">
                  No workspace matches. Try a different pattern.
                </p>
              ) : (
                <div className="aw-dev-search-list">
                  {searchResult.matches.map((match, index) => (
                    <button
                      key={`${match.file}:${match.line}:${index}`}
                      type="button"
                      className="aw-dev-search-hit"
                      onClick={() => void openFile(match.file)}
                      title={`Open ${match.file}`}
                    >
                      <span className="aw-dev-search-file">{`${match.file}:${match.line}`}</span>
                      <span className="aw-dev-search-text">{match.text}</span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          ) : (
            <p className="aw-dev-muted">
              Search results show the file, line number, and matching line. Click a hit to open it in the editor.
            </p>
          )}
        </section>

        <section className="aw-card aw-dev-approvals-card" aria-label="Tool approvals">
          <div className="aw-dev-card-head">
            <div>
              <span className="aw-overline">Policy</span>
              <h2>Tool approvals</h2>
              <p className="aw-dev-card-sub">
                Grant tenant-wide approval for mutating file tools and the shell runner. Every grant is admin-only.
              </p>
            </div>
            <Button
              variant="secondary"
              size="sm"
              icon={RefreshCw}
              onClick={() => void refreshApprovals()}
              disabled={approvalsUnavailable}
            >
              Refresh approvals
            </Button>
          </div>
          {approvalsUnavailable ? (
            <p className="aw-dev-muted">
              Approval status is unavailable in this client build.
            </p>
          ) : null}
          {approvalsError ? (
            <div className="aw-banner is-warning" role="status">
              <CircleAlert size={15} aria-hidden="true" />
              <div>
                <strong>Approvals unavailable</strong>
                <p>{approvalsError}</p>
              </div>
            </div>
          ) : null}
          {approvals.length > 0 ? (
            <div className="aw-dev-approval-list">
              {approvals.map((item) => (
                <div
                  key={item.tool_id}
                  className="aw-dev-approval-row"
                  data-tool={item.tool_id}
                >
                  <div className="aw-dev-approval-text">
                    <strong>{item.tool_id}</strong>
                    <code className="aw-dev-action-code">{item.action}</code>
                  </div>
                  <div className="aw-dev-approval-actions">
                    <Badge tone={item.approved ? 'success' : 'warning'} dot>
                      {item.approved ? 'Approved' : 'Pending'}
                    </Badge>
                    {!item.approved ? (
                      <Button
                        size="sm"
                        variant="secondary"
                        icon={ShieldCheck}
                        disabled={grantingIds.includes(item.tool_id)}
                        onClick={() => void grantApproval(item.tool_id)}
                      >
                        {`Grant ${item.tool_id}`}
                      </Button>
                    ) : null}
                  </div>
                </div>
              ))}
            </div>
          ) : !approvalsUnavailable && !approvalsError ? (
            <p className="aw-dev-muted">No approval-gated tools reported yet.</p>
          ) : null}
        </section>
      </div>

      <Modal
        open={fileDialog !== null}
        title={fileDialogTitle(fileDialog)}
        description={
          fileDialog?.mode === 'delete'
            ? 'This action removes the file from the workspace.'
            : 'Paths are relative to the workspace root and enforced by workspace confinement.'
        }
        onClose={() => {
          if (dialogBusy) return;
          setFileDialog(null);
          setDialogError(null);
        }}
        footer={
          <>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                setFileDialog(null);
                setDialogError(null);
              }}
              disabled={dialogBusy}
            >
              Cancel
            </Button>
            <Button
              variant={fileDialog?.mode === 'delete' ? 'danger' : 'primary'}
              size="sm"
              onClick={() => void submitFileDialog()}
              disabled={
                dialogBusy ||
                !fileDialog ||
                (fileDialog.mode !== 'delete' && !fileDialog.value.trim())
              }
            >
              {dialogBusy ? 'Working…' : fileDialogConfirmLabel(fileDialog?.mode)}
            </Button>
          </>
        }
      >
        {fileDialog?.mode === 'delete' ? (
          <>
            {dialogError ? (
              <div className="aw-banner is-error" role="alert">
                <CircleAlert size={15} aria-hidden="true" />
                <div>
                  <strong>Action failed</strong>
                  <p>{dialogError}</p>
                </div>
              </div>
            ) : null}
            <p>
              {`Delete ${fileDialog.target}? This removes the file from the workspace and cannot be undone from editor history.`}
            </p>
          </>
        ) : (
          <>
            <FormField
              label={fileDialogFieldLabel(fileDialog?.mode)}
              hint={
                fileDialog?.mode === 'rename'
                  ? 'Enter a new workspace-relative path to move or rename this file.'
                  : 'Use forward slashes for nested paths, e.g. src/new_module.py.'
              }
            >
              <input
                type="text"
                className="aw-input"
                aria-label={fileDialogFieldLabel(fileDialog?.mode)}
                value={fileDialog?.value ?? ''}
                onChange={(event) =>
                  setFileDialog((prev) =>
                    prev ? { ...prev, value: event.target.value } : prev,
                  )
                }
                onKeyDown={(event) => {
                  if (
                    event.key === 'Enter' &&
                    fileDialog?.value.trim() &&
                    !dialogBusy
                  ) {
                    event.preventDefault();
                    void submitFileDialog();
                  }
                }}
                spellCheck={false}
                autoFocus
              />
            </FormField>
            {dialogError ? (
              <div className="aw-banner is-error" role="alert">
                <CircleAlert size={15} aria-hidden="true" />
                <div>
                  <strong>Action failed</strong>
                  <p>{dialogError}</p>
                </div>
              </div>
            ) : null}
          </>
        )}
      </Modal>

      <Modal
        open={shortcutsOpen}
        title="Keyboard shortcuts"
        description="Editing shortcuts active while the Developer workbench is mounted."
        size="sm"
        onClose={() => setShortcutsOpen(false)}
        footer={
          <Button variant="secondary" size="sm" onClick={() => setShortcutsOpen(false)}>
            Close
          </Button>
        }
      >
        <ul className="aw-dev-shortcuts">
          <li>
            <span>
              <kbd>Ctrl/Cmd</kbd> + <kbd>Z</kbd>
            </span>
            <span>Undo last editor change</span>
          </li>
          <li>
            <span>
              <kbd>Ctrl/Cmd</kbd> + <kbd>Shift</kbd> + <kbd>Z</kbd> or{' '}
              <kbd>Ctrl</kbd> + <kbd>Y</kbd>
            </span>
            <span>Redo undone change</span>
          </li>
          <li>
            <span>
              <kbd>Ctrl/Cmd</kbd> + <kbd>S</kbd>
            </span>
            <span>Save the active file</span>
          </li>
          <li>
            <span>
              <kbd>Ctrl/Cmd</kbd> + <kbd>F</kbd>
            </span>
            <span>Open find and replace</span>
          </li>
          <li>
            <span>
              <kbd>Tab</kbd>
            </span>
            <span>Insert two spaces in the editor</span>
          </li>
          <li>
            <span>
              <kbd>Esc</kbd>
            </span>
            <span>Close dialogs and menus</span>
          </li>
        </ul>
      </Modal>
    </div>
  );
};

export default DeveloperView;
