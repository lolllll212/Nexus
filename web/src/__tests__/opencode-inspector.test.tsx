// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import React, { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';

import { OpenCodeInspector } from '../components/OpenCodeInspector';

vi.mock('../services/api', () => ({ getApiKey: () => 'sk-test' }));

describe('OpenCodeInspector', () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    (globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;
    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(async () => {
    await act(async () => {
      root.unmount();
    });
    container.remove();
    vi.unstubAllGlobals();
  });

  it('evaluates permission policy, context budget, and patch risk via /api/kernel/opencode/*', async () => {
    const fetchMock = vi.fn(async (url: string) => {
      if (url.includes('permission')) {
        return {
          ok: true,
          json: async () => ({
            effect: 'deny',
            risk: 'critical',
            reason: 'Blanket allow denied on sensitive path',
            audit_trace: ['hard_floor blocked blanket allow'],
          }),
        };
      }
      if (url.includes('context')) {
        return {
          ok: true,
          json: async () => ({
            total_tokens: 420,
            free_tokens: 130652,
            utilization_pct: 0.32,
            urgency: 'ok',
            recommended_tier: 'tier_1_local_edge',
            buckets: { user: 420 },
          }),
        };
      }
      return {
        ok: true,
        json: async () => ({
          file_count: 1,
          total_additions: 2,
          total_deletions: 1,
          risk_warnings: ['Touches sensitive file: Dockerfile'],
        }),
      };
    });
    vi.stubGlobal('fetch', fetchMock);

    await act(async () => {
      root.render(<OpenCodeInspector />);
    });

    const clickBtn = (label: string) =>
      Array.from(container.querySelectorAll('button')).find((b) => b.textContent?.includes(label));

    await act(async () => {
      clickBtn('Evaluate')?.click();
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(container.querySelector('[data-testid="perm-result"]')?.textContent).toContain('DENY');

    await act(async () => {
      clickBtn('Context Budget')?.click();
    });
    await act(async () => {
      clickBtn('Classify')?.click();
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(container.querySelector('[data-testid="ctx-result"]')?.textContent).toContain('420 tok');

    await act(async () => {
      clickBtn('Patch Risk')?.click();
    });
    await act(async () => {
      clickBtn('Analyze patch')?.click();
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(container.querySelector('[data-testid="patch-result"]')?.textContent).toContain('+2 / -1');
  });
});
