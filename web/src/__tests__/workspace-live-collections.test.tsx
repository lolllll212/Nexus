// @vitest-environment jsdom
/**
 * Live workspace collections tests.
 *
 * Verifies that the seed-heavy workspace views (Tasks, Findings, Traffic,
 * Tool Execution, LLM Recording, Logs, Approval Records, Notifications) are
 * hydrated from `GET /api/dashboard/workspace`, keep their seed fallback when
 * the endpoint is unavailable or fails, never upload derived values back as
 * operator state, and leave operator edits intact.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import React, { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';

import { WorkspaceDashboard } from '../pages/WorkspaceDashboard';
import { api } from '../services/api';
import {
  hydrateWorkspaceLive,
  LOGS_LIVE_STORAGE_KEY,
  TRAFFIC_LIVE_STORAGE_KEY,
} from '../services/workspaceLive';
import { resetWorkspaceSync } from '../services/workspaceSync';

const apiMocks = vi.hoisted(() => ({
  getHealth: vi.fn(),
  getProjects: vi.fn(),
  getDashboardState: vi.fn(),
  putDashboardState: vi.fn(),
  getDashboardWorkspace: vi.fn(),
}));

vi.mock('../services/api', () => ({
  api: {
    getHealth: apiMocks.getHealth,
    getProjects: apiMocks.getProjects,
    getDashboardState: apiMocks.getDashboardState,
    putDashboardState: apiMocks.putDashboardState,
    getDashboardWorkspace: apiMocks.getDashboardWorkspace,
  },
}));

const ACT_ENV = 'IS_REACT_ACT_ENVIRONMENT';
const NOW = '2026-01-05T12:00:00.000Z';

const LIVE_PAYLOAD = {
  generated_at: NOW,
  identity: { user_id: 'u1', tenant_id: 't1', role: 'admin', display_name: 'Ada' },
  tasks: [
    {
      id: 'plan-live-99',
      title: 'Live plan task from planning board',
      description: 'Step 1/2: Ship the live collections endpoint',
      agentId: 'ops',
      priority: 'high',
      status: 'in_progress',
      updatedAt: NOW,
      tags: ['plan', 'xenom'],
    },
  ],
  findings: [
    {
      id: 'find-live-99',
      title: 'Live finding: shell bypass',
      description: 'Derived from an agent memory report.',
      severity: 'high',
      status: 'open',
      agentId: 'research',
      target: 'src/nexus/x.py',
      createdAt: NOW,
      evidence: ['memory chunk live-1'],
    },
  ],
  traffic: {
    series: Object.fromEntries(
      ['1h', '6h', '24h', '7d'].map((range) => [
        range,
        Array.from({ length: 12 }, (_, index) => ({
          label: `${index}`,
          requests: index === 11 ? 7 : 0,
          blocked: index === 11 ? 1 : 0,
        })),
      ]),
    ),
    summaries: Object.fromEntries(
      ['1h', '6h', '24h', '7d'].map((range) => [
        range,
        { requests: 7, blocked: 1, errorRate: 0, avgLatencyMs: 0 },
      ]),
    ),
  },
  tool_executions: [
    {
      id: 'ex-live-1',
      tool: 'live_search_tool',
      category: 'Web',
      agentId: 'main',
      status: 'success',
      startedAt: NOW,
      args: '{}',
      output: 'live tool output',
    },
  ],
  llm_recordings: [
    {
      id: 'rec-live-1',
      model: 'live-model-alpha',
      agentId: 'main',
      startedAt: NOW,
      promptTokens: 12,
      completionTokens: 34,
      latencyMs: 0,
      status: 'completed',
      temperature: 0.2,
      maxTokens: 2048,
      finishReason: 'stop',
      systemPrompt: '',
      userPrompt: 'live prompt text',
      response: 'live response text',
    },
  ],
  logs: [
    {
      id: 'log-live-1',
      timestamp: NOW,
      level: 'info',
      source: 'agent-runtime',
      message: 'Live log entry from agent memory',
      meta: '{}',
    },
  ],
  approvals: [
    {
      id: 'apr-live-1',
      action: 'live.shell.exec',
      agentId: 'main',
      risk: 'high',
      status: 'pending',
      requestedAt: NOW,
      reason: 'Live approval reason',
      args: '{}',
      conversationTitle: 'Live',
    },
  ],
  notifications: [
    {
      id: 'ntf-live-1',
      title: 'Live notification title',
      body: 'Derived from live findings',
      tone: 'warning',
      source: 'findings',
      read: false,
      createdAt: NOW,
    },
  ],
};

const SAMPLE_PROJECTS = [
  {
    id: 'proj-1',
    name: 'demo-workspace',
    description: 'Demo project used by the dashboard test.',
    visibility: 'private',
    owner_id: 'user-1',
    tenant_id: 'tenant-1',
    created_at: NOW,
    updated_at: NOW,
    file_count: 12,
    conversation_count: 3,
    member_count: 2,
  },
];

function norm(value: string | null | undefined): string {
  return (value ?? '').replace(/\s+/g, ' ').trim();
}

function text(el: Element | null | undefined): string {
  return norm(el?.textContent);
}

function q<T extends Element = HTMLElement>(selector: string, scope: ParentNode = document): T {
  const el = scope.querySelector<T>(selector);
  if (!el) throw new Error(`Missing element for selector: ${selector}`);
  return el;
}

function qa<T extends Element = HTMLElement>(selector: string, scope: ParentNode = document): T[] {
  return Array.from(scope.querySelectorAll<T>(selector));
}

function findButton(label: string, scope: ParentNode = document): HTMLButtonElement {
  const found = qa<HTMLButtonElement>('button', scope).find(
    (button) =>
      text(button) === label ||
      button.getAttribute('aria-label') === label ||
      button.getAttribute('title') === label,
  );
  if (!found) throw new Error(`Button not found: ${label}`);
  return found;
}

function createMemoryStorage(): Storage {
  const store = new Map<string, string>();
  return {
    get length() {
      return store.size;
    },
    clear() {
      store.clear();
    },
    getItem(key: string) {
      return store.has(key) ? (store.get(key) as string) : null;
    },
    key(index: number) {
      return Array.from(store.keys())[index] ?? null;
    },
    removeItem(key: string) {
      store.delete(key);
    },
    setItem(key: string, value: string) {
      store.set(String(key), String(value));
    },
  } as Storage;
}

let root: Root | null = null;
let container: HTMLDivElement | null = null;

async function mountDashboard(): Promise<void> {
  if (!container) {
    container = document.createElement('div');
    document.body.appendChild(container);
  }
  if (!root) root = createRoot(container);
  await act(async () => {
    root?.render(React.createElement(WorkspaceDashboard));
  });
}

async function unmountDashboard(): Promise<void> {
  if (root) {
    const current = root;
    await act(async () => {
      current.unmount();
    });
    root = null;
  }
}

async function clickAct(el: Element): Promise<void> {
  await act(async () => {
    (el as HTMLElement).click();
  });
}

async function flushAsync(): Promise<void> {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

async function openView(label: string): Promise<HTMLElement> {
  const nav = q('.aw-nav');
  await clickAct(findButton(label, nav));
  await flushAsync();
  return q<HTMLElement>('.aw-view');
}

beforeEach(() => {
  (globalThis as Record<string, unknown>)[ACT_ENV] = true;
  const storage = createMemoryStorage();
  Object.defineProperty(window, 'localStorage', { configurable: true, value: storage });
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: storage });
  window.localStorage.clear();
  document.body.innerHTML = '';
  resetWorkspaceSync();

  apiMocks.getHealth.mockReset();
  apiMocks.getProjects.mockReset();
  apiMocks.getDashboardState.mockReset();
  apiMocks.putDashboardState.mockReset();
  apiMocks.getDashboardWorkspace.mockReset();

  apiMocks.getHealth.mockResolvedValue({ status: 'ok', tools_loaded: 14 });
  apiMocks.getProjects.mockResolvedValue({ projects: SAMPLE_PROJECTS });
  apiMocks.getDashboardState.mockResolvedValue({
    sections: {},
    updated_at: null,
    tenant_id: 't1',
    user_id: 'u1',
  });
  apiMocks.putDashboardState.mockResolvedValue({
    sections: {},
    updated_at: NOW,
    tenant_id: 't1',
    user_id: 'u1',
  });
  apiMocks.getDashboardWorkspace.mockResolvedValue(LIVE_PAYLOAD);
});

afterEach(async () => {
  await unmountDashboard();
  container?.remove();
  container = null;
  document.body.innerHTML = '';
  window.localStorage.clear();
  resetWorkspaceSync();
  vi.restoreAllMocks();
  delete (globalThis as Record<string, unknown>)[ACT_ENV];
});

describe('live workspace collections', () => {
  it('hydrates the seed-heavy views with live backend collections', async () => {
    await mountDashboard();
    await flushAsync();

    const tasksView = await openView('Tasks');
    expect(text(tasksView)).toContain('Live plan task from planning board');
    expect(text(tasksView)).not.toContain('Add interception rule for shell batch mode');

    const findingsView = await openView('Findings');
    expect(text(findingsView)).toContain('Live finding: shell bypass');
    expect(text(findingsView)).not.toContain('Shell batch mode bypasses approval gate');

    const trafficView = await openView('Traffic');
    expect(text(trafficView)).toContain('derived from recorded workspace activity');
    expect(text(trafficView)).not.toContain('deterministic samples');

    const toolView = await openView('Tool Execution');
    expect(text(toolView)).toContain('live_search_tool');

    const recordingView = await openView('LLM Recording');
    expect(text(recordingView)).toContain('live-model-alpha');

    const logsView = await openView('Logs');
    expect(text(logsView)).toContain('Live log entry from agent memory');

    const approvalsView = await openView('Approval Records');
    expect(text(approvalsView)).toContain('live.shell.exec');

    const notificationsView = await openView('Notifications');
    expect(text(notificationsView)).toContain('Live notification title');

    // Live-derived values are never uploaded back as operator state.
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 600));
    });
    const uploadedSections = apiMocks.putDashboardState.mock.calls.flatMap(
      ([payload]) => Object.keys((payload ?? {}) as Record<string, unknown>),
    );
    for (const section of [
      'tasks',
      'findings',
      'toolExecutions',
      'approvals',
      'notifications',
    ]) {
      expect(uploadedSections).not.toContain(section);
    }
  });

  it('keeps the local seed fallback when the live endpoint fails', async () => {
    apiMocks.getDashboardWorkspace.mockRejectedValue(new Error('offline'));
    await mountDashboard();
    await flushAsync();

    const tasksView = await openView('Tasks');
    expect(text(tasksView)).toContain('Add interception rule for shell batch mode');
    expect(text(tasksView)).not.toContain('Live plan task from planning board');

    const logsView = await openView('Logs');
    expect(text(logsView)).not.toContain('Live log entry from agent memory');
    expect(window.localStorage.getItem(TRAFFIC_LIVE_STORAGE_KEY)).toBeNull();
    expect(window.localStorage.getItem(LOGS_LIVE_STORAGE_KEY)).toBeNull();
  });

  it('preserves operator-edited collections across live refreshes', async () => {
    const custom = [
      {
        id: 'task-custom',
        title: 'Operator edited task',
        description: 'Kept locally',
        agentId: 'main',
        priority: 'medium',
        status: 'queued',
        updatedAt: NOW,
        tags: [],
      },
    ];
    window.localStorage.setItem('nexus_aw_tasks_v1', JSON.stringify(custom));

    const applied = await hydrateWorkspaceLive();

    expect(applied).toBe(true);
    expect(JSON.parse(window.localStorage.getItem('nexus_aw_tasks_v1') ?? 'null')).toEqual(custom);
    // Untouched collections still hydrate.
    expect(
      JSON.parse(window.localStorage.getItem('nexus_aw_findings_v1') ?? 'null')[0].id,
    ).toBe('find-live-99');
  });

  it('is a silent no-op when the API client lacks the endpoint', async () => {
    const client = api as unknown as Record<string, unknown>;
    const original = client.getDashboardWorkspace;
    // Simulate an older client/mocked test harness without the method.
    delete client.getDashboardWorkspace;
    try {
      const applied = await hydrateWorkspaceLive();
      expect(applied).toBe(false);
      expect(window.localStorage.getItem(TRAFFIC_LIVE_STORAGE_KEY)).toBeNull();
    } finally {
      client.getDashboardWorkspace = original;
    }
  });
});
