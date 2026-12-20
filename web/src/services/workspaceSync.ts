/**
 * Workspace sync coordinator.
 *
 * Bridges the dashboard's `nexus_aw_*` localStorage state to the backend's
 * durable, tenant/user-scoped `/api/dashboard/state` document:
 *
 * - On mount the coordinator hydrates every stored section from the server,
 *   writes it back to localStorage and dispatches a hydration event so mounted
 *   `useStoredState` hooks update in place.
 * - Local edits are debounced into partial `PUT /api/dashboard/state` calls.
 *   The first observation of a key is treated as its baseline, so initial seed
 *   values and hydrated echoes are never written back to the server.
 * - When the API client does not expose the dashboard state methods (mocked
 *   test harnesses, older builds), the coordinator stays in `local` mode and
 *   never touches the network or throws.
 */

import { useEffect, useState } from 'react';
import { api, type DashboardStateResponse } from './api';
import { STORAGE_KEYS } from '../pages/workspace/workspaceData';

export type WorkspaceSyncStatus = 'local' | 'hydrating' | 'syncing' | 'synced' | 'error';

export const THEME_STORAGE_KEY = 'nexus_theme';
export const SIDEBAR_STORAGE_KEY = 'nexus_aw_sidebar_collapsed';
export const SELECTED_CONVERSATION_KEY = 'nexus_aw_selected_conversation';
export const WORKSPACE_HYDRATE_EVENT = 'nexus:workspace-hydrated';

/** Maps localStorage keys to the backend's whitelisted section names. */
export const STORAGE_KEY_TO_SECTION: Record<string, string> = {
  [STORAGE_KEYS.view]: 'view',
  [STORAGE_KEYS.conversations]: 'conversations',
  [STORAGE_KEYS.model]: 'model',
  [STORAGE_KEYS.agents]: 'agents',
  [STORAGE_KEYS.tasks]: 'tasks',
  [STORAGE_KEYS.findings]: 'findings',
  [STORAGE_KEYS.toolExecutions]: 'toolExecutions',
  [STORAGE_KEYS.assets]: 'assets',
  [STORAGE_KEYS.syncTargets]: 'syncTargets',
  [STORAGE_KEYS.syncJobs]: 'syncJobs',
  [STORAGE_KEYS.syncAutoVerify]: 'syncAutoVerify',
  [STORAGE_KEYS.syncInterval]: 'syncInterval',
  [STORAGE_KEYS.mcpServers]: 'mcpServers',
  [STORAGE_KEYS.skills]: 'skills',
  [STORAGE_KEYS.tools]: 'tools',
  [STORAGE_KEYS.notifications]: 'notifications',
  [STORAGE_KEYS.notificationPrefs]: 'notificationPrefs',
  [STORAGE_KEYS.rulesEnabled]: 'rulesEnabled',
  [STORAGE_KEYS.interceptionRules]: 'interceptionRules',
  [STORAGE_KEYS.assetPolicies]: 'assetPolicies',
  [STORAGE_KEYS.quarantine]: 'quarantine',
  [STORAGE_KEYS.approvals]: 'approvals',
  [STORAGE_KEYS.llmProviders]: 'llmProviders',
  [STORAGE_KEYS.llmSettings]: 'llmSettings',
  [STORAGE_KEYS.systemSettings]: 'systemSettings',
  [THEME_STORAGE_KEY]: 'theme',
  [SIDEBAR_STORAGE_KEY]: 'sidebarCollapsed',
  [SELECTED_CONVERSATION_KEY]: 'selectedConversationId',
};

export const SECTION_TO_STORAGE_KEY: Record<string, string> = Object.fromEntries(
  Object.entries(STORAGE_KEY_TO_SECTION).map(([storageKey, section]) => [section, storageKey]),
);

const SYNC_DEBOUNCE_MS = 450;

interface DashboardSyncApi {
  getDashboardState?: () => Promise<DashboardStateResponse>;
  putDashboardState?: (sections: Record<string, unknown>) => Promise<unknown>;
}

function getSyncApi(): DashboardSyncApi | null {
  const client = api as unknown as DashboardSyncApi;
  if (typeof client.getDashboardState !== 'function') return null;
  if (typeof client.putDashboardState !== 'function') return null;
  return client;
}

let status: WorkspaceSyncStatus = 'local';
const statusListeners = new Set<(status: WorkspaceSyncStatus) => void>();
const lastKnownRaw = new Map<string, string>();
const hydrationSnapshot = new Map<string, string>();
const pendingSections = new Map<string, unknown>();
let debounceTimer: ReturnType<typeof setTimeout> | null = null;
let consumers = 0;
let generation = 0;
let flushing = false;

export function getWorkspaceSyncStatus(): WorkspaceSyncStatus {
  return status;
}

function setStatus(next: WorkspaceSyncStatus): void {
  if (status === next) return;
  status = next;
  for (const listener of statusListeners) {
    try {
      listener(status);
    } catch {
      /* listener errors must not break syncing */
    }
  }
}

export function subscribeWorkspaceSyncStatus(
  listener: (status: WorkspaceSyncStatus) => void,
): () => void {
  statusListeners.add(listener);
  return () => {
    statusListeners.delete(listener);
  };
}

/** Listen for server-hydrated values. Hydrated snapshots replay to late subscribers. */
export function subscribeWorkspaceHydration(
  handler: (key: string, raw: string | null) => void,
): () => void {
  if (typeof window === 'undefined') return () => undefined;
  const listener = (event: Event) => {
    const detail = (event as CustomEvent<{ key?: string; raw?: string | null }>).detail;
    if (!detail || typeof detail.key !== 'string') return;
    handler(detail.key, detail.raw ?? null);
  };
  window.addEventListener(WORKSPACE_HYDRATE_EVENT, listener);
  for (const [key, raw] of hydrationSnapshot) {
    try {
      handler(key, raw);
    } catch {
      /* ignore */
    }
  }
  return () => window.removeEventListener(WORKSPACE_HYDRATE_EVENT, listener);
}

/**
 * Apply a live-derived value to a localStorage key and notify mounted
 * `useStoredState` hooks. Live values are derived from backend runtime data,
 * not operator edits: the baseline is updated first so the echo from
 * `useStoredState` is never queued as a `PUT /api/dashboard/state` write.
 */
export function hydrateWorkspaceKey(key: string, value: unknown): void {
  if (typeof window === 'undefined') return;
  let raw: string;
  try {
    const serialized = JSON.stringify(value);
    if (serialized === undefined) return;
    raw = serialized;
  } catch {
    return;
  }
  lastKnownRaw.set(key, raw);
  hydrationSnapshot.set(key, raw);
  try {
    window.localStorage.setItem(key, raw);
  } catch {
    /* storage unavailable */
  }
  window.dispatchEvent(
    new CustomEvent(WORKSPACE_HYDRATE_EVENT, { detail: { key, raw } }),
  );
}

/** Forget cached baselines/pending writes (e.g. tests or operator switch). */
export function resetWorkspaceSync(): void {
  if (debounceTimer !== null) {
    clearTimeout(debounceTimer);
    debounceTimer = null;
  }
  pendingSections.clear();
  lastKnownRaw.clear();
  hydrationSnapshot.clear();
  flushing = false;
  status = 'local';
  for (const listener of statusListeners) listener(status);
}

function primeBaselines(): void {
  if (typeof window === 'undefined') return;
  for (const key of Object.keys(STORAGE_KEY_TO_SECTION)) {
    if (lastKnownRaw.has(key)) continue;
    try {
      const raw = window.localStorage.getItem(key);
      if (raw !== null) lastKnownRaw.set(key, raw);
    } catch {
      /* storage unavailable */
    }
  }
}

function applyHydratedSection(section: string, value: unknown): void {
  const key = SECTION_TO_STORAGE_KEY[section];
  if (!key || value === null || value === undefined) return;

  let raw: string;
  if (key === THEME_STORAGE_KEY) {
    if (value !== 'light' && value !== 'dark') return;
    raw = value;
  } else {
    try {
      const serialized = JSON.stringify(value);
      if (serialized === undefined) return;
      raw = serialized;
    } catch {
      return;
    }
  }

  lastKnownRaw.set(key, raw);
  hydrationSnapshot.set(key, raw);
  try {
    window.localStorage.setItem(key, raw);
  } catch {
    /* storage unavailable */
  }
  if (typeof window !== 'undefined') {
    window.dispatchEvent(
      new CustomEvent(WORKSPACE_HYDRATE_EVENT, { detail: { key, raw } }),
    );
  }
}

async function hydrateFromServer(
  client: DashboardSyncApi,
  myGeneration: number,
): Promise<void> {
  primeBaselines();
  if (myGeneration !== generation) return;
  setStatus('hydrating');
  try {
    const state = await client.getDashboardState?.();
    if (myGeneration !== generation) return;
    const sections =
      state?.sections && typeof state.sections === 'object' ? state.sections : {};
    for (const [section, value] of Object.entries(sections)) {
      applyHydratedSection(section, value);
    }
    setStatus('synced');
  } catch {
    if (myGeneration === generation) setStatus('error');
  }
}

function scheduleFlush(client: DashboardSyncApi): void {
  if (typeof window === 'undefined') return;
  if (debounceTimer !== null) clearTimeout(debounceTimer);
  debounceTimer = setTimeout(() => {
    debounceTimer = null;
    void flushPending(client);
  }, SYNC_DEBOUNCE_MS);
}

async function flushPending(client: DashboardSyncApi): Promise<void> {
  if (flushing || pendingSections.size === 0) return;
  const payload = Object.fromEntries(pendingSections);
  pendingSections.clear();
  flushing = true;
  setStatus('syncing');
  try {
    await client.putDashboardState?.(payload);
    if (pendingSections.size > 0) {
      setStatus('syncing');
      scheduleFlush(client);
    } else {
      setStatus('synced');
    }
  } catch {
    // Keep the failed change queued for the next edit; never retry in a loop.
    for (const [section, value] of Object.entries(payload)) {
      if (!pendingSections.has(section)) pendingSections.set(section, value);
    }
    setStatus('error');
  } finally {
    flushing = false;
  }
}

/**
 * Record a localStorage value changed by a workspace hook.
 *
 * The first value ever seen for a key is the baseline (local seed or hydrated
 * value) and is not uploaded. Later changes are queued for a debounced PUT.
 */
export function notifyWorkspaceStorageChange(key: string, raw: string): void {
  const section = STORAGE_KEY_TO_SECTION[key];
  if (!section) return;
  const previous = lastKnownRaw.get(key);
  if (previous === raw) return;
  lastKnownRaw.set(key, raw);
  if (previous === undefined) return;

  const client = getSyncApi();
  if (!client) return;
  let value: unknown;
  if (key === THEME_STORAGE_KEY) {
    if (raw !== 'light' && raw !== 'dark') return;
    value = raw;
  } else {
    try {
      value = JSON.parse(raw);
    } catch {
      return;
    }
  }
  pendingSections.set(section, value);
  scheduleFlush(client);
}

/**
 * Start (or join) the mounted sync session. Returns a release callback used by
 * the hook cleanup; when the last consumer unmounts, pending timers are cleared.
 */
export function acquireWorkspaceSync(): () => void {
  consumers += 1;
  const myGeneration = ++generation;
  const client = getSyncApi();
  if (client) {
    hydrationSnapshot.clear();
    void hydrateFromServer(client, myGeneration);
  } else {
    setStatus('local');
  }

  let released = false;
  return () => {
    if (released) return;
    released = true;
    consumers = Math.max(0, consumers - 1);
    if (consumers === 0) {
      generation += 1;
      if (debounceTimer !== null) {
        clearTimeout(debounceTimer);
        debounceTimer = null;
      }
      pendingSections.clear();
      hydrationSnapshot.clear();
    }
  };
}

export function useWorkspaceSyncStatus(): WorkspaceSyncStatus {
  const [current, setCurrent] = useState<WorkspaceSyncStatus>(getWorkspaceSyncStatus);
  useEffect(() => {
    setCurrent(getWorkspaceSyncStatus());
    return subscribeWorkspaceSyncStatus(setCurrent);
  }, []);
  return current;
}

export function useWorkspaceSync(): WorkspaceSyncStatus {
  useEffect(() => acquireWorkspaceSync(), []);
  return useWorkspaceSyncStatus();
}
