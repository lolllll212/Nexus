/**
 * Live workspace collections coordinator.
 *
 * Fetches `GET /api/dashboard/workspace` and hydrates the dashboard views
 * (Tasks, Findings, Traffic, Tool Execution, LLM Recording, Logs, Approvals,
 * Notifications) with real runtime data. Falls back silently to the local
 * seed datasets when the API client does not expose the endpoint (older builds,
 * mocked tests) or when the request fails / returns an empty collection.
 *
 * Live values are never uploaded back as operator state: hydration goes
 * through `hydrateWorkspaceKey`, which primes the sync baseline first. To keep
 * operator edits intact, a live collection is only applied while the stored
 * value still equals its seed or the last live snapshot we wrote.
 */

import { useEffect, useState } from 'react';
import { api, type DashboardWorkspaceCollections } from './api';
import { hydrateWorkspaceKey, subscribeWorkspaceHydration } from './workspaceSync';
import {
  SEED_APPROVALS,
  SEED_FINDINGS,
  SEED_LLM_RECORDINGS,
  SEED_LOGS,
  SEED_NOTIFICATIONS,
  SEED_TASKS,
  SEED_TOOL_EXECUTIONS,
  STORAGE_KEYS,
} from '../pages/workspace/workspaceData';

export const LLM_RECORDINGS_STORAGE_KEY = 'nexus_aw_llm_recordings_v1';
export const LOGS_LIVE_STORAGE_KEY = 'nexus_aw_logs_live_v1';
export const TRAFFIC_LIVE_STORAGE_KEY = 'nexus_aw_traffic_live_v1';

const LIVE_MARKER_KEY = 'nexus_aw_live_applied_v1';
const DEFAULT_POLL_MS = 30_000;

interface WorkspaceLiveApi {
  getDashboardWorkspace?: () => Promise<DashboardWorkspaceCollections>;
}

function readMarkers(): Record<string, string> {
  if (typeof window === 'undefined') return {};
  try {
    const raw = window.localStorage.getItem(LIVE_MARKER_KEY);
    if (!raw) return {};
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {};
    return parsed as Record<string, string>;
  } catch {
    return {};
  }
}

function writeMarkers(markers: Record<string, string>): void {
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.setItem(LIVE_MARKER_KEY, JSON.stringify(markers));
  } catch {
    /* storage unavailable */
  }
}

function readRaw(key: string): string | null {
  if (typeof window === 'undefined') return null;
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function isUntouched(key: string, seed: unknown): boolean {
  const raw = readRaw(key);
  if (raw === null) return true;
  const marker = readMarkers()[key];
  if (typeof marker === 'string' && marker === raw) return true;
  if (seed === undefined) return false;
  try {
    return raw === JSON.stringify(seed);
  } catch {
    return false;
  }
}

function applyLive(key: string, value: unknown, seed: unknown): boolean {
  if (!isUntouched(key, seed)) return false;
  let serialized: string;
  try {
    serialized = JSON.stringify(value);
  } catch {
    return false;
  }
  if (serialized === undefined) return false;
  hydrateWorkspaceKey(key, value);
  const markers = readMarkers();
  markers[key] = serialized;
  writeMarkers(markers);
  return true;
}

function applyLiveCollection(
  key: string,
  value: unknown,
  seed: unknown[],
): boolean {
  if (!Array.isArray(value) || value.length === 0) return false;
  return applyLive(key, value, seed);
}

function hasTrafficShape(value: unknown): value is DashboardWorkspaceCollections['traffic'] {
  if (!value || typeof value !== 'object') return false;
  const traffic = value as Partial<DashboardWorkspaceCollections['traffic']>;
  if (!traffic.series || typeof traffic.series !== 'object') return false;
  if (!traffic.summaries || typeof traffic.summaries !== 'object') return false;
  const ranges: Array<'1h' | '6h' | '24h' | '7d'> = ['1h', '6h', '24h', '7d'];
  return ranges.every(
    (range) =>
      Array.isArray(traffic.series?.[range]) &&
      traffic.series?.[range]?.length > 0 &&
      Boolean(traffic.summaries?.[range]),
  );
}

/**
 * Fetch live collections and hydrate any view that is still showing its seed
 * or a previous live snapshot. Returns true when at least one section changed.
 * Never throws.
 */
export async function hydrateWorkspaceLive(): Promise<boolean> {
  const client = api as unknown as WorkspaceLiveApi;
  if (typeof client.getDashboardWorkspace !== 'function') return false;
  let payload: DashboardWorkspaceCollections;
  try {
    payload = await client.getDashboardWorkspace();
  } catch {
    return false;
  }
  if (!payload || typeof payload !== 'object') return false;

  let applied = false;
  applied =
    applyLiveCollection(STORAGE_KEYS.tasks, payload.tasks, SEED_TASKS) || applied;
  applied =
    applyLiveCollection(STORAGE_KEYS.findings, payload.findings, SEED_FINDINGS) || applied;
  applied =
    applyLiveCollection(
      STORAGE_KEYS.toolExecutions,
      payload.tool_executions,
      SEED_TOOL_EXECUTIONS,
    ) || applied;
  applied =
    applyLiveCollection(
      LLM_RECORDINGS_STORAGE_KEY,
      payload.llm_recordings,
      SEED_LLM_RECORDINGS,
    ) || applied;
  applied =
    applyLiveCollection(
      LOGS_LIVE_STORAGE_KEY,
      payload.logs,
      SEED_LOGS as unknown[],
    ) || applied;
  applied =
    applyLiveCollection(
      STORAGE_KEYS.approvals,
      payload.approvals,
      SEED_APPROVALS,
    ) || applied;
  applied =
    applyLiveCollection(
      STORAGE_KEYS.notifications,
      payload.notifications,
      SEED_NOTIFICATIONS,
    ) || applied;
  if (hasTrafficShape(payload.traffic)) {
    applied = applyLive(TRAFFIC_LIVE_STORAGE_KEY, payload.traffic, undefined) || applied;
  }
  return applied;
}

function readLiveValue<T>(key: string, fallback: T): T {
  const raw = readRaw(key);
  if (raw === null) return fallback;
  try {
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

/**
 * Subscribe to live values stored under `key` (used by views that keep live
 * collections out of the durable dashboard state, e.g. logs and traffic).
 */
export function useWorkspaceLiveValue<T>(key: string, fallback: T): T {
  const [value, setValue] = useState<T>(() => readLiveValue(key, fallback));
  useEffect(
    () =>
      subscribeWorkspaceHydration((hydratedKey, raw) => {
        if (hydratedKey !== key) return;
        if (raw === null) {
          setValue(fallback);
          return;
        }
        try {
          setValue(JSON.parse(raw) as T);
        } catch {
          /* keep the last good value */
        }
      }),
    [key, fallback],
  );
  return value;
}

/**
 * Mount the live collections refresh loop (initial fetch + periodic poll).
 * Feature-detected: a no-op when the API client lacks `getDashboardWorkspace`.
 */
export function useWorkspaceLiveSync(pollMs: number = DEFAULT_POLL_MS): void {
  useEffect(() => {
    let cancelled = false;
    const run = () => {
      if (cancelled) return;
      void hydrateWorkspaceLive();
    };
    run();
    const timer = window.setInterval(run, pollMs);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [pollMs]);
}
