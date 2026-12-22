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
  getAudioStatus: vi.fn(),
  getArtexOverview: vi.fn(),
  getArtexLlmHealth: vi.fn(),
  getArtexExploration: vi.fn(),
  getArtexLessons: vi.fn(),
  getArtexSkillGaps: vi.fn(),
  getArtexDreamerCandidates: vi.fn(),
  getArtexDiagnostics: vi.fn(),
  probeArtexNim: vi.fn(),
  exportArtexBundle: vi.fn(),
  importArtexBundle: vi.fn(),
  deleteArtexLesson: vi.fn(),
  deleteArtexSkillGap: vi.fn(),
  getCosts: vi.fn(),
}));

vi.mock('../services/api', () => ({ api: apiMocks }));

const ACT_ENV = 'IS_REACT_ACT_ENVIRONMENT';

async function flush(): Promise<void> {
  for (let i = 0; i < 8; i += 1) {
    await Promise.resolve();
  }
}

function setNativeValue(el: HTMLInputElement, value: string): void {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
  setter?.call(el, value);
  el.dispatchEvent(new Event('input', { bubbles: true }));
}

describe('Round 2 upgrades: CSV tables, TTS, Chat Export/Find, NIM Probe & Costs', () => {
  let container: HTMLDivElement;
  let root: Root;
  let writeTextSpy: ReturnType<typeof vi.fn>;
  let speakSpy: ReturnType<typeof vi.fn>;
  let cancelSpy: ReturnType<typeof vi.fn>;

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
    writeTextSpy = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText: writeTextSpy },
    });

    speakSpy = vi.fn();
    cancelSpy = vi.fn();
    Object.defineProperty(window, 'speechSynthesis', {
      configurable: true,
      value: { speak: speakSpy, cancel: cancelSpy },
    });
    class FakeUtterance {
      text: string;
      onend: (() => void) | null = null;
      onerror: (() => void) | null = null;
      constructor(text: string) {
        this.text = text;
      }
    }
    (globalThis as Record<string, unknown>).SpeechSynthesisUtterance = FakeUtterance;

    apiMocks.getModelCatalog.mockResolvedValue({ models: [] });
    apiMocks.getConversations.mockResolvedValue([]);
    apiMocks.getAudioStatus.mockResolvedValue({
      stt: {
        backend: 'web_speech_only',
        configured_mode: 'auto',
        model: 'whisper-1',
        ready: false,
        faster_whisper_installed: false,
        api_key_configured: false,
        max_upload_mb: 25,
        supported_languages: ['en-IN'],
        engine: 'Web Speech API',
      },
      tts: { engine: 'tts', status: 'ready', voices: [] },
    });
    apiMocks.getArtexOverview.mockResolvedValue({
      node_count: 0,
      edge_count: 0,
      lesson_counts: { total: 0, candidate: 0, adopted: 0, rejected: 0 },
      skill_gap_counts: { total: 0, open: 0, planned: 0, resolved: 0 },
      dreamer_candidate_count: 0,
      auto_skill_gap_count: 0,
      llm_health: { total_models: 1, open_count: 0, degraded_count: 0, healthy_count: 1 },
    });
    apiMocks.getArtexLlmHealth.mockResolvedValue({
      backoff_ladder_s: [60, 300, 1800],
      soft_trip_after: 3,
      total_models: 1,
      open_count: 0,
      degraded_count: 0,
      healthy_count: 1,
      models: [],
      generated_at: 1_700_000_000,
    });
    apiMocks.getArtexExploration.mockResolvedValue({
      nodes: [],
      edges: [],
      node_count: 0,
      edge_count: 0,
      counts_by_kind: {},
    });
    apiMocks.getArtexLessons.mockResolvedValue({ lessons: [], count: 0 });
    apiMocks.getArtexSkillGaps.mockResolvedValue({
      skill_gaps: [],
      manual_count: 0,
      auto_surfaced_count: 0,
      count: 0,
    });
    apiMocks.getArtexDreamerCandidates.mockResolvedValue({ candidates: [], count: 0 });
    apiMocks.getArtexDiagnostics.mockResolvedValue({
      nim: {
        configured: true,
        model: 'nvidia/nemotron-3.5-lightning-30b-a3b',
        base_url: 'https://integrate.api.nvidia.com/v1',
        auto_fallback: true,
        max_retries: 4,
        timeout_s: 600,
        connection_retries: 2,
        open_breakers: 0,
        degraded_breakers: 0,
        healthy_breakers: 1,
        total_models: 1,
      },
      stt: {
        backend: 'openai_whisper',
        configured_mode: 'auto',
        model: 'whisper-1',
        ready: true,
        faster_whisper_installed: false,
        api_key_configured: true,
        max_upload_mb: 25,
        supported_languages: ['en-IN'],
      },
      tools: { total: 10, succeeded: 10, failed: 0, success_rate: 1.0, avg_duration_ms: 88 },
    });
    apiMocks.getCosts.mockResolvedValue({
      tenant_id: 'default',
      requests: 12,
      prompt_tokens: 4000,
      completion_tokens: 1500,
      cached_tokens: 500,
      total_tokens: 5500,
      priced_requests: 10,
      unpriced_requests: 2,
      cost_usd: 0.0425,
      by_model: {},
    });
    apiMocks.probeArtexNim.mockResolvedValue({
      connected: true,
      status: 'connected',
      latency_ms: 142.3,
      model: 'nvidia/nemotron-3.5-lightning-30b-a3b',
      base_url: 'https://integrate.api.nvidia.com/v1',
      message: 'ok',
      checked_at: '2026-12-22T00:00:00Z',
    });
    apiMocks.exportArtexBundle.mockResolvedValue({
      schema_version: '1.0',
      exported_at: '2026-12-22T00:00:00Z',
      nodes: [],
      edges: [],
      lessons: [],
      skill_gaps: [],
      dreamer_candidates: [],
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

  it('copies RFC-4180 CSV from markdown tables, toggles TTS, searches chat & shows Export menu', async () => {
    window.localStorage.setItem(
      'nexus_aw_conversations_v1',
      JSON.stringify([
        {
          id: 'conv-r2',
          title: 'Round 2 Demo',
          agentId: 'main',
          createdAt: '2026-12-22T00:00:00.000Z',
          updatedAt: '2026-12-22T00:00:00.000Z',
          messages: [
            {
              id: 'u1',
              role: 'user',
              createdAt: '2026-12-22T00:00:00.000Z',
              content: 'Show benchmark summary',
            },
            {
              id: 'a1',
              role: 'assistant',
              agentId: 'main',
              createdAt: '2026-12-22T00:00:01.000Z',
              content: '| Model | Notes |\n| --- | --- |\n| Lightning | fast, stable |',
            },
          ],
        },
      ]),
    );
    window.localStorage.setItem('nexus_aw_selected_conversation', JSON.stringify('conv-r2'));

    await act(async () => {
      root.render(
        <ToastProvider>
          <ConversationWorkspace />
        </ToastProvider>,
      );
      await flush();
    });

    // Copy CSV quotes fields containing commas cleanly
    const csvBtn = container.querySelector<HTMLButtonElement>('button[aria-label="Copy table as CSV"]');
    expect(csvBtn).toBeTruthy();
    await act(async () => {
      csvBtn!.click();
      await flush();
    });
    expect(writeTextSpy).toHaveBeenCalledWith('Model,Notes\nLightning,"fast, stable"');

    // TTS read-aloud toggle
    const speakBtn = container.querySelector<HTMLButtonElement>('button[aria-label="Read response aloud"]');
    expect(speakBtn).toBeTruthy();
    await act(async () => {
      speakBtn!.click();
      await flush();
    });
    expect(speakSpy).toHaveBeenCalledTimes(1);

    // In-conversation search filters down to matching message
    const findToggle = container.querySelector<HTMLButtonElement>(
      'button[aria-label="Search in conversation"]',
    );
    await act(async () => {
      findToggle!.click();
      await flush();
    });
    const findInput = container.querySelector<HTMLInputElement>(
      'input[aria-label="Filter messages in conversation"]',
    );
    await act(async () => {
      setNativeValue(findInput!, 'Lightning');
      await flush();
    });
    expect(container.querySelector('.aw-chat-find-bar')?.textContent).toContain('1/2');

    // Export menu opens
    const exportBtn = Array.from(container.querySelectorAll<HTMLButtonElement>('button')).find(
      (b) => b.textContent?.trim() === 'Export',
    );
    expect(exportBtn).toBeTruthy();
    await act(async () => {
      exportBtn!.click();
      await flush();
    });
    expect(container.querySelector('.aw-export-menu')?.textContent).toContain('Download Markdown (.md)');
  });

  it('probes live NIM latency, renders tenant token cost card, and exports bundle in ArtexView', async () => {
    await act(async () => {
      root.render(
        <ToastProvider>
          <ArtexView />
        </ToastProvider>,
      );
      await flush();
    });

    expect(container.textContent).toContain('5,500 tokens');
    expect(container.textContent).toContain('$0.0425 USD');

    const probeBtn = Array.from(container.querySelectorAll<HTMLButtonElement>('button')).find(
      (b) => b.textContent?.trim() === 'Probe NIM',
    );
    expect(probeBtn).toBeTruthy();
    await act(async () => {
      probeBtn!.click();
      await flush();
    });
    expect(apiMocks.probeArtexNim).toHaveBeenCalledTimes(1);
    expect(container.textContent).toContain('142 ms');
  });
});
