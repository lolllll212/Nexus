// @vitest-environment jsdom
/**
 * Dream & Self-Heal workspace view tests.
 *
 * Mounts the real `AutonomyView` against a mocked API client, verifying:
 * - live rendering of dream schedule/history, self-heal policy/history, and the
 *   tool-health snapshot from `GET /api/dashboard/autonomy`
 * - "Run dream now" / "Run self-heal" call the admin triggers, toast the result,
 *   and refresh the snapshot
 * - feature detection: a client without the autonomy methods renders the
 *   offline guidance state without throwing
 * - error handling: a rejected fetch shows the error banner and retry recovers
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import React, { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';

import { AutonomyView } from '../pages/workspace/AutonomyViews';
import { ToastProvider } from '../pages/workspace/ViewPrimitives';

const apiMocks = vi.hoisted(() => ({
  getDashboardAutonomy: vi.fn(),
  triggerDream: vi.fn(),
  triggerSelfHeal: vi.fn(),
}));

vi.mock('../services/api', () => ({ api: apiMocks }));

const ACT_ENV = 'IS_REACT_ACT_ENVIRONMENT';
const NOW = '2026-01-06T12:00:00.000Z';

const SAMPLE_AUTONOMY = {
  generated_at: NOW,
  identity: { user_id: 'u1', tenant_id: 't1', role: 'admin', display_name: 'Ada' },
  dream: {
    schedule: {
      enabled: true,
      interval: 'daily',
      hour_utc: 3,
      next_dream_at: '2026-01-07T03:00:00+00:00',
    },
    last_run: {
      session_id: 'dream-live-1',
      tenant_id: 't1',
      duration_seconds: 4.2,
      recall_probes: 3,
      recall_delta: 0.25,
      status: 'completed',
      started_at: '2026-01-06T03:00:00+00:00',
      compression: {
        episodes_processed: 4,
        semantic_fragments_created: 5,
        raw_transcripts_stored: 1,
      },
      pruning: { vectors_pruned: 2, synapses_pruned: 3 },
      simulation: { problems_identified: 1, verified_solutions: 1, solutions_verified: [{}] },
      consolidation: { clusters_identified: [{}], clusters: 1 },
      summary: '5 semantic facts, 2 vectors / 3 synapses pruned, 1 verified solutions, 1 core clusters',
    },
    history: [
      {
        session_id: 'dream-live-1',
        tenant_id: 't1',
        duration_seconds: 4.2,
        recall_probes: 3,
        recall_delta: 0.25,
        status: 'completed',
        started_at: '2026-01-06T03:00:00+00:00',
        summary: '5 semantic facts, 2 vectors / 3 synapses pruned, 1 verified solutions, 1 core clusters',
      },
    ],
    total_runs: 4,
    latest_recall_delta: 0.25,
  },
  self_heal: {
    action: 'tool_selfheal',
    failure_threshold: 0.4,
    tenant_id: 't1',
    last_run: {
      run_id: 'heal-live-1',
      status: 'ok',
      message: 'Self-healing checked 2 tool(s): 1 regenerated, 0 blocked, 0 failed',
      checked: 2,
      regenerated: ['tool-2'],
      healthy: [],
      blocked: [],
      failed: [],
      started_at: '2026-01-06T03:05:00+00:00',
      diagnostics: [
        {
          tool_id: 'tool-1',
          name: 'flaky_tool',
          outcome: 'regenerated',
          replacement_id: 'tool-2',
        },
      ],
    },
    history: [
      {
        run_id: 'heal-live-1',
        status: 'ok',
        message: 'Self-healing checked 2 tool(s): 1 regenerated, 0 blocked, 0 failed',
        checked: 2,
        regenerated: ['tool-2'],
        healthy: [],
        blocked: [],
        failed: [],
        started_at: '2026-01-06T03:05:00+00:00',
      },
    ],
    total_runs: 2,
    tools_checked: 2,
    degraded_tools: 1,
    tools: [
      {
        id: 'tool-builtin',
        name: 'web_search',
        description: 'Built-in search',
        status: 'ready',
        is_self_generated: false,
        use_count: 12,
        success_rate: 1,
        healthy: true,
      },
      {
        id: 'tool-flaky',
        name: 'flaky_tool',
        description: 'Generated parser',
        status: 'ready',
        is_self_generated: true,
        use_count: 10,
        success_rate: 0.1,
        healthy: false,
      },
    ],
  },
};

const TRIGGER_DREAM_RESULT = {
  triggered: true,
  session_id: 'dream-live-2',
  next_dream_at: '2026-01-08T03:00:00+00:00',
  tenant_id: 't1',
  duration_seconds: 0,
  recall_probes: 0,
  recall_delta: null,
  status: 'completed',
};

const TRIGGER_HEAL_RESULT = {
  status: 'ok',
  message: 'Self-healing checked 2 tool(s): 0 regenerated, 0 blocked, 0 failed',
  run_id: 'heal-live-2',
  checked: 2,
  regenerated: [],
  healthy: ['tool-1', 'tool-2'],
  blocked: [],
  failed: [],
};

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

let root: Root | null = null;
let container: HTMLDivElement | null = null;

async function mountView(): Promise<void> {
  if (!container) {
    container = document.createElement('div');
    document.body.appendChild(container);
  }
  if (!root) root = createRoot(container);
  await act(async () => {
    root?.render(
      React.createElement(ToastProvider, null, React.createElement(AutonomyView)),
    );
  });
}

async function unmountView(): Promise<void> {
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

function toastTexts(): string[] {
  return qa('.aw-toasts .aw-toast').map((toast) => text(toast));
}

beforeEach(() => {
  (globalThis as Record<string, unknown>)[ACT_ENV] = true;
  document.body.innerHTML = '';

  apiMocks.getDashboardAutonomy.mockReset();
  apiMocks.triggerDream.mockReset();
  apiMocks.triggerSelfHeal.mockReset();

  apiMocks.getDashboardAutonomy.mockResolvedValue(SAMPLE_AUTONOMY);
  apiMocks.triggerDream.mockResolvedValue(TRIGGER_DREAM_RESULT);
  apiMocks.triggerSelfHeal.mockResolvedValue(TRIGGER_HEAL_RESULT);
});

afterEach(async () => {
  await unmountView();
  container?.remove();
  container = null;
  document.body.innerHTML = '';
  vi.restoreAllMocks();
  delete (globalThis as Record<string, unknown>)[ACT_ENV];
});

describe('AutonomyView', () => {
  it('renders live dream schedule, self-heal policy, tool health, and histories', async () => {
    await mountView();
    await flushAsync();

    expect(text(q('.aw-view h1'))).toBe('Dream & Self-Heal');
    expect(apiMocks.getDashboardAutonomy).toHaveBeenCalledTimes(1);

    const view = text(q('.aw-view'));
    expect(view).toContain('Dream schedule');
    expect(view).toContain('Self-heal policy');
    expect(view).toContain('Tool health');
    expect(view).toContain('Dream history');
    expect(view).toContain('Self-heal history');

    // Stats: 4 total dream runs, +25.0% recall delta, 2 tools, 1 degraded.
    const stats = qa('.aw-stat-card').map((card) => text(card)).join(' | ');
    expect(stats).toContain('Dream runs');
    expect(stats).toContain('4');
    expect(stats).toContain('+25.0%');
    expect(stats).toContain('Tools checked');
    expect(stats).toContain('Degraded tools');
    expect(stats).toContain('1');

    expect(view).toContain('dream-live-1');
    expect(view).toContain('heal-live-1');
    expect(view).toContain('5 semantic facts, 2 vectors / 3 synapses pruned');
    expect(view).toContain('flaky_tool');
    expect(view).toContain('web_search');
    expect(view).toContain('Needs heal');
    expect(view).toContain('Self-generated');
    expect(view).toContain('Self-healing checked 2 tool(s)');
    expect(view).toContain('Self-heal history');
    expect(view).toContain('1 degraded');
    expect(document.querySelector('.aw-banner')).toBeNull();
  });

  it('runs a dream cycle and a self-heal pass, toasting and refreshing the snapshot', async () => {
    await mountView();
    await flushAsync();
    expect(apiMocks.getDashboardAutonomy).toHaveBeenCalledTimes(1);

    await clickAct(findButton('Run dream now'));
    await flushAsync();

    expect(apiMocks.triggerDream).toHaveBeenCalledTimes(1);
    expect(apiMocks.getDashboardAutonomy).toHaveBeenCalledTimes(2);
    expect(toastTexts().some((toast) => toast.includes('Dream cycle dream-live-2 finished'))).toBe(
      true,
    );

    await clickAct(findButton('Run self-heal'));
    await flushAsync();

    expect(apiMocks.triggerSelfHeal).toHaveBeenCalledTimes(1);
    expect(apiMocks.getDashboardAutonomy).toHaveBeenCalledTimes(3);
    expect(
      toastTexts().some((toast) =>
        toast.includes('Self-healing checked 2 tool(s): 0 regenerated'),
      ),
    ).toBe(true);
  });

  it('shows an error toast when a trigger fails and keeps the view usable', async () => {
    apiMocks.triggerSelfHeal.mockRejectedValueOnce({ detail: 'autonomy budget exhausted' });
    await mountView();
    await flushAsync();

    await clickAct(findButton('Run self-heal'));
    await flushAsync();

    expect(toastTexts().some((toast) => toast.includes('autonomy budget exhausted'))).toBe(true);
    expect(apiMocks.getDashboardAutonomy).toHaveBeenCalledTimes(1);
    expect(findButton('Run self-heal').disabled).toBe(false);
  });

  it('falls back to offline guidance when the autonomy API is not exposed', async () => {
    const surface = apiMocks as Record<string, unknown>;
    const saved = {
      getDashboardAutonomy: surface.getDashboardAutonomy,
      triggerDream: surface.triggerDream,
      triggerSelfHeal: surface.triggerSelfHeal,
    };
    delete surface.getDashboardAutonomy;
    delete surface.triggerDream;
    delete surface.triggerSelfHeal;

    try {
      await mountView();
      await flushAsync();

      expect(text(q('.aw-view h1'))).toBe('Dream & Self-Heal');
      const view = text(q('.aw-view'));
      expect(view).toContain('Autonomy API not connected');
      expect(view).toContain('Dream schedule');
      expect(view).toContain('Self-heal policy');
      expect(view).toContain('No dream cycles yet');
      expect(view).toContain('No self-heal passes yet');
      expect(q('.aw-view').querySelectorAll('.aw-card').length).toBeGreaterThan(0);

      // Trigger buttons degrade to a toast instead of throwing.
      await clickAct(findButton('Run dream now'));
      await flushAsync();
      expect(
        toastTexts().some((toast) => toast.includes('Dream trigger is unavailable')),
      ).toBe(true);
    } finally {
      Object.assign(surface, saved);
    }
  });

  it('shows an error banner when the snapshot fails and retries successfully', async () => {
    apiMocks.getDashboardAutonomy.mockRejectedValueOnce({ detail: 'backend down' });
    await mountView();
    await flushAsync();

    const banner = q('.aw-banner.is-error');
    expect(text(banner)).toContain('Live autonomy status unavailable');
    expect(text(banner)).toContain('backend down');
    expect(banner.getAttribute('role')).toBe('alert');

    apiMocks.getDashboardAutonomy.mockResolvedValueOnce(SAMPLE_AUTONOMY);
    await clickAct(findButton('Retry'));
    await flushAsync();

    expect(apiMocks.getDashboardAutonomy).toHaveBeenCalledTimes(2);
    expect(document.querySelector('.aw-banner.is-error')).toBeNull();
    expect(text(q('.aw-view'))).toContain('dream-live-1');
  });
});
