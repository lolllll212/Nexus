// @vitest-environment jsdom
/**
 * Dashboard Tools page tests.
 *
 * Mounts the real `Tools` page against a mocked API client, verifying:
 * - live categories/tags and admin approval summary
 * - grant approval flow unlocks Run for approval-gated tools
 * - schema validation rejects bad params before any execute request
 * - preset reset restores the starter JSON
 * - structured search results render with links/snippets and raw JSON
 * - tool error results surface as an alert with raw JSON fallback
 * - 403 on approvals keeps the page usable with a clear notice
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import React, { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';

import Tools from '../pages/Tools';

const mocks = vi.hoisted(() => {
  class ApiError extends Error {
    status: number;
    detail: string;

    constructor(status: number, detail: string) {
      super(detail);
      this.name = 'ApiError';
      this.status = status;
      this.detail = detail;
    }
  }

  return {
    ApiError,
    api: {
      getTools: vi.fn(),
      executeTool: vi.fn(),
      getToolApprovals: vi.fn(),
      grantToolApprovals: vi.fn(),
    },
  };
});

vi.mock('../services/api', () => ({ api: mocks.api, ApiError: mocks.ApiError }));

const ACT_ENV = 'IS_REACT_ACT_ENVIRONMENT';

const WEB_SEARCH_TOOL = {
  id: 'web_search',
  name: 'web_search',
  description: 'Search the web via SearXNG and DuckDuckGo.',
  category: 'web',
  tags: ['web', 'search', 'research'],
  version: '1.0.0',
  author: 'NEXUS core',
  downloads: 12,
  rating: 0.9,
  installed: true,
  approved: true,
  requires_approval: false,
  is_self_generated: false,
  use_count: 12,
  success_rate: 0.9,
  status: 'ready',
  input_schema: {
    type: 'object',
    properties: {
      query: { type: 'string' },
      max_results: { type: 'integer', minimum: 1, maximum: 10 },
    },
    required: ['query'],
  },
};

const EDIT_FILE_TOOL = {
  id: 'edit_file',
  name: 'edit_file',
  description: 'Edit a workspace file (plan gate enforced).',
  category: 'files',
  tags: ['approval', 'files'],
  version: '1.0.0',
  author: 'NEXUS core',
  downloads: 3,
  rating: 0.8,
  installed: true,
  approved: false,
  requires_approval: true,
  is_self_generated: false,
  use_count: 3,
  success_rate: 0.8,
  status: 'ready',
  input_schema: {
    type: 'object',
    properties: {
      path: { type: 'string' },
      old_text: { type: 'string' },
      new_text: { type: 'string' },
    },
    required: ['path', 'old_text', 'new_text'],
  },
};

/* ── DOM helpers ─────────────────────────────────────────────────────────── */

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
    (button) => text(button) === label || button.getAttribute('aria-label') === label,
  );
  if (!found) throw new Error(`Button not found: ${label}`);
  return found;
}

function cardFor(name: string): HTMLElement {
  const found = qa('.tool-card').find((card) => text(card.querySelector('h3')) === name);
  if (!found) throw new Error(`Tool card not found: ${name}`);
  return found;
}

function dialog(): HTMLElement {
  return q('.nx-modal');
}

let root: Root | null = null;
let container: HTMLDivElement | null = null;

async function mountTools(): Promise<void> {
  if (!container) {
    container = document.createElement('div');
    document.body.appendChild(container);
  }
  if (!root) root = createRoot(container);
  await act(async () => {
    root?.render(React.createElement(Tools));
  });
  await flushAsync();
}

async function unmountTools(): Promise<void> {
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

async function setValue(
  el: HTMLInputElement | HTMLTextAreaElement,
  value: string,
): Promise<void> {
  const proto =
    el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
  await act(async () => {
    setter?.call(el, value);
    el.dispatchEvent(new Event('input', { bubbles: true }));
  });
}

beforeEach(() => {
  (globalThis as Record<string, unknown>)[ACT_ENV] = true;
  document.body.innerHTML = '';

  mocks.api.getTools.mockReset();
  mocks.api.executeTool.mockReset();
  mocks.api.getToolApprovals.mockReset();
  mocks.api.grantToolApprovals.mockReset();

  mocks.api.getTools.mockResolvedValue({ tools: [WEB_SEARCH_TOOL, EDIT_FILE_TOOL] });
  mocks.api.getToolApprovals.mockResolvedValue([
    { tool_id: 'edit_file', action: 'tool:edit_file', approved: false },
  ]);
  mocks.api.grantToolApprovals.mockImplementation(async (toolIds: string[]) =>
    toolIds.map((id) => ({ tool_id: id, action: `tool:${id}`, approved: true })),
  );
});

afterEach(async () => {
  await unmountTools();
  container?.remove();
  container = null;
  document.body.innerHTML = '';
  vi.restoreAllMocks();
  delete (globalThis as Record<string, unknown>)[ACT_ENV];
});

/* ── Tests ───────────────────────────────────────────────────────────────── */

describe('Tools page', () => {
  it('shows live categories/tags, keeps approval-gated tools disabled, and grants approval', async () => {
    await mountTools();

    const pageText = text(container);
    expect(pageText).toContain('2 tools registered');
    expect(pageText).toContain('0 of 1 approval-gated tool approved for this tenant.');
    expect(pageText).toContain('web_search');
    expect(pageText).toContain('edit_file');
    expect(pageText).toContain('Needs approval');
    const webCategory = qa<HTMLButtonElement>('.category-item').find(
      (item) => text(item.querySelector('span')) === 'web',
    );
    expect(webCategory).toBeTruthy();
    expect(text(webCategory?.querySelectorAll('span')[1])).toBe('1');
    expect(text(cardFor('web_search'))).toContain('research');

    const editCard = cardFor('edit_file');
    expect(findButton('Run', editCard).disabled).toBe(true);
    expect(findButton('Grant approval', editCard)).toBeTruthy();

    await clickAct(findButton('Grant approval', editCard));
    await flushAsync();

    expect(mocks.api.grantToolApprovals).toHaveBeenCalledWith(['edit_file']);
    expect(findButton('Run', cardFor('edit_file')).disabled).toBe(false);
    expect(text(cardFor('edit_file'))).toContain('Approved');
    expect(text(container)).toContain('1 of 1 approval-gated tool approved for this tenant.');
  });

  it('validates parameters against the schema and renders structured search results', async () => {
    mocks.api.executeTool.mockResolvedValue({
      tool_id: 'web_search',
      result: {
        query: 'nexus docs',
        source: 'searxng',
        results: [
          {
            title: 'Nexus Docs',
            url: 'https://example.com/docs',
            snippet: 'Grounded search snippet.',
          },
        ],
      },
    });

    await mountTools();
    await clickAct(findButton('Run', cardFor('web_search')));

    const textarea = q<HTMLTextAreaElement>('#tools-params-json');
    expect(JSON.parse(textarea.value)).toEqual({ query: '', max_results: 5 });

    // Required string is present but empty -> blocked client-side.
    await clickAct(findButton('Execute', dialog()));
    expect(mocks.api.executeTool).not.toHaveBeenCalled();
    expect(text(q('.nx-notice--danger', dialog()))).toContain('Field "query" cannot be empty.');

    // Out-of-range integer and unexpected field -> blocked client-side.
    await setValue(textarea, JSON.stringify({ query: 'nexus docs', max_results: 99 }));
    await clickAct(findButton('Execute', dialog()));
    expect(mocks.api.executeTool).not.toHaveBeenCalled();
    expect(text(q('.nx-notice--danger', dialog()))).toContain('at most 10');

    await setValue(textarea, JSON.stringify({ query: 'nexus docs', bogus: true }));
    await clickAct(findButton('Execute', dialog()));
    expect(mocks.api.executeTool).not.toHaveBeenCalled();
    expect(text(q('.nx-notice--danger', dialog()))).toContain('Unexpected field: bogus');

    // Reset preset restores the starter payload.
    await clickAct(findButton('Reset preset', dialog()));
    expect(JSON.parse(q<HTMLTextAreaElement>('#tools-params-json').value)).toEqual({
      query: '',
      max_results: 5,
    });

    await setValue(textarea, JSON.stringify({ query: 'nexus docs', max_results: 2 }));
    await clickAct(findButton('Execute', dialog()));
    await flushAsync();

    expect(mocks.api.executeTool).toHaveBeenCalledWith('web_search', {
      query: 'nexus docs',
      max_results: 2,
    });
    const result = q('.tool-result', dialog());
    expect(text(result)).toContain('source: searxng');
    expect(text(result)).toContain('Nexus Docs');
    expect(text(result)).toContain('Grounded search snippet.');
    const link = q<HTMLAnchorElement>('.tool-search-results a', result);
    expect(link.getAttribute('href')).toBe('https://example.com/docs');
    expect(q('details.tool-result-raw', result)).toBeTruthy();
  });

  it('surfaces tool errors and keeps the raw JSON fallback', async () => {
    mocks.api.executeTool.mockResolvedValue({
      tool_id: 'web_search',
      result: { error: 'search provider rate limited' },
    });

    await mountTools();
    await clickAct(findButton('Run', cardFor('web_search')));
    await setValue(q<HTMLTextAreaElement>('#tools-params-json'), JSON.stringify({ query: 'nexus' }));
    await clickAct(findButton('Execute', dialog()));
    await flushAsync();

    const result = q('.tool-result', dialog());
    expect(text(q('.nx-notice--danger', result))).toContain('search provider rate limited');
    expect(text(result)).toContain('"tool_id": "web_search"');
  });

  it('degrades gracefully when approvals are admin-only (403)', async () => {
    mocks.api.getToolApprovals.mockRejectedValue(
      new mocks.ApiError(403, 'This API key does not have access to that resource.'),
    );

    await mountTools();

    expect(text(container)).toContain('Tool approvals are unavailable');
    expect(text(container)).toContain('Approval-gated tools stay disabled');
    expect(text(cardFor('web_search'))).toContain('web_search');
    const editCard = cardFor('edit_file');
    expect(findButton('Run', editCard).disabled).toBe(true);
    expect(qa('button', editCard).some((button) => text(button) === 'Grant approval')).toBe(false);
  });
});
