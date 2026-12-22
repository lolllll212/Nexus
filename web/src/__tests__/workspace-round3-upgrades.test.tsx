// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import React, { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';

import { ArtexView } from '../pages/workspace/ArtexView';
import { ConversationWorkspace } from '../pages/workspace/ConversationWorkspace';
import { ToastProvider } from '../pages/workspace/ViewPrimitives';

const apiMocks = vi.hoisted(() => ({
  getModelCatalog: vi.fn(),
  getConversations: vi.fn(),
  getConversation: vi.fn(),
  createConversation: vi.fn(),
  appendMessages: vi.fn(),
  streamChatEvents: vi.fn(),
  getAudioStatus: vi.fn(),
  getArtexOverview: vi.fn(),
  getArtexLlmHealth: vi.fn(),
  getArtexExploration: vi.fn(),
  getArtexLessons: vi.fn(),
  getArtexSkillGaps: vi.fn(),
  getArtexDreamerCandidates: vi.fn(),
  getArtexDiagnostics: vi.fn(),
  getArtexPulse: vi.fn(),
  exportHistoryBundle: vi.fn(),
  getCosts: vi.fn(),
}));

vi.mock('../services/api', () => ({ api: apiMocks }));

const ACT_ENV = 'IS_REACT_ACT_ENVIRONMENT';

async function flush(): Promise<void> {
  for (let i = 0; i < 8; i += 1) {
    await Promise.resolve();
  }
}

function setTextareaValue(el: HTMLTextAreaElement, value: string): void {
  const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')?.set;
  setter?.call(el, value);
  el.dispatchEvent(new Event('input', { bubbles: true }));
}

describe('Round 3 upgrades: model health, slash commands, ctx meter, ephemeral error banner, system pulse', () => {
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
    vi.clearAllMocks();
    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);

    apiMocks.getConversations.mockResolvedValue({ conversations: [] });
    apiMocks.getConversation.mockRejectedValue(new Error('not found'));
    apiMocks.createConversation.mockResolvedValue({
      id: 's-r3',
      title: 'Round 3 chat',
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    });
    apiMocks.appendMessages.mockResolvedValue({});
    apiMocks.getAudioStatus.mockResolvedValue({
      stt: { backend: 'faster_whisper', model: 'base', ready: true, max_upload_mb: 25 },
      tts: { engine: 'browser', status: 'ready', voices: [] },
    });
    apiMocks.getModelCatalog.mockResolvedValue({
      models: [
        {
          id: 'auto',
          name: 'NEXUS Auto',
          provider: 'NEXUS',
          context_window: 131072,
          description: 'Adaptive router',
          health: {
            status: 'healthy',
            is_open: false,
            remaining_cooldown_s: 0,
            consecutive_failures: 0,
            last_error: '',
          },
        },
        {
          id: 'nvidia/fast-healthy',
          name: 'Fast Healthy Model',
          provider: 'NVIDIA NIM',
          context_window: 131072,
          description: 'Healthy model',
          health: {
            status: 'healthy',
            is_open: false,
            remaining_cooldown_s: 0,
            consecutive_failures: 0,
            last_error: '',
          },
        },
        {
          id: 'nvidia/tripped-model',
          name: 'Tripped Model',
          provider: 'NVIDIA NIM',
          context_window: 65536,
          description: 'Temporarily cooled down',
          health: {
            status: 'open',
            is_open: true,
            remaining_cooldown_s: 45,
            consecutive_failures: 3,
            last_error: '429',
          },
        },
      ],
    });
    apiMocks.streamChatEvents.mockImplementation(
      async (_req: unknown, onEvent: (ev: Record<string, unknown>) => void) => {
        onEvent({
          type: 'answer',
          content: 'The model provider is briefly unavailable.',
          is_error: true,
          error_kind: 'llm_unavailable',
          ephemeral: true,
        });
        onEvent({ type: 'metadata', is_error: true, error_kind: 'llm_unavailable', ephemeral: true });
        onEvent({ type: 'done' });
      },
    );
  });

  afterEach(async () => {
    await act(async () => {
      root.unmount();
    });
    container.remove();
  });

  it('shows model health dots, cooldown badge, Healthy filter, slash commands, ctx meter, and ephemeral banner', async () => {
    await act(async () => {
      root.render(
        <ToastProvider>
          <ConversationWorkspace routeSessionId="s-r3" />
        </ToastProvider>,
      );
      await flush();
    });

    // Open model picker and check health badge + Healthy filter
    const trigger = container.querySelector('.aw-model-btn') as HTMLButtonElement;
    expect(trigger).toBeTruthy();
    await act(async () => {
      trigger.click();
      await flush();
    });
    expect(document.body.textContent).toContain('open · 45s');
    const healthyPill = document.querySelector('.aw-model-filter-pill') as HTMLButtonElement;
    expect(healthyPill).toBeTruthy();
    await act(async () => {
      healthyPill.click();
      await flush();
    });
    expect(document.body.textContent).not.toContain('Tripped Model');
    expect(document.body.textContent).toContain('Fast Healthy Model');
    await act(async () => {
      trigger.click();
      await flush();
    });

    // Slash command menu on "/"
    const composer = container.querySelector('.aw-composer-input') as HTMLTextAreaElement;
    await act(async () => {
      setTextareaValue(composer, '/tr');
      await flush();
    });
    const slashOpt = container.querySelector('.aw-slash-item') as HTMLButtonElement;
    expect(slashOpt).toBeTruthy();
    expect(slashOpt.textContent).toContain('/tree');
    await act(async () => {
      slashOpt.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true }));
      await flush();
    });
    expect(composer.value).toContain('```tree');

    // Context meter is rendered in composer footer
    expect(container.querySelector('.aw-ctx-meter')?.textContent).toMatch(/~\d+/);

    // Send a turn whose stream returns is_error: true -> must NOT persist and must show banner
    const sendBtn = container.querySelector('.aw-send-btn[aria-label="Send message"]') as HTMLButtonElement;
    expect(sendBtn).toBeTruthy();
    await act(async () => {
      sendBtn.click();
      await flush();
      await flush();
    });
    expect(apiMocks.appendMessages).not.toHaveBeenCalled();
    expect(container.querySelector('.aw-ephemeral-banner')?.textContent).toContain(
      'Not saved to history',
    );
  });

  it('renders ArtexView System Pulse panel with tool success bar, history footprint, model bars, and live toggle', async () => {
    apiMocks.getArtexOverview.mockResolvedValue({
      node_count: 1,
      edge_count: 0,
      lesson_counts: { total: 0, candidate: 0, adopted: 0, rejected: 0 },
      skill_gap_counts: { total: 0, open: 0, planned: 0, resolved: 0 },
      dreamer_candidate_count: 0,
      auto_skill_gap_count: 0,
      llm_health: { total_models: 3, open_count: 0, degraded_count: 0, healthy_count: 3 },
    });
    apiMocks.getArtexLlmHealth.mockResolvedValue({
      backoff_ladder_s: [60, 300],
      soft_trip_after: 3,
      total_models: 3,
      open_count: 0,
      degraded_count: 0,
      healthy_count: 3,
      models: [],
      generated_at: Date.now() / 1000,
    });
    apiMocks.getArtexExploration.mockResolvedValue({
      nodes: [],
      edges: [],
      node_count: 0,
      edge_count: 0,
      counts_by_kind: {},
    });
    apiMocks.getArtexLessons.mockResolvedValue({ lessons: [] });
    apiMocks.getArtexSkillGaps.mockResolvedValue({
      skill_gaps: [],
      manual_count: 0,
      auto_surfaced_count: 0,
      count: 0,
    });
    apiMocks.getArtexDreamerCandidates.mockResolvedValue({ candidates: [] });
    apiMocks.getArtexDiagnostics.mockResolvedValue({
      nim: {
        configured: true,
        model: 'nvidia/fast-healthy',
        base_url: 'https://integrate.api.nvidia.com/v1',
        auto_fallback: true,
        max_retries: 4,
        timeout_s: 90,
        connection_retries: 2,
        open_breakers: 0,
        degraded_breakers: 0,
        healthy_breakers: 3,
        total_models: 3,
      },
      stt: { backend: 'faster_whisper', model: 'base', ready: true, max_upload_mb: 25 },
      tools: { total: 20, succeeded: 18, failed: 2, success_rate: 0.9, avg_duration_ms: 140 },
    });
    apiMocks.getCosts.mockResolvedValue({
      tenant_id: 'default',
      requests: 5,
      prompt_tokens: 1000,
      completion_tokens: 500,
      cached_tokens: 0,
      total_tokens: 1500,
      cost_usd: 0.0125,
      by_model: {},
    });
    apiMocks.getArtexPulse.mockResolvedValue({
      timestamp: new Date().toISOString(),
      uptime_s: 125,
      python_version: '3.11.9',
      nim: {
        configured: true,
        model: 'nvidia/fast-healthy',
        base_url: 'https://integrate.api.nvidia.com/v1',
        auto_fallback: true,
        max_retries: 4,
        timeout_s: 90,
      },
      breakers: { total_models: 3, open_count: 0, degraded_count: 0, healthy_count: 3 },
      stt: { backend: 'faster_whisper', model: 'base', ready: true, max_upload_mb: 25 },
      tools: {
        total: 20,
        succeeded: 18,
        failed: 2,
        success_rate: 0.9,
        avg_duration_ms: 140,
        top_failing_tools: [],
      },
      history: { session_count: 4, message_count: 26, storage_bytes: 16384, persistent: true },
      costs: {
        tenant_id: 'default',
        requests: 5,
        prompt_tokens: 1000,
        completion_tokens: 500,
        cached_tokens: 0,
        total_tokens: 1500,
        cost_usd: 0.0125,
        by_model: {
          'nvidia/fast-healthy': { requests: 5, total_tokens: 1500, cost_usd: 0.0125 },
        },
      },
    });
    apiMocks.exportHistoryBundle.mockResolvedValue({
      format: 'nexus-history-bundle',
      version: 1,
      exported_at: new Date().toISOString(),
      session_count: 4,
      message_count: 26,
      sessions: [],
    });

    await act(async () => {
      root.render(
        <ToastProvider>
          <ArtexView />
        </ToastProvider>,
      );
      await flush();
    });

    const pulse = container.querySelector('.aw-pulse-panel');
    expect(pulse).toBeTruthy();
    expect(pulse?.textContent).toContain('2m 5s');
    expect(pulse?.textContent).toContain('Python 3.11.9');
    expect(pulse?.textContent).toContain('90%');
    expect(pulse?.textContent).toContain('4 chats');
    expect(pulse?.textContent).toContain('16 KB on disk');
    expect(pulse?.textContent).toContain('nvidia/fast-healthy');
    expect(container.textContent).toContain('Export history');

    const autoBtn = Array.from(container.querySelectorAll('button')).find((b) =>
      b.textContent?.includes('Auto-refresh'),
    );
    expect(autoBtn).toBeTruthy();
    await act(async () => {
      autoBtn?.click();
      await flush();
    });
    expect(autoBtn?.textContent).toContain('Live 15s');
  });
});
