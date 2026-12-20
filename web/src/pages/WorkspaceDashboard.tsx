/**
 * Workspace dashboard shell.
 *
 * Full-screen NEXUS workspace with a collapsible sidebar, top bar, the
 * always-mounted conversation workspace (Dashboard + Chat), and every
 * Operations / System view. Theme is stored raw under `nexus_theme` so it
 * stays in sync with `main.tsx`; all other state is JSON under `nexus_aw_*`.
 */

import React, { useCallback, useEffect, useState } from 'react';
import {
  DEFAULT_SYSTEM_SETTINGS,
  STORAGE_KEYS,
  type SystemSettings,
  type ViewId,
} from './workspace/workspaceData';
import { ToastProvider, useStoredState } from './workspace/ViewPrimitives';
import {
  SIDEBAR_STORAGE_KEY,
  THEME_STORAGE_KEY,
  notifyWorkspaceStorageChange,
  subscribeWorkspaceHydration,
  useWorkspaceSync,
} from '../services/workspaceSync';
import { useWorkspaceLiveSync } from '../services/workspaceLive';
import {
  ALL_NAV_ITEMS,
  WorkspaceChrome,
  type ThemeMode,
  type ThemePreset,
} from './workspace/WorkspaceChrome';
import { ConversationWorkspace } from './workspace/ConversationWorkspace';
import {
  FindingsView,
  LlmRecordingView,
  LogsView,
  TasksView,
  ToolExecutionView,
  TrafficView,
} from './workspace/OperationsViews';
import {
  AssetSyncView,
  AssetsView,
  WorkspaceView,
} from './workspace/AssetViews';
import { AutonomyView } from './workspace/AutonomyViews';
import { IntelligenceView } from './workspace/IntelligenceView';
import { ArtexView } from './workspace/ArtexView';
import { DeveloperView } from './workspace/DeveloperView';
import {
  AgentView,
  ApprovalRecordsView,
  AssetInterceptionView,
  InterceptionRulesView,
  LlmView,
  McpView,
  NotificationsView,
  SkillView,
  SystemSettingsView,
  ToolsView,
} from './workspace/SystemViews';
import './workspace/workspace-dashboard.css';

function isViewId(value: unknown): value is ViewId {
  return (
    typeof value === 'string' && ALL_NAV_ITEMS.some((item) => item.id === value)
  );
}

const THEME_PRESET_STORAGE_KEY = 'nexus_theme_preset';
const VALID_THEME_PRESETS: ThemePreset[] = [
  'default',
  'neon',
  'tangerine',
  'brutalist',
  'soft-pop',
];

function readStoredThemePreset(): ThemePreset {
  if (typeof window === 'undefined') return 'default';
  try {
    const raw = window.localStorage.getItem(THEME_PRESET_STORAGE_KEY) as ThemePreset | null;
    return raw && VALID_THEME_PRESETS.includes(raw) ? raw : 'default';
  } catch {
    return 'default';
  }
}

function readStoredTheme(): ThemeMode {
  if (typeof window === 'undefined') return 'light';
  try {
    return window.localStorage.getItem(THEME_STORAGE_KEY) === 'dark'
      ? 'dark'
      : 'light';
  } catch {
    return 'light';
  }
}

function readSystemSettings(): SystemSettings {
  if (typeof window === 'undefined') return DEFAULT_SYSTEM_SETTINGS;
  try {
    const raw = window.localStorage.getItem(STORAGE_KEYS.systemSettings);
    if (raw) {
      const parsed = JSON.parse(raw) as Partial<SystemSettings> | null;
      if (parsed && typeof parsed === 'object') {
        return { ...DEFAULT_SYSTEM_SETTINGS, ...parsed };
      }
    }
  } catch {
    /* ignore corrupt or unavailable storage */
  }
  return DEFAULT_SYSTEM_SETTINGS;
}

function readRouteChatSession(): { isChatRoute: boolean; sessionId: string | null } {
  if (typeof window === 'undefined') return { isChatRoute: false, sessionId: null };
  const pathname = window.location.pathname || '/';
  if (pathname === '/chat' || pathname === '/chat/') {
    return { isChatRoute: true, sessionId: null };
  }
  const match = pathname.match(/^\/chat\/([^/?#]+)\/?$/);
  if (match && match[1]) {
    try {
      return { isChatRoute: true, sessionId: decodeURIComponent(match[1]) };
    } catch {
      return { isChatRoute: true, sessionId: match[1] };
    }
  }
  return { isChatRoute: false, sessionId: null };
}

function readInitialView(): ViewId {
  if (typeof window === 'undefined') return 'dashboard';
  if (readRouteChatSession().isChatRoute) return 'chat';
  try {
    const rawView = window.localStorage.getItem(STORAGE_KEYS.view);
    if (rawView !== null) {
      const parsed: unknown = JSON.parse(rawView);
      if (isViewId(parsed)) return parsed;
    }
    const settings = readSystemSettings();
    if (settings.landingView === 'chat') return 'chat';
    if (settings.landingView === 'dashboard') return 'dashboard';
  } catch {
    /* fall through to the default dashboard view */
  }
  return 'dashboard';
}

export const WorkspaceDashboard: React.FC = () => {
  useWorkspaceSync();
  useWorkspaceLiveSync();
  const [storedView, setStoredView] = useStoredState<ViewId>(
    STORAGE_KEYS.view,
    readInitialView,
  );
  const [collapsed, setCollapsed] = useStoredState<boolean>(
    SIDEBAR_STORAGE_KEY,
    false,
  );
  const [theme, setTheme] = useState<ThemeMode>(readStoredTheme);
  const [themePreset, setThemePreset] = useState<ThemePreset>(readStoredThemePreset);
  const [settings, setSettings] = useState<SystemSettings>(readSystemSettings);
  const [routeSessionId, setRouteSessionId] = useState<string | null>(
    () => readRouteChatSession().sessionId,
  );

  const activeView: ViewId = isViewId(storedView) ? storedView : 'dashboard';
  const isChatSurface = activeView === 'dashboard' || activeView === 'chat';

  /* Sync direct /chat/:sessionId deep-links and browser back/forward. */
  useEffect(() => {
    if (typeof window === 'undefined') return undefined;
    const syncFromLocation = () => {
      const route = readRouteChatSession();
      if (route.isChatRoute) {
        setStoredView('chat');
        setRouteSessionId(route.sessionId);
      } else {
        setRouteSessionId(null);
      }
    };
    syncFromLocation();
    window.addEventListener('popstate', syncFromLocation);
    return () => window.removeEventListener('popstate', syncFromLocation);
  }, [setStoredView]);

  const handleRouteSessionChange = useCallback(
    (sessionId: string | null) => {
      setRouteSessionId(sessionId);
      if (typeof window === 'undefined') return;
      const targetPath = sessionId ? `/chat/${encodeURIComponent(sessionId)}` : '/chat';
      const currentPath = window.location.pathname || '/';
      if (activeView === 'chat' && currentPath !== targetPath) {
        try {
          window.history.pushState({ sessionId }, '', targetPath);
        } catch {
          /* ignore history errors in constrained sandboxes */
        }
      } else if (activeView === 'dashboard' && sessionId && currentPath.startsWith('/chat/')) {
        try {
          window.history.replaceState({ sessionId }, '', targetPath);
        } catch {
          /* ignore */
        }
      }
    },
    [activeView],
  );

  /* Repair invalid persisted view ids (e.g. from an older dashboard build). */
  useEffect(() => {
    if (!isViewId(storedView)) setStoredView('dashboard');
  }, [storedView, setStoredView]);

  /* Keep the document-level theme and `nexus_theme` raw value in sync. */
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      /* storage unavailable */
    }
    notifyWorkspaceStorageChange(THEME_STORAGE_KEY, theme);
  }, [theme]);

  /* Keep ARTEX theme preset synced to document root. */
  useEffect(() => {
    if (themePreset === 'default') {
      delete document.documentElement.dataset.themePreset;
    } else {
      document.documentElement.dataset.themePreset = themePreset;
    }
    try {
      window.localStorage.setItem(THEME_PRESET_STORAGE_KEY, themePreset);
    } catch {
      /* storage unavailable */
    }
  }, [themePreset]);

  /* Apply server-hydrated theme and presentation settings in place. */
  useEffect(
    () =>
      subscribeWorkspaceHydration((key, raw) => {
        if (key === THEME_STORAGE_KEY && (raw === 'light' || raw === 'dark')) {
          setTheme(raw);
        } else if (key === STORAGE_KEYS.systemSettings) {
          setSettings(readSystemSettings());
        }
      }),
    [],
  );

  /* Scope dashboard page background/overflow while mounted. */
  useEffect(() => {
    document.body.classList.add('aw-dashboard-body');
    return () => {
      document.body.classList.remove('aw-dashboard-body');
    };
  }, []);

  /* Re-read presentation settings when navigating back from settings. */
  useEffect(() => {
    setSettings(readSystemSettings());
  }, [activeView]);

  useEffect(() => {
    const refresh = () => setSettings(readSystemSettings());
    window.addEventListener('storage', refresh);
    window.addEventListener('focus', refresh);
    return () => {
      window.removeEventListener('storage', refresh);
      window.removeEventListener('focus', refresh);
    };
  }, []);

  const navigate = useCallback(
    (view: ViewId) => {
      setStoredView(view);
      if (typeof window === 'undefined') return;
      const currentPath = window.location.pathname || '/';
      if (view === 'chat') {
        const nextPath = routeSessionId
          ? `/chat/${encodeURIComponent(routeSessionId)}`
          : '/chat';
        if (currentPath !== nextPath) {
          try {
            window.history.pushState({ view, sessionId: routeSessionId }, '', nextPath);
          } catch {
            /* ignore */
          }
        }
      } else if (currentPath.startsWith('/chat')) {
        try {
          window.history.pushState({ view }, '', '/');
        } catch {
          /* ignore */
        }
      }
    },
    [routeSessionId, setStoredView],
  );

  const toggleTheme = useCallback(() => {
    setTheme((prev) => (prev === 'dark' ? 'light' : 'dark'));
  }, []);

  const toggleCollapsed = useCallback(() => {
    setCollapsed((prev) => !prev);
  }, [setCollapsed]);

  const renderActiveView = () => {
    switch (activeView) {
      case 'tasks':
        return <TasksView />;
      case 'findings':
        return <FindingsView />;
      case 'traffic':
        return <TrafficView />;
      case 'tool-execution':
        return <ToolExecutionView />;
      case 'llm-recording':
        return <LlmRecordingView />;
      case 'assets':
        return <AssetsView />;
      case 'asset-sync':
        return <AssetSyncView />;
      case 'workspace':
        return <WorkspaceView onOpenSettings={() => navigate('system-settings')} />;
      case 'autonomy':
        return <AutonomyView />;
      case 'intelligence':
        return <IntelligenceView />;
      case 'artex':
        return <ArtexView />;
      case 'developer':
        return <DeveloperView />;
      case 'llm':
        return <LlmView />;
      case 'agent':
        return <AgentView />;
      case 'mcp':
        return <McpView />;
      case 'skill':
        return <SkillView />;
      case 'tools':
        return <ToolsView />;
      case 'notifications':
        return <NotificationsView />;
      case 'interception-rules':
        return <InterceptionRulesView />;
      case 'asset-interception':
        return <AssetInterceptionView />;
      case 'approval-records':
        return <ApprovalRecordsView />;
      case 'logs':
        return <LogsView />;
      case 'system-settings':
        return <SystemSettingsView />;
      default:
        return null;
    }
  };

  return (
    <ToastProvider>
      <WorkspaceChrome
        activeView={activeView}
        onNavigate={navigate}
        theme={theme}
        onToggleTheme={toggleTheme}
        themePreset={themePreset}
        onChangeThemePreset={setThemePreset}
        collapsed={Boolean(collapsed)}
        onToggleCollapsed={toggleCollapsed}
      >
        <div
          className="aw-surface-scope"
          data-density={settings.density === 'compact' ? 'compact' : 'comfortable'}
          data-reduce-motion={settings.reduceMotion ? 'true' : 'false'}
        >
          <div
            className={`aw-chat-surface${isChatSurface ? '' : ' is-hidden'}`}
            aria-hidden={isChatSurface ? undefined : true}
          >
            <ConversationWorkspace
              routeSessionId={routeSessionId}
              onRouteSessionChange={handleRouteSessionChange}
            />
          </div>
          {!isChatSurface ? (
            <div className="aw-view-surface">{renderActiveView()}</div>
          ) : null}
        </div>
      </WorkspaceChrome>
    </ToastProvider>
  );
};

export default WorkspaceDashboard;
