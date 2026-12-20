// @vitest-environment jsdom
/**
 * Workspace dashboard tests.
 *
 * Mounts the real `WorkspaceDashboard` (sidebar chrome, conversation
 * workspace, every operations/asset/system view) against an in-memory jsdom
 * and a mocked API module so the suite stays hermetic.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import React, { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';

import { WorkspaceDashboard } from '../pages/WorkspaceDashboard';
import { ALL_NAV_ITEMS } from '../pages/workspace/WorkspaceChrome';

const apiMocks = vi.hoisted(() => ({
  getHealth: vi.fn(),
  getProjects: vi.fn(),
}));

vi.mock('../services/api', () => ({
  api: {
    getHealth: apiMocks.getHealth,
    getProjects: apiMocks.getProjects,
  },
}));

const ACT_ENV = 'IS_REACT_ACT_ENVIRONMENT';

const NAV_LABELS = [
  'Dashboard',
  'Chat',
  'Developer',
  'Tasks',
  'Findings',
  'Traffic',
  'Tool Execution',
  'LLM Recording',
  'Assets',
  'Asset Sync',
  'Workspace',
  'Dream & Self-Heal',
  'Z3 & Entropy',
  'ARTEX Lab',
  'LLM',
  'Agent',
  'MCP',
  'Skill',
  'Tools',
  'Notifications',
  'Interception Rules',
  'Asset Interception',
  'Approval Records',
  'Logs',
  'System Settings',
];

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

beforeEach(() => {
  (globalThis as Record<string, unknown>)[ACT_ENV] = true;
  // Node's experimental localStorage getter can shadow jsdom's; install a
  // hermetic in-memory Storage on both globals.
  const storage = createMemoryStorage();
  Object.defineProperty(window, 'localStorage', { configurable: true, value: storage });
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: storage });
  window.localStorage.clear();
  delete document.documentElement.dataset.theme;
  document.body.className = '';
  document.body.innerHTML = '';
  apiMocks.getHealth.mockReset();
  apiMocks.getProjects.mockReset();
  apiMocks.getHealth.mockResolvedValue({ status: 'ok', tools_loaded: 42 });
  apiMocks.getProjects.mockResolvedValue({ projects: SAMPLE_PROJECTS });
});

afterEach(async () => {
  await unmountDashboard();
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

describe('WorkspaceDashboard shell', () => {
  it('renders the sidebar, top bar, conversation list, and Main agent chat', async () => {
    await mountDashboard();

    expect(document.body.classList.contains('aw-dashboard-body')).toBe(true);
    expect(q('.aw-root').getAttribute('data-theme')).toBe('light');
    expect(document.documentElement.dataset.theme).toBe('light');

    const navButtons = qa<HTMLButtonElement>('.aw-nav .aw-nav-item');
    expect(navButtons.map((button) => text(button))).toEqual(NAV_LABELS);
    expect(text(q('.aw-nav-item.is-active'))).toBe('Dashboard');

    // Top bar search, theme toggle, settings shortcut, avatar.
    expect(q('.aw-topbar-search input').getAttribute('aria-label')).toBe('Search workspace');
    expect(findButton('Switch to dark theme')).toBeTruthy();
    expect(findButton('Open system settings')).toBeTruthy();
    expect(q('.aw-avatar-btn')).toBeTruthy();

    // Chat surface is visible on the default Dashboard view.
    expect(q('.aw-chat-surface').classList.contains('is-hidden')).toBe(false);
    expect(document.querySelector('.aw-view-surface')).toBeNull();
    expect(text(q('.aw-chat-head-text h1'))).toBe('Main agent');
    expect(text(q('.aw-chat-head-text p'))).toContain('Orchestrates tools');

    // Conversation list: New conversation, All agents filter, totals, groups, entries.
    expect(text(q('.aw-new-conv-btn'))).toBe('New conversation');
    expect(q('.aw-filter-btn').getAttribute('aria-label')).toBe('Filter by agent: All agents');
    expect(text(q('.aw-conv-total'))).toMatch(/^\d+ total$/);
    expect(qa('.aw-conv-item').length).toBeGreaterThan(0);
    expect(qa('.aw-conv-group-label').length).toBeGreaterThan(0);
    expect(qa('.aw-conv-group-label').map(text).join(' ')).toContain('Today');

    // Chat content: user + assistant bubbles, timestamps, activity timeline rows.
    expect(qa('.aw-bubble-user').length).toBeGreaterThan(0);
    expect(qa('.aw-bubble-assistant').length).toBeGreaterThan(0);
    expect(qa('.aw-msg-time').length).toBeGreaterThan(0);
    expect(qa('.aw-activity-item.is-tool').length).toBeGreaterThan(0);
    expect(qa('.aw-activity-row').length).toBeGreaterThan(0);
    expect(qa('.aw-activity-item.is-thought').length).toBeGreaterThan(0);

    // The seeded assistant turn shows a collapsed "Thought · 3.8s" row.
    const seededAssistant = qa('.aw-msg-assistant')[0];
    const seededThought = q('.aw-activity-item.is-thought', seededAssistant);
    expect(text(q('.aw-activity-label', seededThought))).toBe('Thought');
    expect(text(q('.aw-activity-duration', seededThought))).toBe('3.8s');
    expect(q('.aw-activity-body', seededThought).hidden).toBe(true);
    expect(qa('.aw-activity-item.is-tool', seededAssistant)).toHaveLength(3);

    // Composer: textarea placeholder, disabled send, model selector, footer.
    const composer = q<HTMLTextAreaElement>('.aw-composer-input');
    expect(composer.placeholder).toContain('Ask Main agent anything');
    expect(composer.placeholder).toContain('@');
    const send = q<HTMLButtonElement>('.aw-send-btn[aria-label="Send message"]');
    expect(send.disabled).toBe(true);
    expect(q('.aw-model-btn').getAttribute('aria-label')).toMatch(/^Model: /);
    expect(q('.aw-chat-foot')).toBeTruthy();
    expect(q('.aw-foot-tokens').textContent).toMatch(/tokens/);
  });

  it('renders every non-chat sidebar view with substantive, interactive content', async () => {
    await mountDashboard();
    const nav = q('.aw-nav');

    for (const label of NAV_LABELS) {
      const button = findButton(label, nav);
      await clickAct(button);
      if (label !== 'Workspace') await flushAsync();

      if (label === 'Dashboard' || label === 'Chat') {
        expect(q('.aw-chat-surface').classList.contains('is-hidden')).toBe(false);
        expect(document.querySelector('.aw-view-surface')).toBeNull();
        expect(qa('.aw-chat-surface')).toHaveLength(1);
        continue;
      }

      expect(q('.aw-chat-surface').classList.contains('is-hidden')).toBe(true);
      const view = q('.aw-view');
      expect(text(q('h1', view))).toBe(label);
      expect(text(view).length).toBeGreaterThan(160);
      expect(view.querySelectorAll('.aw-card, .aw-item-card, .aw-table, .aw-settings-row').length).toBeGreaterThan(0);
      expect(view.querySelectorAll('button, input, select, textarea').length).toBeGreaterThan(0);
      // The always-mounted conversation workspace stays in the DOM.
      expect(qa('.aw-chat-surface')).toHaveLength(1);
      expect(q('.aw-chat-head-text h1').textContent).toBeTruthy();
    }

    // Last visited view is persisted.
    expect(JSON.parse(window.localStorage.getItem('nexus_aw_view') ?? 'null')).toBe(
      'system-settings',
    );

    // Dashboard / Chat restore the conversation workspace.
    await clickAct(findButton('Chat', nav));
    expect(q('.aw-chat-surface').classList.contains('is-hidden')).toBe(false);
    expect(q('.aw-nav-item.is-active').textContent).toContain('Chat');
  });

  it('persists theme, sidebar collapse, and active view across remounts', async () => {
    await mountDashboard();
    const rootEl = q('.aw-root');

    await clickAct(findButton('Switch to dark theme'));
    expect(q('.aw-root').getAttribute('data-theme')).toBe('dark');
    expect(document.documentElement.dataset.theme).toBe('dark');
    expect(window.localStorage.getItem('nexus_theme')).toBe('dark');
    expect(findButton('Switch to light theme')).toBeTruthy();

    await clickAct(findButton('Collapse sidebar'));
    const sidebar = q('.aw-sidebar');
    expect(sidebar.classList.contains('is-collapsed')).toBe(true);
    expect(JSON.parse(window.localStorage.getItem('nexus_aw_sidebar_collapsed') ?? 'null')).toBe(
      true,
    );
    expect(findButton('Expand sidebar')).toBeTruthy();

    await clickAct(findButton('Agent', q('.aw-nav')));
    expect(JSON.parse(window.localStorage.getItem('nexus_aw_view') ?? 'null')).toBe('agent');
    expect(text(q('.aw-view h1'))).toBe('Agent');

    await unmountDashboard();
    await mountDashboard();

    expect(q('.aw-root').getAttribute('data-theme')).toBe('dark');
    expect(document.documentElement.dataset.theme).toBe('dark');
    expect(q('.aw-sidebar').classList.contains('is-collapsed')).toBe(true);
    expect(text(q('.aw-view h1'))).toBe('Agent');
    expect(rootEl.isConnected).toBe(false);
  });

  it('navigates through the top bar search results', async () => {
    await mountDashboard();
    const search = q<HTMLInputElement>('.aw-topbar-search input');

    await act(async () => {
      search.focus();
    });
    expect(q('.aw-search-menu')).toBeTruthy();

    setValue(search, 'Traffic');
    expect(q('.aw-search-menu')).toBeTruthy();
    const result = findButtonContaining('Traffic', q('.aw-search-menu'));
    await clickAct(result);

    expect(text(q('.aw-view h1'))).toBe('Traffic');
    expect(q('.aw-chat-surface').classList.contains('is-hidden')).toBe(true);
  });
});

describe('Conversation workspace', () => {
  it('sends a message, streams tool runs, switches model, uses side questions, and starts a new conversation', async () => {
    vi.useFakeTimers();
    await mountDashboard();

    const initialAssistants = qa('.aw-bubble-assistant').length;

    // Model selector.
    await clickAct(q('.aw-model-btn'));
    const options = qa<HTMLButtonElement>('.aw-model-option');
    expect(options.length).toBeGreaterThan(1);
    const other = options.find((option) => !option.classList.contains('is-selected'));
    expect(other).toBeTruthy();
    const chosenName = text(other?.querySelector('strong'));
    await clickAct(other as HTMLButtonElement);
    expect(text(q('.aw-model-btn'))).toContain(chosenName);
    expect(window.localStorage.getItem('nexus_aw_model')).toBeTruthy();

    // Composer send + streaming simulation.
    const composer = q<HTMLTextAreaElement>('.aw-composer-input');
    setValue(composer, 'Audit the workspace logs');
    const send = q<HTMLButtonElement>('.aw-send-btn[aria-label="Send message"]');
    expect(send.disabled).toBe(false);
    await clickAct(send);

    const userBubbles = qa('.aw-bubble-user');
    expect(text(userBubbles[userBubbles.length - 1])).toContain('Audit the workspace logs');
    expect(q('.aw-typing')).toBeTruthy();
    expect(q('.aw-send-btn.is-stop')).toBeTruthy();
    expect(q('.aw-foot-status.is-busy')).toBeTruthy();

    await act(async () => {
      vi.advanceTimersByTime(60000);
    });
    expect(document.querySelector('.aw-typing')).toBeNull();
    expect(qa('.aw-bubble-assistant').length).toBeGreaterThan(initialAssistants);
    expect(document.querySelector('.aw-foot-status.is-busy')).toBeNull();
    const lastAssistant = qa('.aw-msg-assistant').slice(-1)[0];
    expect(lastAssistant.querySelectorAll('.aw-activity-item.is-tool').length).toBeGreaterThan(0);
    expect(lastAssistant.querySelectorAll('.aw-activity-item.is-tool.is-running')).toHaveLength(0);

    // Side question panel stays separate from the main transcript.
    await clickAct(findButton('Side question'));
    expect(q('.aw-side-panel')).toBeTruthy();
    const sideCountBefore = qa('.aw-msg').length;
    await clickAct(findButtonContaining('What needs approval?', q('.aw-side-panel')));
    expect(qa('.aw-side-msg-user').length).toBe(1);
    expect(qa('.aw-side-typing').length).toBe(1);
    await act(async () => {
      vi.advanceTimersByTime(900);
    });
    expect(qa('.aw-side-typing').length).toBe(0);
    expect(text(q('.aw-side-msg-assistant .aw-side-bubble')).length).toBeGreaterThan(10);
    expect(qa('.aw-msg').length).toBe(sideCountBefore);
    await clickAct(findButton('Close side question'));
    expect(document.querySelector('.aw-side-panel')).toBeNull();

    // New conversation shows the welcome starters and adds an entry.
    const convCountBefore = qa('.aw-conv-item').length;
    await clickAct(q('.aw-new-conv-btn'));
    expect(text(q('.aw-chat-welcome h2'))).toBe('What should we work on?');
    expect(qa('.aw-starter').length).toBeGreaterThan(0);
    expect(qa('.aw-conv-item').length).toBe(convCountBefore + 1);
    expect(text(q('.aw-conv-total'))).toBe(`${convCountBefore + 1} total`);
    expect(qa('.aw-toasts .aw-toast').some((toast) => text(toast).includes('New conversation started'))).toBe(
      true,
    );
  });

  it('filters conversations by agent and runs bulk selection', async () => {
    await mountDashboard();
    await clickAct(q('.aw-filter-btn'));
    const option = findButtonContaining('Coding agent', q('.aw-filter-menu'));
    await clickAct(option);
    expect(q('.aw-filter-btn').getAttribute('aria-label')).toBe('Filter by agent: Coding agent');
    const visibleItems = qa('.aw-conv-item');
    expect(visibleItems.length).toBeGreaterThan(0);
    expect(visibleItems.every((item) => text(item).includes('Coding agent'))).toBe(true);

    await clickAct(findButton('Select', q('.aw-conv-toolbar')));
    expect(findButton('Done', q('.aw-conv-toolbar'))).toBeTruthy();
    await clickAct(findButton('Select all', q('.aw-conv-toolbar')));
    expect(qa('.aw-conv-item.is-checked').length).toBe(visibleItems.length);
    expect(text(q('.aw-conv-total'))).toBe(`${visibleItems.length} selected`);
    await clickAct(findButton('Delete', q('.aw-conv-toolbar')));
    const dialog = q('[role="dialog"]');
    expect(text(q('h2', dialog))).toContain('Delete');
    await clickAct(findButton('Cancel', dialog));
    expect(document.querySelector('[role="dialog"]')).toBeNull();
    await clickAct(findButton('Done', q('.aw-conv-toolbar')));
    expect(q('.aw-filter-btn')).toBeTruthy();
  });
});

describe('Operations, assets, and system views', () => {
  it('creates and opens a task, and approves/denies approval records', async () => {
    await mountDashboard();
    const nav = q('.aw-nav');

    await clickAct(findButton('Tasks', nav));
    expect(text(q('.aw-view h1'))).toBe('Tasks');
    await clickAct(findButton('New task'));
    const dialog = q('[role="dialog"]');
    expect(text(q('h2', dialog))).toBe('New task');
    const createBtn = findButton('Create task', dialog);
    expect(createBtn.disabled).toBe(true);
    setValue(fieldControl<HTMLInputElement>('Title', dialog), 'Smoke test the dashboard');
    expect(findButton('Create task', dialog).disabled).toBe(false);
    await clickAct(findButton('Create task', dialog));
    expect(document.querySelector('[role="dialog"]')).toBeNull();
    expect(qa('.aw-toasts .aw-toast').some((toast) => text(toast).includes('Task created'))).toBe(true);

    const created = findButtonContaining('Smoke test the dashboard', q('.aw-item-list'));
    await clickAct(created);
    const drawer = q('.aw-drawer[role="dialog"]');
    expect(text(q('h2', drawer))).toBe('Smoke test the dashboard');
    expect(findButton('Delete task', drawer)).toBeTruthy();
    await clickAct(findButton('Done', drawer));
    expect(document.querySelector('.aw-drawer')).toBeNull();

    // Approve / deny records.
    await clickAct(findButton('Approval Records', nav));
    const approveBtn = findButton('Approve', q('.aw-view'));
    await clickAct(approveBtn);
    expect(
      qa('.aw-toasts .aw-toast').some((toast) => text(toast).startsWith('Approved ')),
    ).toBe(true);
    const denyBtn = findButton('Deny', q('.aw-view'));
    await clickAct(denyBtn);
    expect(qa('.aw-toasts .aw-toast').some((toast) => text(toast).startsWith('Denied '))).toBe(true);
    const stored = JSON.parse(window.localStorage.getItem('nexus_aw_approvals_v1') ?? '[]') as Array<{
      status: string;
    }>;
    expect(stored.some((record) => record.status === 'approved')).toBe(true);
    expect(stored.some((record) => record.status === 'denied')).toBe(true);
  });

  it('simulates an asset sync and records job outcomes', async () => {
    vi.useFakeTimers();
    await mountDashboard();
    await clickAct(findButton('Asset Sync', q('.aw-nav')));
    expect(text(q('.aw-view h1'))).toBe('Asset Sync');

    const before = JSON.parse(
      window.localStorage.getItem('nexus_aw_sync_jobs_v1') ?? '[]',
    ) as Array<{ id: string; status: string }>;
    const beforeIds = new Set(before.map((job) => job.id));

    await clickAct(findButton('Sync all', q('.aw-view')));
    expect(
      qa('.aw-toasts .aw-toast').some((toast) => text(toast).includes('Sync started for')),
    ).toBe(true);

    const running = JSON.parse(
      window.localStorage.getItem('nexus_aw_sync_jobs_v1') ?? '[]',
    ) as Array<{ id: string; status: string }>;
    const added = running.filter((job) => !beforeIds.has(job.id));
    expect(added.length).toBeGreaterThan(0);
    expect(added.every((job) => job.status === 'running')).toBe(true);

    await act(async () => {
      vi.advanceTimersByTime(4000);
    });
    const finished = JSON.parse(
      window.localStorage.getItem('nexus_aw_sync_jobs_v1') ?? '[]',
    ) as Array<{ id: string; status: string }>;
    const completed = finished.filter((job) => !beforeIds.has(job.id));
    expect(completed.length).toBe(added.length);
    expect(completed.every((job) => job.status === 'success' || job.status === 'warning')).toBe(
      true,
    );
  });

  it('loads runtime health and projects from the API in the Workspace view', async () => {
    await mountDashboard();
    await clickAct(findButton('Workspace', q('.aw-nav')));
    await flushAsync();
    await flushAsync();

    expect(apiMocks.getHealth).toHaveBeenCalled();
    expect(apiMocks.getProjects).toHaveBeenCalled();
    expect(text(q('.aw-projects-card'))).toContain('demo-workspace');
    const stats = qa('.aw-stat-card').map(text).join(' | ');
    expect(stats).toContain('Backend health');
    expect(stats).toContain('Tools loaded');
    expect(stats).toContain('42');
    expect(stats).toContain('Projects');
    expect(stats).toContain('1');
  });

  it('saves system settings and applies density/reduced-motion to the surface scope', async () => {
    await mountDashboard();
    await clickAct(findButton('System Settings', q('.aw-nav')));
    expect(text(q('.aw-view h1'))).toBe('System Settings');

    setValue(fieldControl<HTMLSelectElement>('Interface density'), 'compact');
    const motionRow = qa('.aw-settings-row').find((row) => text(row).includes('Reduce motion'));
    expect(motionRow).toBeTruthy();
    const motionToggle = q<HTMLButtonElement>('.aw-toggle', motionRow as HTMLElement);
    expect(motionToggle.classList.contains('is-on')).toBe(false);
    await clickAct(motionToggle);
    expect(motionToggle.classList.contains('is-on')).toBe(true);

    await clickAct(findButton('Save changes', q('.aw-view')));
    expect(
      qa('.aw-toasts .aw-toast').some((toast) => text(toast).includes('System settings saved')),
    ).toBe(true);
    const saved = JSON.parse(
      window.localStorage.getItem('nexus_aw_system_settings') ?? '{}',
    ) as { density?: string; reduceMotion?: boolean };
    expect(saved.density).toBe('compact');
    expect(saved.reduceMotion).toBe(true);

    // Leaving settings re-reads stored presentation settings for the shell.
    await clickAct(findButton('Dashboard', q('.aw-nav')));
    await flushAsync();
    const scope = q('.aw-surface-scope');
    expect(scope.getAttribute('data-density')).toBe('compact');
    expect(scope.getAttribute('data-reduce-motion')).toBe('true');
  });
});

// Keep the shared nav source and test list in lockstep.
describe('nav inventory', () => {
  it('matches ALL_NAV_ITEMS', () => {
    expect(ALL_NAV_ITEMS.map((item) => item.label)).toEqual(NAV_LABELS);
  });
});
