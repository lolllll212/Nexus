// @vitest-environment jsdom
/**
 * Live workspace dashboard tests.
 *
 * Mounts the real `WorkspaceDashboard` against a fully mocked API client that
 * exposes the live dashboard/history/catalog surface, verifying:
 * - durable dashboard state hydration + debounced persistence + live identity
 * - live conversation history, SSE chat streaming/tool events, side questions,
 *   live model catalog, and browser-turn persistence
 * - live LLM/MCP/skills/tools catalogs, tool execution, and Workspace overview
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import React, { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';

import { WorkspaceDashboard } from '../pages/WorkspaceDashboard';
import { resetWorkspaceSync } from '../services/workspaceSync';
import type { ChatRequest, ChatStreamEvent } from '../services/api';

const apiMocks = vi.hoisted(() => ({
  getHealth: vi.fn(),
  getProjects: vi.fn(),
  getDashboardState: vi.fn(),
  putDashboardState: vi.fn(),
  deleteDashboardState: vi.fn(),
  deleteDashboardSection: vi.fn(),
  getDashboardOverview: vi.fn(),
  getOperatorIdentity: vi.fn(),
  getModelCatalog: vi.fn(),
  getLlmModels: vi.fn(),
  getMcpTools: vi.fn(),
  getMcpResources: vi.fn(),
  getSkills: vi.fn(),
  getTools: vi.fn(),
  executeTool: vi.fn(),
  getConversations: vi.fn(),
  getConversation: vi.fn(),
  createConversation: vi.fn(),
  updateConversation: vi.fn(),
  deleteConversation: vi.fn(),
  appendMessages: vi.fn(),
  streamChatEvents: vi.fn(),
  sendMessage: vi.fn(),
}));

vi.mock('../services/api', () => ({ api: apiMocks }));

const ACT_ENV = 'IS_REACT_ACT_ENVIRONMENT';

const SAMPLE_PROJECTS = [
  {
    id: 'proj-1',
    name: 'demo-workspace',
    description: 'Demo project used by the dashboard test.',
    visibility: 'private',
    owner_id: 'user-1',
    tenant_id: 'tenant-1',
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
    file_count: 12,
    conversation_count: 3,
    member_count: 2,
  },
];

const SAMPLE_OVERVIEW = {
  generated_at: '2026-01-04T12:00:00.000Z',
  identity: {
    user_id: 'operator-1',
    tenant_id: 'tenant-7',
    role: 'admin',
    display_name: 'Ada Operator',
  },
  health: { status: 'ok', tools_loaded: 14 },
  tools: { count: 14 },
  mcp: { tools: 5, resources: 2 },
  skills: { count: 3 },
  models: {
    count: 6,
    active_model: 'deepseek-v3',
    provider_status: 'ready',
    has_api_key: true,
    default_effort: 'medium',
  },
  projects: { count: 1 },
  conversations: { count: 4 },
  memory: { memories: 12, concepts: 4 },
  costs: {
    tenant_id: 'tenant-7',
    requests: 8,
    prompt_tokens: 1000,
    completion_tokens: 500,
    total_tokens: 1500,
    cost_usd: 0.0123,
  },
  limits: {
    default_section_bytes: 512000,
    conversations_section_bytes: 2000000,
    total_bytes: 4000000,
  },
};

const LIVE_SESSION = {
  id: 'sess-live-1',
  title: 'Live session',
  created_at: '2026-01-02T10:00:00.000Z',
  updated_at: '2026-01-02T10:05:00.000Z',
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
  const buttons = qa<HTMLButtonElement>('button', scope);
  const found = buttons.find(
    (button) =>
      text(button) === label ||
      button.getAttribute('aria-label') === label ||
      button.getAttribute('title') === label,
  );
  if (!found) throw new Error(`Button not found: ${label}`);
  return found;
}

function findButtonContaining(part: string, scope: ParentNode = document): HTMLButtonElement {
  const found = qa<HTMLButtonElement>('button', scope).find((button) =>
    text(button).includes(part),
  );
  if (!found) throw new Error(`Button containing "${part}" not found`);
  return found;
}

function fieldControl<T extends HTMLElement>(labelText: string, scope: ParentNode = document): T {
  const label = qa<HTMLLabelElement>('label.aw-field', scope).find(
    (item) => text(item.querySelector('.aw-field-label') ?? item) === labelText,
  );
  if (!label) throw new Error(`Field not found: ${labelText}`);
  const control = label.querySelector<T>('input, select, textarea');
  if (!control) throw new Error(`Control not found for field: ${labelText}`);
  return control;
}

function setValue(
  el: HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement,
  value: string,
): void {
  let proto: object;
  let eventName: string;
  if (el instanceof HTMLSelectElement) {
    proto = HTMLSelectElement.prototype;
    eventName = 'change';
  } else if (el instanceof HTMLTextAreaElement) {
    proto = HTMLTextAreaElement.prototype;
    eventName = 'input';
  } else {
    proto = HTMLInputElement.prototype;
    eventName = 'input';
  }
  const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
  act(() => {
    setter?.call(el, value);
    el.dispatchEvent(new Event(eventName, { bubbles: true }));
  });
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

async function wait(ms: number): Promise<void> {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, ms));
  });
}

beforeEach(() => {
  (globalThis as Record<string, unknown>)[ACT_ENV] = true;
  resetWorkspaceSync();
  const storage = createMemoryStorage();
  Object.defineProperty(window, 'localStorage', { configurable: true, value: storage });
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: storage });
  window.localStorage.clear();
  delete document.documentElement.dataset.theme;
  document.body.className = '';
  document.body.innerHTML = '';

  for (const mock of Object.values(apiMocks)) mock.mockReset();

  apiMocks.getHealth.mockResolvedValue({ status: 'ok', tools_loaded: 42 });
  apiMocks.getProjects.mockResolvedValue({ projects: SAMPLE_PROJECTS });
  apiMocks.getDashboardState.mockResolvedValue({
    sections: {},
    updated_at: null,
    tenant_id: 'tenant-7',
    user_id: 'operator-1',
  });
  apiMocks.putDashboardState.mockResolvedValue({
    sections: {},
    updated_at: '2026-01-01T00:00:00.000Z',
    tenant_id: 'tenant-7',
    user_id: 'operator-1',
  });
  apiMocks.getDashboardOverview.mockResolvedValue(SAMPLE_OVERVIEW);
  apiMocks.getOperatorIdentity.mockResolvedValue(SAMPLE_OVERVIEW.identity);
  apiMocks.getModelCatalog.mockResolvedValue({ models: [] });
  apiMocks.getLlmModels.mockResolvedValue({
    active: { provider: 'auto', model: 'auto' },
    local: { models: [], reachable: false },
    nim: { models: [], has_api_key: false, active_model: null },
  });
  apiMocks.getMcpTools.mockResolvedValue([]);
  apiMocks.getMcpResources.mockResolvedValue([]);
  apiMocks.getSkills.mockResolvedValue([]);
  apiMocks.getTools.mockResolvedValue({ tools: [] });
  apiMocks.executeTool.mockResolvedValue({ tool_id: 'tool', result: null });
  apiMocks.getConversations.mockResolvedValue({ conversations: [] });
  apiMocks.getConversation.mockResolvedValue({ conversation: LIVE_SESSION, messages: [] });
  apiMocks.createConversation.mockImplementation(
    async (data: { session_id?: string; title?: string }) => ({
      id: data.session_id ?? 'sess-created',
      title: data.title ?? 'New conversation',
      created_at: '2026-01-03T00:00:00.000Z',
      updated_at: '2026-01-03T00:00:00.000Z',
    }),
  );
  apiMocks.updateConversation.mockResolvedValue(LIVE_SESSION);
  apiMocks.deleteConversation.mockResolvedValue(undefined);
  apiMocks.appendMessages.mockResolvedValue(LIVE_SESSION);
  apiMocks.streamChatEvents.mockResolvedValue(undefined);
  apiMocks.sendMessage.mockResolvedValue({ response: 'Live side answer' });
});

afterEach(async () => {
  await unmountDashboard();
  resetWorkspaceSync();
  container?.remove();
  container = null;
  document.body.innerHTML = '';
  document.body.className = '';
  delete document.documentElement.dataset.theme;
  window.localStorage.clear();
  vi.useRealTimers();
  vi.restoreAllMocks();
  delete (globalThis as Record<string, unknown>)[ACT_ENV];
});

describe('Live dashboard sync and identity', () => {
  it('hydrates durable state, applies live identity, and persists debounced edits', async () => {
    apiMocks.getDashboardState.mockResolvedValue({
      sections: {
        theme: 'dark',
        model: 'deepseek-v3',
        systemSettings: { density: 'compact', reduceMotion: true },
        selectedConversationId: 'sess-live-1',
      },
      updated_at: '2026-01-01T00:00:00.000Z',
      tenant_id: 'tenant-7',
      user_id: 'operator-1',
    });
    apiMocks.getConversations.mockResolvedValue({ conversations: [LIVE_SESSION] });
    apiMocks.getConversation.mockResolvedValue({ conversation: LIVE_SESSION, messages: [] });

    await mountDashboard();
    await flushAsync();
    await flushAsync();

    expect(apiMocks.getDashboardState).toHaveBeenCalledTimes(1);
    expect(document.documentElement.dataset.theme).toBe('dark');
    expect(window.localStorage.getItem('nexus_theme')).toBe('dark');
    expect(window.localStorage.getItem('nexus_aw_model')).toBe('"deepseek-v3"');
    expect(JSON.parse(window.localStorage.getItem('nexus_aw_system_settings') ?? '{}')).toMatchObject({
      density: 'compact',
      reduceMotion: true,
    });
    expect(q('.aw-surface-scope').getAttribute('data-density')).toBe('compact');
    expect(q('.aw-surface-scope').getAttribute('data-reduce-motion')).toBe('true');
    expect(window.localStorage.getItem('nexus_aw_selected_conversation')).toBe(
      '"sess-live-1"',
    );

    expect(q('.aw-sync-pill').classList.contains('is-synced')).toBe(true);
    expect(text(q('.aw-sync-pill'))).toContain('Synced');
    expect(text(q('.aw-avatar-btn'))).toContain('Ada Operator');
    expect(text(q('.aw-avatar-btn'))).toContain('Administrator');
    expect(apiMocks.putDashboardState).not.toHaveBeenCalled();

    await clickAct(findButton('Switch to light theme'));
    expect(document.documentElement.dataset.theme).toBe('light');
    expect(window.localStorage.getItem('nexus_theme')).toBe('light');

    await wait(550);
    expect(apiMocks.putDashboardState).toHaveBeenCalled();
    expect(apiMocks.putDashboardState.mock.calls.at(-1)?.[0]).toMatchObject({
      theme: 'light',
    });
    expect(q('.aw-sync-pill').classList.contains('is-synced')).toBe(true);
  });
});

describe('Live conversation workspace', () => {
  it('hydrates history, streams SSE tool events, persists turns, and uses live models/side questions', async () => {
    const streamedRequests: ChatRequest[] = [];

    apiMocks.getConversations.mockResolvedValue({ conversations: [LIVE_SESSION] });
    apiMocks.getConversation.mockResolvedValue({
      conversation: LIVE_SESSION,
      messages: [
        {
          id: 'm-1',
          role: 'user',
          content: 'Hello live history',
          created_at: '2026-01-02T10:01:00.000Z',
        },
        {
          id: 'm-2',
          role: 'assistant',
          content: 'Restored assistant reply',
          created_at: '2026-01-02T10:02:00.000Z',
        },
      ],
    });
    apiMocks.getModelCatalog.mockResolvedValue({
      models: [
        {
          id: 'auto',
          name: 'Auto',
          provider: 'NEXUS',
          context_window: 128000,
          description: 'Auto route',
        },
        {
          id: 'deepseek-v3',
          name: 'DeepSeek V3',
          provider: 'NVIDIA NIM',
          context_window: 64000,
          description: 'Reasoning model',
        },
      ],
    });
    apiMocks.streamChatEvents.mockImplementation(
      async (data: ChatRequest, onEvent: (event: ChatStreamEvent) => void) => {
        streamedRequests.push(data);
        onEvent({ type: 'thought', content: 'Planning the audit' });
        onEvent({
          type: 'tool_start',
          tool_id: 'web_search',
          tool_name: 'web_search',
          params: { query: 'audit' },
          step: 1,
        });
        onEvent({ type: 'observation', content: 'found audit log' });
        onEvent({ type: 'tool_end', tool_id: 'web_search', tool_name: 'web_search', status: 'done' });
        onEvent({ type: 'answer', content: 'Live answer from SSE' });
      },
    );
    apiMocks.createConversation.mockImplementation(
      async (data: { session_id?: string; title?: string; messages?: unknown[] }) => ({
        id: 'sess-server-created',
        title: data.title ?? 'New conversation',
        created_at: '2026-01-03T00:00:00.000Z',
        updated_at: '2026-01-03T00:00:00.000Z',
      }),
    );

    await mountDashboard();
    await flushAsync();
    await flushAsync();

    expect(apiMocks.getConversations).toHaveBeenCalled();
    expect(apiMocks.getConversation).toHaveBeenCalledWith('sess-live-1');
    expect(qa('.aw-conv-item').length).toBe(1);
    expect(text(q('.aw-conv-item'))).toContain('Live session');
    expect(document.body.textContent).toContain('Hello live history');
    expect(document.body.textContent).toContain('Restored assistant reply');

    // Live model picker.
    await clickAct(q('.aw-model-btn'));
    const liveModelOption = qa<HTMLButtonElement>('.aw-model-option').find((option) =>
      text(option).includes('DeepSeek V3'),
    );
    expect(liveModelOption).toBeTruthy();
    await clickAct(liveModelOption as HTMLButtonElement);
    expect(text(q('.aw-model-btn'))).toContain('DeepSeek V3');

    // Send a turn through the SSE endpoint.
    const composer = q<HTMLTextAreaElement>('.aw-composer-input');
    setValue(composer, 'Audit the live workspace');
    await clickAct(q<HTMLButtonElement>('.aw-send-btn[aria-label="Send message"]'));
    await flushAsync();
    await flushAsync();

    expect(streamedRequests).toHaveLength(1);
    expect(streamedRequests[0]).toMatchObject({
      message: 'Audit the live workspace',
      session_id: 'sess-live-1',
      model: 'deepseek-v3',
    });
    expect(document.body.textContent).toContain('Live answer from SSE');
    const lastAssistant = qa('.aw-msg-assistant').slice(-1)[0];
    expect(lastAssistant.querySelectorAll('.aw-activity-item.is-tool')).toHaveLength(1);
    expect(lastAssistant.querySelectorAll('.aw-activity-item.is-tool.is-running')).toHaveLength(0);
    expect(lastAssistant.querySelectorAll('.aw-activity-status')).toHaveLength(0);
    expect(apiMocks.appendMessages).toHaveBeenCalledTimes(1);
    const appendCall = apiMocks.appendMessages.mock.calls[0] as [
      string,
      Array<Record<string, unknown>>,
      string | undefined,
    ];
    expect(appendCall[0]).toBe('sess-live-1');
    expect(appendCall[1]).toHaveLength(2);
    expect(appendCall[1][0]).toMatchObject({
      role: 'user',
      content: 'Audit the live workspace',
    });
    expect(appendCall[1][1]).toMatchObject({
      role: 'assistant',
      content: 'Live answer from SSE',
      model: 'deepseek-v3',
      tools_used: ['web_search'],
    });

    // Live side question without touching the main transcript.
    const bubbleCount = qa('.aw-bubble-user').length + qa('.aw-bubble-assistant').length;
    await clickAct(findButton('Side question'));
    expect(q('.aw-side-panel')).toBeTruthy();
    await clickAct(findButtonContaining('What needs approval?', q('.aw-side-panel')));
    await flushAsync();
    await flushAsync();
    expect(apiMocks.sendMessage).toHaveBeenCalledWith({
      message: 'What needs approval?',
      model: 'deepseek-v3',
    });
    expect(text(q('.aw-side-msg-assistant .aw-side-bubble'))).toContain('Live side answer');
    expect(qa('.aw-bubble-user').length + qa('.aw-bubble-assistant').length).toBe(bubbleCount);
    await clickAct(findButton('Close side question'));

    // Live create reconciles the optimistic id with the server session id.
    await clickAct(q('.aw-new-conv-btn'));
    await flushAsync();
    await flushAsync();
    expect(apiMocks.createConversation).toHaveBeenCalledTimes(1);
    const createPayload = apiMocks.createConversation.mock.calls[0]?.[0] as Record<
      string,
      unknown
    >;
    expect(createPayload.title).toBe('New conversation');
    expect(String(createPayload.session_id)).toMatch(/^conv-/);
    expect(createPayload.model).toBe('deepseek-v3');
    expect(createPayload.messages).toEqual([]);
    expect(window.localStorage.getItem('nexus_aw_selected_conversation')).toBe(
      '"sess-server-created"',
    );
    const storedConversations = JSON.parse(
      window.localStorage.getItem('nexus_aw_conversations_v1') ?? '[]',
    ) as Array<{ id: string }>;
    expect(storedConversations.some((conv) => conv.id === 'sess-server-created')).toBe(true);
  });
});

describe('Live catalogs, tool execution, and overview', () => {
  it('renders live LLM/MCP/skills/tools catalogs, executes tools, and shows Workspace overview', async () => {
    apiMocks.getLlmModels.mockResolvedValue({
      active: { provider: 'lmstudio', model: 'qwen3.5-9b' },
      local: {
        models: ['qwen3.5-9b', 'qwen2.5-coder-7b'],
        reachable: true,
      },
      nim: {
        models: [
          {
            id: 'deepseek-v3',
            name: 'DeepSeek V3',
            provider: 'NVIDIA NIM',
            context_window: 64000,
            description: 'Reasoning model',
          },
        ],
        has_api_key: true,
        active_model: 'deepseek-v3',
      },
    });
    apiMocks.getModelCatalog.mockResolvedValue({
      models: [
        {
          id: 'auto',
          name: 'Auto',
          provider: 'NEXUS',
          context_window: 128000,
          description: 'Auto route',
        },
        {
          id: 'deepseek-v3',
          name: 'DeepSeek V3',
          provider: 'NVIDIA NIM',
          context_window: 64000,
          description: 'Reasoning model',
        },
      ],
    });
    apiMocks.getMcpTools.mockResolvedValue([
      { name: 'next_task', description: 'Get the next swarm task' },
    ]);
    apiMocks.getMcpResources.mockResolvedValue([
      {
        name: 'Tasks pending',
        uri: 'nexus://tasks/pending',
        description: 'Pending tasks',
        mimeType: 'application/json',
      },
    ]);
    apiMocks.getSkills.mockResolvedValue([
      {
        id: 'nexus-blueprints',
        name: 'nexus-blueprints',
        description: 'Save and recall blueprints',
        inputSchema: {
          type: 'object',
          properties: { query: { type: 'string' } },
        },
      },
    ]);
    apiMocks.getTools.mockResolvedValue({
      tools: [
        {
          id: 'tool-read-file',
          name: 'read_file',
          description: 'Read a UTF-8 file',
          category: 'files',
          tags: [],
          version: '1.0.0',
          author: 'NEXUS',
          downloads: 0,
          rating: 5,
          installed: true,
          approved: true,
          requires_approval: false,
          is_self_generated: false,
          use_count: 12,
          success_rate: 0.9,
          status: 'ready',
        },
        {
          id: 'mcp_search',
          name: 'mcp_search',
          description: 'Search via MCP',
          category: 'web',
          tags: [],
          version: '1.0.0',
          author: 'NEXUS',
          downloads: 0,
          rating: 5,
          installed: true,
          approved: true,
          requires_approval: false,
          is_self_generated: false,
          use_count: 3,
          success_rate: 0.8,
          status: 'ready',
        },
        {
          id: 'tool-custom',
          name: 'custom_script',
          description: 'Generated helper',
          category: 'code',
          tags: [],
          version: '1.0.0',
          author: 'NEXUS',
          downloads: 0,
          rating: 0,
          installed: true,
          approved: true,
          requires_approval: false,
          is_self_generated: true,
          use_count: 1,
          success_rate: 1,
          status: 'ready',
        },
      ],
    });
    apiMocks.executeTool.mockResolvedValue({
      tool_id: 'tool-read-file',
      result: { content: 'live result content' },
    });

    await mountDashboard();
    await flushAsync();

    const nav = q('.aw-nav');

    // Workspace view: live overview card plus existing live health/projects.
    await clickAct(findButton('Workspace', nav));
    await flushAsync();
    await flushAsync();
    expect(apiMocks.getDashboardOverview).toHaveBeenCalled();
    const overviewCard = q('.aw-overview-card');
    expect(text(overviewCard)).toContain('Live workspace overview');
    expect(text(overviewCard)).toContain('Ada Operator');
    expect(text(overviewCard)).toContain('tenant-7');
    expect(text(overviewCard)).toContain('14 tools');
    expect(text(overviewCard)).toContain('5 MCP tools');
    expect(text(overviewCard)).toContain('3 skills');
    expect(text(overviewCard)).toContain('deepseek-v3');
    expect(text(overviewCard)).toContain('4 stored sessions');
    expect(text(overviewCard)).toContain('12 memories');
    expect(text(overviewCard)).toContain('4 concepts');
    expect(text(overviewCard)).toContain('8 requests');
    expect(text(overviewCard)).toContain('$0.0123');
    expect(text(q('.aw-projects-card'))).toContain('demo-workspace');

    // LLM view: live providers and model catalog.
    await clickAct(findButton('LLM', nav));
    await flushAsync();
    await flushAsync();
    const llmText = text(q('.aw-view'));
    expect(llmText).toContain('NVIDIA NIM');
    expect(llmText).toContain('LM Studio');
    expect(llmText).toContain('qwen3.5-9b');
    const modelSelect = fieldControl<HTMLSelectElement>('Default model', q('.aw-view'));
    const modelOptionTexts = Array.from(modelSelect.options).map((option) => text(option));
    expect(modelOptionTexts.some((label) => label.includes('DeepSeek V3'))).toBe(true);

    // MCP view: live runtime card with tools and resources.
    await clickAct(findButton('MCP', nav));
    await flushAsync();
    await flushAsync();
    expect(qa('.aw-mcp-card').length).toBe(1);
    const mcpText = text(q('.aw-mcp-card'));
    expect(mcpText).toContain('NEXUS MCP runtime');
    expect(mcpText).toContain('next_task');
    expect(mcpText).toContain('nexus://tasks/pending');

    // Skill view: live A2A skills.
    await clickAct(findButton('Skill', nav));
    await flushAsync();
    await flushAsync();
    expect(qa('.aw-skill-card').length).toBe(1);
    const skillText = text(q('.aw-skill-card'));
    expect(skillText).toContain('nexus-blueprints');
    expect(skillText).toContain('Save and recall blueprints');
    expect(skillText).toContain('/nexus-blueprints');

    // Tools view: mapped live tools plus real execution in the playground.
    await clickAct(findButton('Tools', nav));
    await flushAsync();
    await flushAsync();
    const toolsTable = q('.aw-tools-table');
    expect(text(toolsTable)).toContain('read_file');
    expect(text(toolsTable)).toContain('mcp_search');
    expect(text(toolsTable)).toContain('custom_script');
    expect(text(toolsTable)).toContain('MCP');
    expect(text(toolsTable)).toContain('Custom');

    await clickAct(findButtonContaining('read_file', toolsTable));
    const drawer = q('.aw-drawer');
    expect(text(q('h2', drawer))).toBe('read_file');
    await clickAct(findButton('Run test call', drawer));
    await flushAsync();
    await flushAsync();
    expect(apiMocks.executeTool).toHaveBeenCalledWith('tool-read-file', {
      input: 'workspace sample',
    });
    const resultCode = text(q('.aw-code', drawer));
    expect(resultCode).toContain('"mode": "live"');
    expect(resultCode).toContain('live result content');
  });
});
