// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import React, { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';

import { ArtexView } from '../pages/workspace/ArtexView';
import { ConversationWorkspace } from '../pages/workspace/ConversationWorkspace';
import { WorkspaceDashboard } from '../pages/WorkspaceDashboard';
import { ToastProvider } from '../pages/workspace/ViewPrimitives';

const apiMocks = vi.hoisted(() => ({
  getHealth: vi.fn(),
  getProjects: vi.fn(),
  getArtexOverview: vi.fn(),
  getArtexLlmHealth: vi.fn(),
  resetArtexLlmBreaker: vi.fn(),
  resetAllArtexLlmBreakers: vi.fn(),
  getArtexExploration: vi.fn(),
  createArtexExplorationNode: vi.fn(),
  createArtexExplorationEdge: vi.fn(),
  getArtexLessons: vi.fn(),
  createArtexLesson: vi.fn(),
  updateArtexLessonStatus: vi.fn(),
  getArtexSkillGaps: vi.fn(),
  createArtexSkillGap: vi.fn(),
  updateArtexSkillGapStatus: vi.fn(),
  getArtexDreamerCandidates: vi.fn(),
  createArtexDreamerCandidate: vi.fn(),
  askArtexBtw: vi.fn(),
  getModelCatalog: vi.fn(),
  getConversations: vi.fn(),
  streamChatEvents: vi.fn(),
}));

vi.mock('../services/api', () => ({ api: apiMocks }));

const ACT_ENV = 'IS_REACT_ACT_ENVIRONMENT';

async function flush(): Promise<void> {
  for (let i = 0; i < 8; i += 1) {
    await Promise.resolve();
  }
}

function setNativeValue(el: HTMLInputElement | HTMLTextAreaElement, value: string): void {
  const proto =
    el instanceof HTMLTextAreaElement
      ? HTMLTextAreaElement.prototype
      : HTMLInputElement.prototype;
  const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
  setter?.call(el, value);
  el.dispatchEvent(new Event('input', { bubbles: true }));
}

function norm(value: string | null | undefined): string {
  return (value ?? '').replace(/\s+/g, ' ').trim();
}

describe('ARTEX Lab, response UI, /btw shortcut & theme presets', () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    (globalThis as Record<string, unknown>)[ACT_ENV] = true;
    const store = new Map<string, string>();
    Object.defineProperty(window, 'localStorage', {
      configurable: true,
      value: {
        getItem: (k: string) => store.get(k) ?? null,
        setItem: (k: string, v: string) => {
          store.set(k, String(v));
        },
        removeItem: (k: string) => {
          store.delete(k);
        },
        clear: () => {
          store.clear();
        },
        key: (i: number) => Array.from(store.keys())[i] ?? null,
        get length() {
          return store.size;
        },
      },
    });
    delete document.documentElement.dataset.themePreset;

    apiMocks.getHealth.mockResolvedValue({ status: 'ok' });
    apiMocks.getProjects.mockResolvedValue([]);
    apiMocks.getModelCatalog.mockResolvedValue({ models: [] });
    apiMocks.getConversations.mockResolvedValue([]);

    const healthSnap = {
      backoff_ladder_s: [60, 300, 1800],
      soft_trip_after: 3,
      total_models: 2,
      open_count: 1,
      degraded_count: 0,
      healthy_count: 1,
      generated_at: 1_700_000_000,
      models: [
        {
          model_id: 'nvidia/nemotron-3.5-lightning-30b-a3b',
          status: 'open',
          is_open: true,
          remaining_cooldown_s: 120,
          consecutive_failures: 3,
          trip_count: 2,
          hard_tripped: false,
          last_error: '503 Service Unavailable',
          last_status_code: 503,
          last_success_at: null,
          last_failure_at: 1_700_000_000,
          open_until: 1_700_000_120,
          total_requests: 5,
          total_successes: 2,
          total_failures: 3,
        },
      ],
    };

    apiMocks.getArtexOverview.mockResolvedValue({
      node_count: 2,
      edge_count: 1,
      lesson_counts: { total: 1, candidate: 1, adopted: 0, rejected: 0 },
      skill_gap_counts: { total: 1, open: 1, planned: 0, resolved: 0 },
      dreamer_candidate_count: 1,
      auto_skill_gap_count: 1,
      llm_health: { total_models: 2, open_count: 1, degraded_count: 0, healthy_count: 1 },
    });
    apiMocks.getArtexLlmHealth.mockResolvedValue(healthSnap);
    apiMocks.resetArtexLlmBreaker.mockResolvedValue({
      model_id: 'nvidia/nemotron-3.5-lightning-30b-a3b',
      reset: true,
      snapshot: { ...healthSnap, open_count: 0, models: [] },
    });
    apiMocks.getArtexExploration.mockResolvedValue({
      nodes: [
        {
          id: 'node_1',
          kind: 'goal',
          title: 'Stabilize LLM routing',
          detail: '',
          source: 'operator',
          task_id: null,
          confidence: 0.9,
          tags: [],
          created_at: '2026-01-01T00:00:00Z',
        },
        {
          id: 'node_2',
          kind: 'finding',
          title: '410 triggers hard trip',
          detail: '',
          source: 'operator',
          task_id: null,
          confidence: 0.95,
          tags: [],
          created_at: '2026-01-01T00:00:00Z',
        },
      ],
      edges: [
        {
          id: 'edge_1',
          from_id: 'node_1',
          to_id: 'node_2',
          kind: 'yields',
          rationale: '',
          created_at: '2026-01-01T00:00:00Z',
        },
      ],
      node_count: 2,
      edge_count: 1,
      counts_by_kind: { goal: 1, finding: 1 },
    });
    apiMocks.getArtexLessons.mockResolvedValue({
      count: 1,
      lessons: [
        {
          id: 'lesson_1',
          cue: 'tool fails with plan_gate',
          action: 'start bounded plan first',
          evidence: 'write_file rejected 3 times',
          status: 'candidate',
          source: 'operator',
          tags: ['plan-gate'],
          created_at: '2026-01-01T00:00:00Z',
          decided_at: null,
          decided_by: null,
          decision_note: '',
        },
      ],
    });
    apiMocks.updateArtexLessonStatus.mockResolvedValue({
      id: 'lesson_1',
      status: 'adopted',
      decided_by: 'user-1',
    });
    apiMocks.getArtexSkillGaps.mockResolvedValue({
      count: 1,
      manual_count: 0,
      auto_surfaced_count: 1,
      skill_gaps: [
        {
          id: 'auto_write_file',
          tool_name: 'write_file',
          symptom: '3 failure(s) (plan_gate)',
          evidence: 'No active plan covers path',
          severity: 'medium',
          status: 'open',
          occurrences: 3,
          source: 'tool_executor',
          suggested_fix: 'Begin bounded plan',
          created_at: '',
          updated_at: '',
        },
      ],
    });
    apiMocks.getArtexDreamerCandidates.mockResolvedValue({
      count: 1,
      candidates: [
        {
          id: 'dream_1',
          fact: 'Circuit breaker skips open models automatically',
          topic: 'llm_pool',
          confidence: 0.9,
          verbatim_quotes: ['503 Service Unavailable'],
          source_session: 'sess-1',
          created_at: '2026-01-01T00:00:00Z',
        },
      ],
    });
    apiMocks.askArtexBtw.mockResolvedValue({
      question: 'What is the cooldown?',
      answer: '1m -> 5m -> 30m exponential backoff.',
      model: 'auto',
      ephemeral: true,
    });

    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => {
      root.unmount();
    });
    container.remove();
    vi.clearAllMocks();
  });

  it('renders ARTEX Lab tabs, resets breakers, and adopts evidence-gated RSI lessons', async () => {
    await act(async () => {
      root.render(
        <ToastProvider>
          <ArtexView />
        </ToastProvider>,
      );
      await flush();
    });

    expect(norm(container.querySelector('h1')?.textContent)).toBe('ARTEX Lab');
    expect(container.textContent).toContain('nvidia/nemotron-3.5-lightning-30b-a3b');

    const resetBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      norm(b.textContent) === 'Reset breaker',
    );
    expect(resetBtn).toBeTruthy();
    await act(async () => {
      resetBtn!.click();
      await flush();
    });
    expect(apiMocks.resetArtexLlmBreaker).toHaveBeenCalledWith(
      'nvidia/nemotron-3.5-lightning-30b-a3b',
    );

    const switchTab = async (label: string) => {
      const btn = Array.from(container.querySelectorAll<HTMLButtonElement>('button[role="tab"]')).find((b) =>
        norm(b.textContent).includes(label),
      );
      expect(btn).toBeTruthy();
      await act(async () => {
        btn!.click();
        await flush();
      });
    };

    await switchTab('Exploration Graph');
    expect(container.querySelector('svg[aria-label="Exploration lineage graph"]')).toBeTruthy();

    await switchTab('RSI Lessons');
    expect(container.textContent).toContain('write_file rejected 3 times');
    const adoptBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      norm(b.textContent) === 'Adopt',
    );
    expect(adoptBtn).toBeTruthy();
    await act(async () => {
      adoptBtn!.click();
      await flush();
    });
    expect(apiMocks.updateArtexLessonStatus).toHaveBeenCalledWith(
      'lesson_1',
      'adopted',
      'Reviewed via ARTEX Lab (adopted)',
    );

    await switchTab('Skill Gaps');
    expect(container.textContent).toContain('write_file');
    expect(container.textContent).toContain('auto');

    await switchTab('Dreamer Candidates');
    expect(container.textContent).toContain('503 Service Unavailable');
  });

  it('routes /btw side questions through /api/artex/btw without mutating transcript and renders code-block headers', async () => {
    window.localStorage.setItem(
      'nexus_aw_conversations_v1',
      JSON.stringify([
        {
          id: 'conv-code',
          title: 'Code Demo',
          agentId: 'main',
          createdAt: '2026-01-01T00:00:00.000Z',
          updatedAt: '2026-01-01T00:00:00.000Z',
          messages: [
            {
              id: 'm1',
              role: 'assistant',
              agentId: 'main',
              createdAt: '2026-01-01T00:00:00.000Z',
              content: 'Example:\n\n```python\nprint("hello artex")\n```',
            },
          ],
        },
      ]),
    );
    window.localStorage.setItem('nexus_aw_selected_conversation', JSON.stringify('conv-code'));

    await act(async () => {
      root.render(
        <ToastProvider>
          <ConversationWorkspace />
        </ToastProvider>,
      );
      await flush();
    });

    expect(norm(container.querySelector('.aw-code-lang')?.textContent)).toBe('python');
    expect(container.querySelector('.aw-code-copy')).toBeTruthy();

    const composer = container.querySelector<HTMLTextAreaElement>('textarea.aw-composer-input');
    expect(composer).toBeTruthy();
    await act(async () => {
      setNativeValue(composer!, '/btw What is the cooldown?');
      composer!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
      await flush();
    });

    expect(apiMocks.askArtexBtw).toHaveBeenCalledTimes(1);
    expect(container.textContent).toContain('1m -> 5m -> 30m exponential backoff.');
    expect(container.querySelector('.aw-messages')?.textContent).not.toContain('/btw');
  });

  it('switches ARTEX theme presets via topbar menu and persists nexus_theme_preset', async () => {
    await act(async () => {
      root.render(<WorkspaceDashboard />);
      await flush();
    });

    const paletteBtn = container.querySelector<HTMLButtonElement>(
      'button[aria-label="Choose theme preset"]',
    );
    expect(paletteBtn).toBeTruthy();
    await act(async () => {
      paletteBtn!.click();
      await flush();
    });

    const neonOption = Array.from(
      container.querySelectorAll<HTMLButtonElement>('button[role="menuitemradio"]'),
    ).find((b) => norm(b.textContent) === 'Neon');
    expect(neonOption).toBeTruthy();
    await act(async () => {
      neonOption!.click();
      await flush();
    });

    expect(document.documentElement.dataset.themePreset).toBe('neon');
    expect(window.localStorage.getItem('nexus_theme_preset')).toBe('neon');
  });
});
