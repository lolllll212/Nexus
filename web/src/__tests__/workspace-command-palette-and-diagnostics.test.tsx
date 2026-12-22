// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import React, { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';

import { ArtexView } from '../pages/workspace/ArtexView';
import { DirectoryTreeCard, parseDirectoryTree } from '../pages/workspace/DirectoryTreeCard';
import { WorkspaceDashboard } from '../pages/WorkspaceDashboard';
import { ToastProvider } from '../pages/workspace/ViewPrimitives';

const apiMocks = vi.hoisted(() => ({
  getHealth: vi.fn(),
  getProjects: vi.fn(),
  getModelCatalog: vi.fn(),
  getConversations: vi.fn(),
  getArtexOverview: vi.fn(),
  getArtexLlmHealth: vi.fn(),
  getArtexExploration: vi.fn(),
  getArtexLessons: vi.fn(),
  getArtexSkillGaps: vi.fn(),
  getArtexDreamerCandidates: vi.fn(),
  getArtexDiagnostics: vi.fn(),
  getAudioStatus: vi.fn(),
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

describe('Command Palette, shortcuts modal, breaker pill, fullscreen tree & diagnostics', () => {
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
    apiMocks.getAudioStatus.mockResolvedValue({
      stt: {
        backend: 'openai_whisper',
        configured_mode: 'auto',
        model: 'whisper-1',
        ready: true,
        faster_whisper_installed: false,
        api_key_configured: true,
        max_upload_mb: 25,
        supported_languages: ['en-IN', 'en-US'],
        engine: 'OpenAI-compatible (whisper-1)',
      },
      tts: { engine: 'tts', status: 'ready', voices: [] },
    });
    apiMocks.getArtexOverview.mockResolvedValue({
      node_count: 1,
      edge_count: 0,
      lesson_counts: { total: 0, candidate: 0, adopted: 0, rejected: 0 },
      skill_gap_counts: { total: 0, open: 0, planned: 0, resolved: 0 },
      dreamer_candidate_count: 0,
      auto_skill_gap_count: 0,
      llm_health: { total_models: 4, open_count: 2, degraded_count: 0, healthy_count: 2 },
    });
    apiMocks.getArtexLlmHealth.mockResolvedValue({
      backoff_ladder_s: [60, 300, 1800],
      soft_trip_after: 3,
      total_models: 4,
      open_count: 2,
      degraded_count: 0,
      healthy_count: 2,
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
        open_breakers: 2,
        degraded_breakers: 0,
        healthy_breakers: 2,
        total_models: 4,
      },
      stt: {
        backend: 'openai_whisper',
        configured_mode: 'auto',
        model: 'whisper-1',
        ready: true,
        faster_whisper_installed: false,
        api_key_configured: true,
        max_upload_mb: 25,
        supported_languages: ['en-IN', 'en-US'],
      },
      tools: {
        total: 20,
        succeeded: 19,
        failed: 1,
        success_rate: 0.95,
        avg_duration_ms: 145,
      },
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

  it('opens Command Palette actions via Ctrl+K, applies preset, shows breaker pill & shortcuts overlay', async () => {
    await act(async () => {
      root.render(<WorkspaceDashboard />);
      await flush();
    });

    // Live breaker alert pill in topbar
    expect(container.querySelector('.aw-breaker-pill')?.textContent).toContain('2 breakers open');

    // Ctrl+K opens Command Palette and switches preset
    await act(async () => {
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'k', ctrlKey: true, bubbles: true }));
      await flush();
    });
    const searchInput = container.querySelector<HTMLInputElement>('.aw-topbar-search input');
    expect(searchInput).toBeTruthy();
    await act(async () => {
      setNativeValue(searchInput!, 'Tangerine');
      await flush();
    });
    const presetItem = Array.from(
      container.querySelectorAll<HTMLButtonElement>('.aw-search-item'),
    ).find((b) => b.textContent?.includes('Tangerine'));
    expect(presetItem).toBeTruthy();
    await act(async () => {
      presetItem!.click();
      await flush();
    });
    expect(document.documentElement.dataset.themePreset).toBe('tangerine');

    // Pressing '?' opens keyboard shortcuts overlay, Escape closes it
    await act(async () => {
      document.dispatchEvent(new KeyboardEvent('keydown', { key: '?', bubbles: true }));
      await flush();
    });
    expect(container.querySelector('.aw-shortcuts-modal')).toBeTruthy();
    await act(async () => {
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
      await flush();
    });
    expect(container.querySelector('.aw-shortcuts-modal')).toBeNull();
  });

  it('expands DirectoryTreeCard into a fullscreen modal and closes on Escape', async () => {
    const raw = 'src/\n  app.py (120 B)\n  core/\n    engine.py (450 B)';
    const nodes = parseDirectoryTree(raw, 'tree')!;
    await act(async () => {
      root.render(<DirectoryTreeCard raw={raw} nodes={nodes} />);
      await flush();
    });

    const expandBtn = container.querySelector<HTMLButtonElement>(
      'button[aria-label="Expand directory tree"]',
    );
    expect(expandBtn).toBeTruthy();
    await act(async () => {
      expandBtn!.click();
      await flush();
    });
    expect(document.body.querySelector('.aw-expand-modal[role="dialog"]')).toBeTruthy();

    await act(async () => {
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
      await flush();
    });
    expect(document.body.querySelector('.aw-expand-modal[role="dialog"]')).toBeNull();
  });

  it('renders live backend diagnostics strip in ArtexView', async () => {
    await act(async () => {
      root.render(
        <ToastProvider>
          <ArtexView />
        </ToastProvider>,
      );
      await flush();
    });

    const strip = container.querySelector('.aw-diag-grid');
    expect(strip).toBeTruthy();
    expect(strip?.textContent).toContain('nvidia/nemotron-3.5-lightning-30b-a3b');
    expect(strip?.textContent).toContain('2 socket');
    expect(strip?.textContent).toContain('openai_whisper (whisper-1)');
    expect(strip?.textContent).toContain('95% success');
  });
});
