/**
 * Workspace chrome — collapsible left sidebar, top bar, global search,
 * theme switch, settings shortcut, and operator avatar menu.
 */

import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  AudioLines,
  Bell,
  Bot,
  Boxes,
  BrainCircuit,
  ChevronDown,
  ClipboardCheck,
  Cloud,
  CloudOff,
  Code2,
  CornerDownLeft,
  FlaskConical,
  HardDrive,
  Keyboard,
  LayoutDashboard,
  Lightbulb,
  ListChecks,
  Menu,
  MessageSquare,
  MessagesSquare,
  Moon,
  Palette,
  PanelLeftClose,
  PanelLeftOpen,
  PanelsTopLeft,
  Plug,
  RefreshCw,
  ScrollText,
  Search,
  Settings,
  Shield,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Sun,
  Terminal,
  Wrench,
  X,
  type LucideIcon,
} from 'lucide-react';
import {
  SEED_AGENTS,
  SEED_CONVERSATIONS,
  SEED_FINDINGS,
  SEED_TASKS,
  SEED_TOOLS,
  relativeTime,
  titleCase,
  type ViewId,
} from './workspaceData';
import { Toggle, useDismissable } from './ViewPrimitives';
import { api, type DashboardIdentity } from '../../services/api';
import {
  useWorkspaceSyncStatus,
  type WorkspaceSyncStatus,
} from '../../services/workspaceSync';

export interface NavItem {
  id: ViewId;
  label: string;
  icon: LucideIcon;
}

export const FUNCTION_NAV: NavItem[] = [
  { id: 'dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { id: 'chat', label: 'Chat', icon: MessageSquare },
  { id: 'developer', label: 'Developer', icon: Code2 },
  { id: 'tasks', label: 'Tasks', icon: ListChecks },
  { id: 'findings', label: 'Findings', icon: Lightbulb },
  { id: 'traffic', label: 'Traffic', icon: Activity },
  { id: 'tool-execution', label: 'Tool Execution', icon: Terminal },
  { id: 'llm-recording', label: 'LLM Recording', icon: AudioLines },
  { id: 'assets', label: 'Assets', icon: Boxes },
  { id: 'asset-sync', label: 'Asset Sync', icon: RefreshCw },
  { id: 'workspace', label: 'Workspace', icon: PanelsTopLeft },
  { id: 'autonomy', label: 'Dream & Self-Heal', icon: Moon },
  { id: 'intelligence', label: 'Z3 & Entropy', icon: ShieldCheck },
  { id: 'artex', label: 'ARTEX Lab', icon: FlaskConical },
];

export const SYSTEM_NAV: NavItem[] = [
  { id: 'llm', label: 'LLM', icon: BrainCircuit },
  { id: 'agent', label: 'Agent', icon: Bot },
  { id: 'mcp', label: 'MCP', icon: Plug },
  { id: 'skill', label: 'Skill', icon: Sparkles },
  { id: 'tools', label: 'Tools', icon: Wrench },
  { id: 'notifications', label: 'Notifications', icon: Bell },
  { id: 'interception-rules', label: 'Interception Rules', icon: Shield },
  { id: 'asset-interception', label: 'Asset Interception', icon: ShieldAlert },
  { id: 'approval-records', label: 'Approval Records', icon: ClipboardCheck },
  { id: 'logs', label: 'Logs', icon: ScrollText },
  { id: 'system-settings', label: 'System Settings', icon: Settings },
];

export const ALL_NAV_ITEMS: NavItem[] = [...FUNCTION_NAV, ...SYSTEM_NAV];

const VIEW_SUBTITLES: Record<ViewId, string> = {
  dashboard: 'Workspace overview and Main agent',
  chat: 'Conversations with agents',
  developer: 'Workspace IDE and execution engine',
  tasks: 'Work queue and statuses',
  findings: 'Risks and observations',
  traffic: 'Requests, errors, and latency',
  'tool-execution': 'Tool call history and approvals',
  'llm-recording': 'Captured prompts and responses',
  assets: 'Models, datasets, prompts, and artifacts',
  'asset-sync': 'Replication targets and sync jobs',
  workspace: 'Instance health and projects',
  autonomy: 'Dream cycles and tool self-healing',
  intelligence: 'Z3 proofs, spectral entropy, architecture & plan gate',
  artex: 'LLM breakers, exploration graph, RSI lessons & skill gaps',
  llm: 'Providers, routing, and defaults',
  agent: 'Agent definitions and runtime limits',
  mcp: 'Model Context Protocol servers',
  skill: 'Reusable agent skills',
  tools: 'Tool registry and playground',
  notifications: 'Alerts and notification preferences',
  'interception-rules': 'Ordered traffic rules',
  'asset-interception': 'Asset scan policies and quarantine',
  'approval-records': 'Approval audit trail',
  logs: 'Structured runtime logs',
  'system-settings': 'Workspace-wide preferences',
};

export const VIEW_LABELS: Record<ViewId, string> = ALL_NAV_ITEMS.reduce(
  (acc, item) => {
    acc[item.id] = item.label;
    return acc;
  },
  {} as Record<ViewId, string>,
);

/* ── Global search index ──────────────────────────────────────────────────── */

interface SearchEntry {
  id: string;
  kind: 'Actions' | 'Views' | 'Conversations' | 'Tasks' | 'Findings' | 'Tools';
  label: string;
  sub: string;
  view?: ViewId;
  onSelect?: () => void;
  icon: LucideIcon;
}

const SEARCH_KIND_ORDER: SearchEntry['kind'][] = [
  'Actions',
  'Views',
  'Conversations',
  'Tasks',
  'Findings',
  'Tools',
];

function buildSearchIndex(): SearchEntry[] {
  const viewEntries: SearchEntry[] = ALL_NAV_ITEMS.map((item) => ({
    id: `view:${item.id}`,
    kind: 'Views',
    label: item.label,
    sub: VIEW_SUBTITLES[item.id],
    view: item.id,
    icon: item.icon,
  }));
  const conversationEntries: SearchEntry[] = SEED_CONVERSATIONS.map((conv) => {
    const agent = SEED_AGENTS.find((a) => a.id === conv.agentId);
    return {
      id: `conv:${conv.id}`,
      kind: 'Conversations' as const,
      label: conv.title,
      sub: `${agent?.name ?? 'Agent'} · ${relativeTime(conv.updatedAt)}`,
      view: 'chat' as ViewId,
      icon: MessagesSquare,
    };
  });
  const taskEntries: SearchEntry[] = SEED_TASKS.map((task) => ({
    id: `task:${task.id}`,
    kind: 'Tasks' as const,
    label: task.title,
    sub: `${task.id} · ${titleCase(task.status)} · ${titleCase(task.priority)}`,
    view: 'tasks' as ViewId,
    icon: ListChecks,
  }));
  const findingEntries: SearchEntry[] = SEED_FINDINGS.map((finding) => ({
    id: `finding:${finding.id}`,
    kind: 'Findings' as const,
    label: finding.title,
    sub: `${titleCase(finding.severity)} · ${titleCase(finding.status)} · ${finding.target}`,
    view: 'findings' as ViewId,
    icon: Lightbulb,
  }));
  const toolEntries: SearchEntry[] = SEED_TOOLS.map((tool) => ({
    id: `tool:${tool.id}`,
    kind: 'Tools' as const,
    label: tool.name,
    sub: `${tool.category} · ${tool.source}`,
    view: 'tools' as ViewId,
    icon: Wrench,
  }));
  return [
    ...viewEntries,
    ...conversationEntries,
    ...taskEntries,
    ...findingEntries,
    ...toolEntries,
  ];
}

const SEARCH_INDEX = buildSearchIndex();

function useSearchResults(
  query: string,
  actions: SearchEntry[],
): Array<{ kind: SearchEntry['kind']; items: SearchEntry[] }> {
  return useMemo(() => {
    const q = query.trim().toLowerCase();
    const combined = [...actions, ...SEARCH_INDEX];
    const matches = q
      ? combined.filter(
          (entry) =>
            entry.label.toLowerCase().includes(q) || entry.sub.toLowerCase().includes(q),
        )
      : [...actions.slice(0, 4), ...SEARCH_INDEX.filter((entry) => entry.kind === 'Views').slice(0, 8)];
    const groups: Array<{ kind: SearchEntry['kind']; items: SearchEntry[] }> = [];
    for (const kind of SEARCH_KIND_ORDER) {
      const items = matches.filter((entry) => entry.kind === kind).slice(0, 6);
      if (items.length > 0) groups.push({ kind, items });
    }
    return groups;
  }, [query, actions]);
}

/* ── Component ────────────────────────────────────────────────────────────── */

export type ThemeMode = 'light' | 'dark';
export type ThemePreset = 'default' | 'neon' | 'tangerine' | 'brutalist' | 'soft-pop';

const THEME_PRESET_OPTIONS: Array<{ id: ThemePreset; label: string; swatch: string }> = [
  { id: 'default', label: 'Default', swatch: '#111113' },
  { id: 'neon', label: 'Neon', swatch: '#00685f' },
  { id: 'tangerine', label: 'Tangerine', swatch: '#e05d2c' },
  { id: 'brutalist', label: 'Brutalist', swatch: '#eb3c27' },
  { id: 'soft-pop', label: 'Soft Pop', swatch: '#574ae2' },
];

const SYNC_COPY: Record<
  WorkspaceSyncStatus,
  { label: string; detail: string; icon: LucideIcon; busy: boolean }
> = {
  local: { label: 'Local', detail: 'Connected · local mode', icon: HardDrive, busy: false },
  hydrating: {
    label: 'Restoring',
    detail: 'Restoring saved workspace…',
    icon: RefreshCw,
    busy: true,
  },
  syncing: { label: 'Syncing', detail: 'Saving workspace state…', icon: RefreshCw, busy: true },
  synced: { label: 'Synced', detail: 'Synced · workspace state', icon: Cloud, busy: false },
  error: { label: 'Offline', detail: 'Offline · local cache', icon: CloudOff, busy: false },
};

interface WorkspaceChromeProps {
  activeView: ViewId;
  onNavigate: (view: ViewId) => void;
  theme: ThemeMode;
  onToggleTheme: () => void;
  themePreset?: ThemePreset;
  onChangeThemePreset?: (preset: ThemePreset) => void;
  collapsed: boolean;
  onToggleCollapsed: () => void;
  children: React.ReactNode;
}

export const WorkspaceChrome: React.FC<WorkspaceChromeProps> = ({
  activeView,
  onNavigate,
  theme,
  onToggleTheme,
  themePreset = 'default',
  onChangeThemePreset,
  collapsed,
  onToggleCollapsed,
  children,
}) => {
  const [presetOpen, setPresetOpen] = useState(false);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const [openBreakers, setOpenBreakers] = useState(0);
  const presetWrapRef = useDismissable<HTMLDivElement>(presetOpen, () => setPresetOpen(false));
  const shortcutsRef = useDismissable<HTMLDivElement>(shortcutsOpen, () => setShortcutsOpen(false));
  const [mobileOpen, setMobileOpen] = useState(false);
  // On small screens the sidebar is an off-canvas drawer: always show full labels there.
  const navCollapsed = collapsed && !mobileOpen;
  const syncStatus = useWorkspaceSyncStatus();
  const sync = SYNC_COPY[syncStatus];
  const SyncIcon = sync.busy ? RefreshCw : sync.icon;
  const [identity, setIdentity] = useState<DashboardIdentity | null>(null);
  const operatorName = identity?.display_name?.trim() || 'Local operator';
  const operatorRole =
    identity?.role === 'admin'
      ? 'Administrator'
      : identity?.role
        ? titleCase(identity.role)
        : 'Administrator';
  const operatorMeta = identity
    ? `${identity.user_id}@${identity.tenant_id}`
    : 'local@nexus';
  const operatorInitials = useMemo(() => {
    const parts = operatorName.split(/\s+/).filter(Boolean);
    if (parts.length === 0) return 'LO';
    if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
    return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
  }, [operatorName]);
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [highlight, setHighlight] = useState(0);
  const [avatarOpen, setAvatarOpen] = useState(false);
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  const searchWrapRef = useDismissable<HTMLDivElement>(searchOpen, () => setSearchOpen(false));
  const avatarWrapRef = useDismissable<HTMLDivElement>(avatarOpen, () => setAvatarOpen(false));

  const isMac =
    typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform || '');

  const quickActions = useMemo<SearchEntry[]>(() => {
    const items: SearchEntry[] = [
      {
        id: 'act:theme',
        kind: 'Actions',
        label: `Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`,
        sub: 'Toggle workspace appearance',
        icon: theme === 'dark' ? Sun : Moon,
        onSelect: () => onToggleTheme(),
      },
      {
        id: 'act:sidebar',
        kind: 'Actions',
        label: collapsed ? 'Expand sidebar' : 'Collapse sidebar',
        sub: 'Toggle navigation rail width',
        icon: collapsed ? PanelLeftOpen : PanelLeftClose,
        onSelect: () => onToggleCollapsed(),
      },
      {
        id: 'act:shortcuts',
        kind: 'Actions',
        label: 'Keyboard shortcuts',
        sub: 'View quick hotkeys (?)',
        icon: Keyboard,
        onSelect: () => setShortcutsOpen(true),
      },
    ];
    if (onChangeThemePreset) {
      for (const option of THEME_PRESET_OPTIONS) {
        items.push({
          id: `act:preset:${option.id}`,
          kind: 'Actions',
          label: `Theme preset: ${option.label}`,
          sub: themePreset === option.id ? 'Active preset' : 'Apply ARTEX palette preset',
          icon: Palette,
          onSelect: () => onChangeThemePreset(option.id),
        });
      }
    }
    return items;
  }, [theme, onToggleTheme, collapsed, onToggleCollapsed, onChangeThemePreset, themePreset]);

  const searchGroups = useSearchResults(searchQuery, quickActions);
  const flatResults = useMemo(
    () => searchGroups.flatMap((group) => group.items),
    [searchGroups],
  );

  useEffect(() => {
    setHighlight(0);
  }, [searchQuery, searchOpen]);

  useEffect(() => {
    const handleKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setSearchOpen(true);
        searchInputRef.current?.focus();
        searchInputRef.current?.select();
        return;
      }
      const target = event.target as HTMLElement | null;
      const inInput =
        target &&
        (target.tagName === 'INPUT' ||
          target.tagName === 'TEXTAREA' ||
          target.tagName === 'SELECT' ||
          target.isContentEditable);
      if (!inInput && !event.metaKey && !event.ctrlKey && !event.altKey && event.key === '?') {
        event.preventDefault();
        setShortcutsOpen((prev) => !prev);
      }
    };
    document.addEventListener('keydown', handleKey);
    return () => document.removeEventListener('keydown', handleKey);
  }, []);

  useEffect(() => {
    let alive = true;
    const client = api as unknown as {
      getArtexLlmHealth?: () => Promise<{ open_count?: number }>;
    };
    if (typeof client.getArtexLlmHealth !== 'function') return undefined;
    const poll = () => {
      client
        .getArtexLlmHealth!()
        .then((snap) => {
          if (alive && snap && typeof snap.open_count === 'number') {
            setOpenBreakers(snap.open_count);
          }
        })
        .catch(() => {
          /* ignore offline backend */
        });
    };
    poll();
    const timer = window.setInterval(poll, 30000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    let alive = true;
    const client = api as unknown as {
      getOperatorIdentity?: () => Promise<DashboardIdentity>;
    };
    if (typeof client.getOperatorIdentity !== 'function') return undefined;
    client
      .getOperatorIdentity()
      .then((next) => {
        if (alive && next && typeof next === 'object') setIdentity(next);
      })
      .catch(() => {
        /* keep the local operator fallback */
      });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (!mobileOpen) return undefined;
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setMobileOpen(false);
    };
    document.addEventListener('keydown', handleKey);
    return () => document.removeEventListener('keydown', handleKey);
  }, [mobileOpen]);

  const go = (view: ViewId) => {
    onNavigate(view);
    setMobileOpen(false);
    setSearchOpen(false);
    setSearchQuery('');
    setAvatarOpen(false);
  };

  const pickResult = (entry: SearchEntry | undefined) => {
    if (!entry) return;
    searchInputRef.current?.blur();
    if (entry.onSelect) {
      entry.onSelect();
      setSearchOpen(false);
      setSearchQuery('');
      return;
    }
    if (entry.view) go(entry.view);
  };

  const handleSearchKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      if (flatResults.length > 0) setHighlight((prev) => (prev + 1) % flatResults.length);
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      if (flatResults.length > 0) {
        setHighlight((prev) => (prev - 1 + flatResults.length) % flatResults.length);
      }
    } else if (event.key === 'Enter') {
      event.preventDefault();
      pickResult(flatResults[highlight] ?? flatResults[0]);
    } else if (event.key === 'Escape') {
      setSearchOpen(false);
      searchInputRef.current?.blur();
    }
  };

  let flatIndex = -1;

  return (
    <div className="aw-root" data-theme={theme}>
      <div className="aw-shell">
        {mobileOpen ? (
          <button
            type="button"
            className="aw-sidebar-scrim"
            aria-label="Close navigation"
            onClick={() => setMobileOpen(false)}
          />
        ) : null}

        <aside
          className={`aw-sidebar${collapsed ? ' is-collapsed' : ''}${mobileOpen ? ' is-mobile-open' : ''}`}
          aria-label="Workspace navigation"
        >
          <div className="aw-brand">
            <span className="aw-brand-mark" aria-hidden="true">
              <svg viewBox="0 0 24 24" width="18" height="18" fill="none">
                <path
                  d="M6 18V6l12 12V6"
                  stroke="currentColor"
                  strokeWidth="2.4"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
            </span>
            {!navCollapsed ? (
              <span className="aw-brand-text">
                <strong>NEXUS</strong>
                <span>Workspace OS</span>
              </span>
            ) : null}
            <button
              type="button"
              className="aw-icon-btn aw-sidebar-mobile-close"
              aria-label="Close navigation"
              onClick={() => setMobileOpen(false)}
            >
              <X size={17} aria-hidden="true" />
            </button>
          </div>

          <nav className="aw-nav" aria-label="Workspace views">
            <div className="aw-nav-group">
              {!navCollapsed ? <p className="aw-nav-label">Functions</p> : <div className="aw-nav-rule" />}
              {FUNCTION_NAV.map((item) => {
                const Icon = item.icon;
                const active = activeView === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    className={`aw-nav-item${active ? ' is-active' : ''}`}
                    onClick={() => go(item.id)}
                    aria-current={active ? 'page' : undefined}
                    title={navCollapsed ? item.label : undefined}
                  >
                    <Icon size={17} aria-hidden="true" />
                    {!navCollapsed ? <span>{item.label}</span> : null}
                  </button>
                );
              })}
            </div>

            <div className="aw-nav-group">
              {!navCollapsed ? <p className="aw-nav-label">System</p> : <div className="aw-nav-rule" />}
              {SYSTEM_NAV.map((item) => {
                const Icon = item.icon;
                const active = activeView === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    className={`aw-nav-item${active ? ' is-active' : ''}`}
                    onClick={() => go(item.id)}
                    aria-current={active ? 'page' : undefined}
                    title={navCollapsed ? item.label : undefined}
                  >
                    <Icon size={17} aria-hidden="true" />
                    {!navCollapsed ? <span>{item.label}</span> : null}
                  </button>
                );
              })}
            </div>
          </nav>

          <div className="aw-sidebar-foot">
            {!navCollapsed ? (
              <div className="aw-env-card">
                <span
                  className={`aw-status-dot${syncStatus === 'error' ? ' is-error' : ' is-online'}`}
                  aria-hidden="true"
                />
                <div className="aw-env-text">
                  <strong>Local workspace</strong>
                  <span>{sync.detail}</span>
                </div>
              </div>
            ) : (
              <div className="aw-env-dot" title={`Local workspace · ${sync.detail}`}>
                <span
                  className={`aw-status-dot${syncStatus === 'error' ? ' is-error' : ' is-online'}`}
                  aria-hidden="true"
                />
              </div>
            )}
            <button
              type="button"
              className="aw-collapse-btn"
              onClick={onToggleCollapsed}
              aria-label={navCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
              title={navCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            >
              {navCollapsed ? (
                <PanelLeftOpen size={16} aria-hidden="true" />
              ) : (
                <>
                  <PanelLeftClose size={16} aria-hidden="true" />
                  <span>Collapse</span>
                </>
              )}
            </button>
          </div>
        </aside>

        <div className="aw-main">
          <header className="aw-topbar">
            <button
              type="button"
              className="aw-icon-btn aw-mobile-menu"
              aria-label="Open navigation"
              onClick={() => setMobileOpen(true)}
            >
              <Menu size={18} aria-hidden="true" />
            </button>

            <div className="aw-topbar-search" ref={searchWrapRef}>
              <Search size={15} className="aw-topbar-search-icon" aria-hidden="true" />
              <input
                ref={searchInputRef}
                type="text"
                value={searchQuery}
                placeholder="Search views, conversations, tasks, findings…"
                aria-label="Search workspace"
                role="combobox"
                aria-expanded={searchOpen}
                aria-controls="aw-search-results"
                aria-autocomplete="list"
                onFocus={() => setSearchOpen(true)}
                onChange={(event) => {
                  setSearchQuery(event.target.value);
                  setSearchOpen(true);
                }}
                onKeyDown={handleSearchKeyDown}
              />
              <kbd className="aw-kbd">{isMac ? '⌘K' : 'Ctrl K'}</kbd>

              {searchOpen ? (
                <div className="aw-search-menu" id="aw-search-results" role="listbox">
                  {flatResults.length === 0 ? (
                    <div className="aw-search-empty">
                      <p>No matches for “{searchQuery.trim()}”</p>
                      <span>Try a view name, task, finding, tool, or conversation.</span>
                    </div>
                  ) : (
                    <>
                      {searchGroups.map((group) => (
                        <div className="aw-search-group" key={group.kind}>
                          <p className="aw-search-kind">{group.kind}</p>
                          {group.items.map((entry) => {
                            flatIndex += 1;
                            const index = flatIndex;
                            const Icon = entry.icon;
                            return (
                              <button
                                key={entry.id}
                                type="button"
                                role="option"
                                aria-selected={highlight === index}
                                className={`aw-search-item${highlight === index ? ' is-highlighted' : ''}`}
                                onMouseEnter={() => setHighlight(index)}
                                onClick={() => pickResult(entry)}
                              >
                                <span className="aw-search-item-icon" aria-hidden="true">
                                  <Icon size={15} />
                                </span>
                                <span className="aw-search-item-text">
                                  <strong>{entry.label}</strong>
                                  <span>{entry.sub}</span>
                                </span>
                                <CornerDownLeft
                                  size={13}
                                  className="aw-search-enter"
                                  aria-hidden="true"
                                />
                              </button>
                            );
                          })}
                        </div>
                      ))}
                      <div className="aw-search-foot">
                        <span>
                          <kbd>↑</kbd>
                          <kbd>↓</kbd> navigate
                        </span>
                        <span>
                          <kbd>↵</kbd> open
                        </span>
                        <span>
                          <kbd>esc</kbd> close
                        </span>
                      </div>
                    </>
                  )}
                </div>
              ) : null}
            </div>

            <div className="aw-topbar-actions">
              {openBreakers > 0 ? (
                <button
                  type="button"
                  className="aw-breaker-pill"
                  onClick={() => go('artex')}
                  title="Open ARTEX Lab to inspect or reset tripped LLM circuit breakers"
                >
                  <ShieldAlert size={13} aria-hidden="true" />
                  <span>{openBreakers} breaker{openBreakers === 1 ? '' : 's'} open</span>
                </button>
              ) : null}
              <span
                className={`aw-sync-pill is-${syncStatus}`}
                role="status"
                aria-live="polite"
                title={sync.detail}
              >
                <SyncIcon
                  size={13}
                  className={sync.busy ? 'is-spinning' : undefined}
                  aria-hidden="true"
                />
                <span>{sync.label}</span>
              </span>
              {onChangeThemePreset ? (
                <div className="aw-preset-wrap" ref={presetWrapRef}>
                  <button
                    type="button"
                    className={`aw-icon-btn aw-topbar-btn${presetOpen ? ' is-active' : ''}`}
                    onClick={() => setPresetOpen((prev) => !prev)}
                    aria-haspopup="menu"
                    aria-expanded={presetOpen}
                    aria-label="Choose theme preset"
                    title="Choose theme preset"
                  >
                    <Palette size={17} aria-hidden="true" />
                  </button>
                  {presetOpen ? (
                    <div className="aw-menu aw-preset-menu" role="menu" aria-label="Theme presets">
                      {THEME_PRESET_OPTIONS.map((option) => (
                        <button
                          key={option.id}
                          type="button"
                          role="menuitemradio"
                          aria-checked={themePreset === option.id}
                          className={`aw-preset-item${themePreset === option.id ? ' is-active' : ''}`}
                          onClick={() => {
                            onChangeThemePreset(option.id);
                            setPresetOpen(false);
                          }}
                        >
                          <span
                            className="aw-preset-swatch"
                            style={{ backgroundColor: option.swatch }}
                            aria-hidden="true"
                          />
                          <span>{option.label}</span>
                        </button>
                      ))}
                    </div>
                  ) : null}
                </div>
              ) : null}
              <button
                type="button"
                className="aw-icon-btn aw-topbar-btn"
                onClick={onToggleTheme}
                aria-label={`Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`}
                title={`Switch to ${theme === 'dark' ? 'light' : 'dark'} theme`}
              >
                {theme === 'dark' ? (
                  <Sun size={17} aria-hidden="true" />
                ) : (
                  <Moon size={17} aria-hidden="true" />
                )}
              </button>
              <button
                type="button"
                className={`aw-icon-btn aw-topbar-btn${shortcutsOpen ? ' is-active' : ''}`}
                onClick={() => setShortcutsOpen((prev) => !prev)}
                aria-label="Keyboard shortcuts"
                title="Keyboard shortcuts (?)"
              >
                <Keyboard size={17} aria-hidden="true" />
              </button>
              <button
                type="button"
                className={`aw-icon-btn aw-topbar-btn${activeView === 'system-settings' ? ' is-active' : ''}`}
                onClick={() => go('system-settings')}
                aria-label="Open system settings"
                title="System settings"
              >
                <Settings size={17} aria-hidden="true" />
              </button>
              <span className="aw-topbar-divider" aria-hidden="true" />

              <div className="aw-avatar-wrap" ref={avatarWrapRef}>
                <button
                  type="button"
                  className="aw-avatar-btn"
                  onClick={() => setAvatarOpen((prev) => !prev)}
                  aria-haspopup="menu"
                  aria-expanded={avatarOpen}
                  aria-label="Open operator menu"
                >
                  <span className="aw-avatar" aria-hidden="true">
                    {operatorInitials}
                  </span>
                  <span className="aw-avatar-meta">
                    <strong>{operatorName}</strong>
                    <span>{operatorRole}</span>
                  </span>
                  <ChevronDown size={14} aria-hidden="true" />
                </button>

                {avatarOpen ? (
                  <div className="aw-menu aw-profile-menu" role="menu">
                    <div className="aw-profile-head">
                      <span className="aw-avatar aw-avatar-lg" aria-hidden="true">
                        {operatorInitials}
                      </span>
                      <div>
                        <strong>{operatorName}</strong>
                        <span>
                          {operatorMeta} · {operatorRole}
                        </span>
                      </div>
                    </div>
                    <div className="aw-menu-sep" />
                    <button
                      type="button"
                      role="menuitem"
                      className="aw-menu-item"
                      onClick={() => go('workspace')}
                    >
                      <PanelsTopLeft size={15} aria-hidden="true" />
                      <span>Workspace overview</span>
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      className="aw-menu-item"
                      onClick={() => go('system-settings')}
                    >
                      <Settings size={15} aria-hidden="true" />
                      <span>System settings</span>
                    </button>
                    <div className="aw-menu-sep" />
                    <div className="aw-menu-row">
                      <span className="aw-menu-row-label">
                        {theme === 'dark' ? (
                          <Moon size={15} aria-hidden="true" />
                        ) : (
                          <Sun size={15} aria-hidden="true" />
                        )}
                        Dark theme
                      </span>
                      <Toggle
                        checked={theme === 'dark'}
                        onChange={onToggleTheme}
                        label="Dark theme"
                      />
                    </div>
                    <div className="aw-menu-row">
                      <span className="aw-menu-row-label">
                        <PanelLeftClose size={15} aria-hidden="true" />
                        Collapse sidebar
                      </span>
                      <Toggle
                        checked={collapsed}
                        onChange={onToggleCollapsed}
                        label="Collapse sidebar"
                      />
                    </div>
                    <div className="aw-menu-sep" />
                    <div className="aw-menu-meta">
                      NEXUS v2.4 · {syncStatus === 'local' ? 'Local mode' : 'Workspace sync'}
                    </div>
                  </div>
                ) : null}
              </div>
            </div>
          </header>

          <div className="aw-content">{children}</div>
        </div>
      </div>

      {shortcutsOpen ? (
        <div className="aw-scrim" role="presentation">
          <div
            ref={shortcutsRef}
            className="aw-shortcuts-modal"
            role="dialog"
            aria-modal="true"
            aria-label="Keyboard shortcuts"
          >
            <div className="aw-shortcuts-head">
              <div>
                <span className="aw-overline">Quick reference</span>
                <h2>Keyboard shortcuts</h2>
              </div>
              <button
                type="button"
                className="aw-icon-btn"
                onClick={() => setShortcutsOpen(false)}
                aria-label="Close shortcuts dialog"
              >
                <X size={16} aria-hidden="true" />
              </button>
            </div>
            <ul className="aw-shortcuts-list">
              <li>
                <span>Open Command Palette</span>
                <span>
                  <kbd>{isMac ? '⌘' : 'Ctrl'}</kbd> <kbd>K</kbd>
                </span>
              </li>
              <li>
                <span>Show / hide shortcuts</span>
                <kbd>?</kbd>
              </li>
              <li>
                <span>Send message</span>
                <kbd>Enter</kbd>
              </li>
              <li>
                <span>New line in composer</span>
                <span>
                  <kbd>Shift</kbd> <kbd>Enter</kbd>
                </span>
              </li>
              <li>
                <span>Non-interrupting side question</span>
                <kbd>/btw &lt;question&gt;</kbd>
              </li>
              <li>
                <span>Close active modal / menu</span>
                <kbd>Esc</kbd>
              </li>
            </ul>
          </div>
        </div>
      ) : null}
    </div>
  );
};
