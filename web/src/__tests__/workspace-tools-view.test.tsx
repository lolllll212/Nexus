// @vitest-environment jsdom
/**
 * Workspace Tools view tests.
 *
 * Mounts the real `ToolsView` against a mocked API client, verifying:
 * - live backend category mapping, tags, source mapping, and approval badges
 * - tag search filters the catalog
 * - schema/endpoint details and tenant approval grant flow unlocking Run
 * - real execution through POST /v1/tools/execute with live-mode output
 * - honest failure when executeTool is unavailable (no fake test-mode result)
 * - 403 approval degradation and catalog retry/refresh/error handling
 * - disabled tools cannot be run from the playground
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import React, { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';

import { ToolsView } from '../pages/workspace/SystemViews';
import { ToastProvider } from '../pages/workspace/ViewPrimitives';

const apiMocks = vi.hoisted(() => ({
  getTools: vi.fn(),
  executeTool: vi.fn(),
  getToolApprovals: vi.fn(),
  grantToolApprovals: vi.fn(),
}));

vi.mock('../services/api', () => ({ api: apiMocks }));

const ACT_ENV = 'IS_REACT_ACT_ENVIRONMENT';

const LIVE_TOOLS = [
  {
    id: 'web_search',
    name: 'web_search',
    description: 'Search the web.',
    category: 'web',
    tags: ['search', 'research'],
    requires_approval: true,
    is_self_generated: false,
    use_count: 18,
    success_rate: 0.9,
    status: 'ready',
    input_schema: {
      type: 'object',
      properties: {
        query: { type: 'string' },
        max_results: { type: 'integer' },
      },
      required: ['query'],
    },
  },
  {
    id: 'tool-read-file',
    name: 'read_file',
    description: 'Read a workspace file.',
    category: 'files',
    tags: ['files', 'workspace'],
    requires_approval: false,
    is_self_generated: false,
    use_count: 7,
    success_rate: 0.95,
    status: 'ready',
    input_schema: {
      type: 'object',
      properties: { path: { type: 'string' } },
      required: ['path'],
    },
  },
  {
    id: 'mcp_search',
    name: 'mcp_search',
    description: 'Analysis via MCP.',
    category: 'analysis',
    tags: ['analysis'],
    requires_approval: false,
    is_self_generated: false,
    use_count: 2,
    success_rate: 1,
    status: 'ready',
    input_schema: null,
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

function rowFor(name: string): HTMLTableRowElement {
  const found = qa<HTMLTableRowElement>('.aw-tools-table tbody tr').find((row) =>
    text(row).includes(name),
  );
  if (!found) throw new Error(`Tool row not found: ${name}`);
  return found;
}

function openTool(name: string): Promise<void> {
  const button = qa<HTMLButtonElement>('.aw-tool-cell').find((item) =>
    text(item).includes(name),
  );
  if (!button) return Promise.reject(new Error(`Tool button not found: ${name}`));
  return clickAct(button);
}

function drawer(): HTMLElement {
  return q('.aw-drawer');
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

async function mountTools(): Promise<void> {
  if (!container) {
    container = document.createElement('div');
    document.body.appendChild(container);
  }
  if (!root) root = createRoot(container);
  await act(async () => {
    root?.render(
      React.createElement(ToastProvider, null, React.createElement(ToolsView)),
    );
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
  const storage = createMemoryStorage();
  Object.defineProperty(window, 'localStorage', { configurable: true, value: storage });
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: storage });
  window.localStorage.clear();

  apiMocks.getTools.mockReset();
  apiMocks.executeTool = vi.fn();
  apiMocks.executeTool.mockReset();
  apiMocks.getToolApprovals.mockReset();
  apiMocks.grantToolApprovals.mockReset();

  apiMocks.getTools.mockResolvedValue({ tools: LIVE_TOOLS });
  apiMocks.executeTool.mockResolvedValue({
    tool_id: 'tool-read-file',
    result: { content: 'live result content' },
  });
  apiMocks.getToolApprovals.mockResolvedValue([
    { tool_id: 'web_search', action: 'tool:web_search', approved: false },
  ]);
  apiMocks.grantToolApprovals.mockResolvedValue([
    { tool_id: 'web_search', action: 'tool:web_search', approved: true },
  ]);
});

afterEach(async () => {
  await unmountTools();
  container?.remove();
  container = null;
  document.body.innerHTML = '';
  window.localStorage.clear();
  vi.restoreAllMocks();
  delete (globalThis as Record<string, unknown>)[ACT_ENV];
});

describe('ToolsView', () => {
  it('maps live metadata, shows schemas, grants approval, and runs live calls', async () => {
    await mountTools();
    await flushAsync();

    expect(apiMocks.getTools).toHaveBeenCalledTimes(1);
    expect(apiMocks.getToolApprovals).toHaveBeenCalledTimes(1);

    const table = q('.aw-tools-table');
    expect(text(table)).toContain('web_search');
    expect(text(table)).toContain('read_file');
    expect(text(table)).toContain('mcp_search');
    expect(text(rowFor('web_search'))).toContain('Web');
    expect(text(rowFor('web_search'))).toContain('Needs approval');
    expect(text(rowFor('read_file'))).toContain('Files');
    expect(text(rowFor('read_file'))).toContain('Not required');
    expect(text(rowFor('mcp_search'))).toContain('Code');
    expect(text(rowFor('mcp_search'))).toContain('MCP');
    expect(text(q('.aw-tools-approval-note'))).toBe(
      '0 of 1 approval-gated tool approved for this tenant.',
    );

    // Tag search filters the live catalog.
    const search = q<HTMLInputElement>('input[aria-label="Search tools"]');
    await setValue(search, 'research');
    await flushAsync();
    expect(text(table)).toContain('web_search');
    expect(text(table)).not.toContain('read_file');
    await clickAct(findButton('Clear search'));
    await flushAsync();
    expect(text(table)).toContain('read_file');

    // Non-gated tool: schema details, endpoint, and live result.
    apiMocks.executeTool
      .mockResolvedValueOnce({
        tool_id: 'tool-read-file',
        result: { content: 'hello from workspace' },
      })
      .mockResolvedValueOnce({
        tool_id: 'web_search',
        result: { results: [{ title: 'Nexus', url: 'https://example.com' }] },
      });
    await openTool('read_file');
    let panel = drawer();
    expect(text(q('h2', panel))).toBe('read_file');
    expect(text(panel)).toContain('Required: path');
    expect(text(q('.aw-tool-schema-code', panel))).toContain('"path"');
    expect(text(panel)).toContain('POST /v1/tools/execute');
    expect(findButton('Run test call', panel).disabled).toBe(false);
    expect(qa('button', panel).some((button) => text(button) === 'Grant approval')).toBe(false);

    await setValue(
      q<HTMLTextAreaElement>('textarea.aw-textarea-code', panel),
      JSON.stringify({ path: 'README.md' }),
    );
    await clickAct(findButton('Run test call', panel));
    await flushAsync();
    expect(apiMocks.executeTool).toHaveBeenCalledWith('tool-read-file', {
      path: 'README.md',
    });
    const readOutput = text(q('.aw-code', panel));
    expect(readOutput).toContain('"mode": "live"');
    expect(readOutput).toContain('"endpoint": "POST /v1/tools/execute"');
    expect(readOutput).toContain('"tool": "read_file"');
    expect(readOutput).toContain('hello from workspace');

    await clickAct(findButton('Done', panel));
    expect(document.querySelector('.aw-drawer')).toBeNull();

    // Approval-gated tool: tags, missing approval, grant, and live execution.
    await openTool('web_search');
    panel = drawer();
    expect(text(panel)).toContain('research');
    expect(text(panel)).toContain('search');
    expect(text(panel)).toContain('Required: query');
    expect(text(q('.aw-tool-schema-code', panel))).toContain('"max_results"');
    expect(text(panel)).toContain('Tenant approval is missing for tool:web_search');
    expect(findButton('Run test call', panel).disabled).toBe(true);
    expect(text(q('.aw-tools-approval-note'))).toBe(
      '0 of 1 approval-gated tool approved for this tenant.',
    );

    await clickAct(findButton('Grant approval', panel));
    await flushAsync();
    expect(apiMocks.grantToolApprovals).toHaveBeenCalledWith(['web_search']);
    expect(text(q('.aw-tools-approval-note'))).toBe(
      '1 of 1 approval-gated tool approved for this tenant.',
    );
    expect(text(panel)).toContain('Approved for tool:web_search');
    expect(text(panel)).not.toContain('Tenant approval is missing');
    expect(findButton('Run test call', panel).disabled).toBe(false);

    await setValue(
      q<HTMLTextAreaElement>('textarea.aw-textarea-code', panel),
      JSON.stringify({ query: 'nexus' }),
    );
    await clickAct(findButton('Run test call', panel));
    await flushAsync();
    expect(apiMocks.executeTool).toHaveBeenLastCalledWith('web_search', {
      query: 'nexus',
    });
    const searchOutput = text(q('.aw-code', panel));
    expect(searchOutput).toContain('"mode": "live"');
    expect(searchOutput).toContain('https://example.com');
  });

  it('fails honestly when executeTool is unavailable instead of faking a test result', async () => {
    const originalExecute = apiMocks.executeTool;
    (apiMocks as unknown as { executeTool?: unknown }).executeTool = undefined;
    try {
      await mountTools();
      await flushAsync();
      await openTool('read_file');
      const panel = drawer();
      expect(text(panel)).toContain('Live execution unavailable');
      expect(text(panel)).toContain('does not expose POST /v1/tools/execute');

      await clickAct(findButton('Run test call', panel));
      await flushAsync();
      expect(text(q('.aw-banner.is-error', panel))).toContain('Run failed');
      expect(text(panel)).toContain('does not expose executeTool');
      expect(panel.querySelector('.aw-code')).toBeNull();
      expect(text(panel)).not.toContain('"mode": "test"');
    } finally {
      apiMocks.executeTool = originalExecute;
    }
  });

  it('keeps approval-gated tools disabled when approvals are admin-only (403)', async () => {
    apiMocks.getToolApprovals.mockRejectedValue({
      detail: 'Admin API key required.',
    });

    await mountTools();
    await flushAsync();

    const banner = q('.aw-banner.is-warning');
    expect(text(banner)).toContain('Approval status unavailable');
    expect(text(banner)).toContain('Admin API key required.');
    expect(text(banner)).toContain('approval-gated tools stay disabled');
    expect(text(rowFor('web_search'))).toContain('Needs approval');

    await openTool('web_search');
    const panel = drawer();
    expect(findButton('Run test call', panel).disabled).toBe(true);
    expect(text(panel)).toContain('Tenant approval is missing for tool:web_search');
    expect(qa('button', panel).some((button) => text(button) === 'Grant approval')).toBe(false);
  });

  it('retries catalog failures, refreshes live data, and surfaces run failures', async () => {
    apiMocks.getTools.mockRejectedValueOnce(new Error('catalog offline'));

    await mountTools();
    await flushAsync();

    expect(text(q('.aw-banner.is-error'))).toContain('Tool catalog unavailable');
    expect(text(q('.aw-banner.is-error'))).toContain('catalog offline');

    await clickAct(findButton('Retry'));
    await flushAsync();
    expect(apiMocks.getTools).toHaveBeenCalledTimes(2);
    expect(document.querySelector('.aw-banner.is-error')).toBeNull();
    expect(text(q('.aw-tools-table'))).toContain('read_file');

    await clickAct(findButton('Refresh', q('.aw-toolbar')));
    await flushAsync();
    expect(apiMocks.getTools).toHaveBeenCalledTimes(3);
    expect(apiMocks.getToolApprovals).toHaveBeenCalledTimes(2);

    await openTool('read_file');
    const panel = drawer();
    const textarea = q<HTMLTextAreaElement>('textarea.aw-textarea-code', panel);

    await setValue(textarea, '{not valid json');
    await clickAct(findButton('Run test call', panel));
    expect(text(q('.aw-banner.is-error', panel))).toContain('Run failed');
    expect(text(panel)).toContain('Invalid JSON');
    expect(apiMocks.executeTool).not.toHaveBeenCalled();

    apiMocks.executeTool.mockRejectedValueOnce({ detail: 'sandbox denied' });
    await setValue(textarea, JSON.stringify({ path: 'README.md' }));
    await clickAct(findButton('Run test call', panel));
    await flushAsync();
    expect(text(q('.aw-banner.is-error', panel))).toContain('Run failed');
    expect(text(panel)).toContain('sandbox denied');
    expect(panel.querySelector('.aw-code')).toBeNull();
  });

  it('marks disabled tools unavailable in the playground', async () => {
    await mountTools();
    await flushAsync();
    await openTool('read_file');
    const panel = drawer();
    expect(text(panel)).toContain(
      'Disabled tools are marked unavailable in this view and cannot be run from the playground.',
    );

    await clickAct(q('[role="switch"]', panel));
    expect(text(panel)).toContain('Disabled');
    expect(findButton('Run test call', panel).disabled).toBe(true);

    await clickAct(q('[role="switch"]', panel));
    expect(findButton('Run test call', panel).disabled).toBe(false);
  });
});
