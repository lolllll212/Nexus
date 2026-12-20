// @vitest-environment jsdom
/**
 * Workspace chat upgrade tests.
 *
 * Covers copy / redo actions, the opencode-style activity timeline (compact
 * thought and tool rows), simulated working phases, and live SSE `thought` /
 * `thinking` accumulation through the real `WorkspaceDashboard` surface with a
 * hermetic API mock.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import React, { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';

import { WorkspaceDashboard } from '../pages/WorkspaceDashboard';
import { resetWorkspaceSync } from '../services/workspaceSync';
import type { ChatRequest, ChatStreamEvent } from '../services/api';

const apiState = vi.hoisted(() => ({
  api: {} as Record<string, unknown>,
}));

vi.mock('../services/api', () => ({ api: apiState.api }));

const ACT_ENV = 'IS_REACT_ACT_ENVIRONMENT';

const LIVE_SESSION = {
  id: 'sess-live-reasoning',
  title: 'Live reasoning session',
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
  const found = qa<HTMLButtonElement>('button', scope).find(
    (button) =>
      text(button) === label ||
      button.getAttribute('aria-label') === label ||
      button.getAttribute('title') === label,
  );
  if (!found) throw new Error(`Button not found: ${label}`);
  return found;
}

function setValue(el: HTMLTextAreaElement, value: string): void {
  const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')?.set;
  act(() => {
    setter?.call(el, value);
    el.dispatchEvent(new Event('input', { bubbles: true }));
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

async function flushMicrotasks(): Promise<void> {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
}

async function flushAsync(): Promise<void> {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
}

async function advance(ms: number): Promise<void> {
  await act(async () => {
    vi.advanceTimersByTime(ms);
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

  for (const key of Object.keys(apiState.api)) delete apiState.api[key];
  apiState.api.getHealth = vi.fn().mockResolvedValue({ status: 'ok', tools_loaded: 42 });
  apiState.api.getProjects = vi.fn().mockResolvedValue({ projects: [] });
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
  Reflect.deleteProperty(navigator, 'clipboard');
});

describe('Workspace chat upgrade', () => {
  it('copies prompts and responses with feedback and redoes the seeded assistant turn', async () => {
    vi.useFakeTimers();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText },
    });

    await mountDashboard();

    const firstUser = q('.aw-msg-user');
    const userCopy = findButton('Copy prompt', firstUser);
    await clickAct(userCopy);
    await flushMicrotasks();
    expect(writeText).toHaveBeenCalledWith(
      expect.stringContaining('Audit tool execution permissions'),
    );
    expect(text(userCopy)).toContain('Copied');
    expect(userCopy.classList.contains('is-copied')).toBe(true);
    expect(
      qa('.aw-toasts .aw-toast').some((toast) => text(toast).includes('Copied to clipboard')),
    ).toBe(true);
    await advance(1700);
    expect(text(userCopy)).toBe('Copy');
    expect(userCopy.classList.contains('is-copied')).toBe(false);

    const firstAssistant = q('.aw-msg-assistant');
    const assistantCopy = findButton('Copy message', firstAssistant);
    await clickAct(assistantCopy);
    await flushMicrotasks();
    expect(writeText).toHaveBeenLastCalledWith(
      expect.stringContaining('I reviewed the active tool policy'),
    );
    expect(text(assistantCopy)).toContain('Copied');
    await advance(1700);

    const promptsBefore = qa('.aw-msg-user').map(text);
    const redo = findButton('Redo response', firstAssistant);
    await clickAct(redo);
    await flushMicrotasks();

    expect(qa('.aw-msg-user').map(text)).toEqual(promptsBefore);
    expect(qa('.aw-msg-assistant')).toHaveLength(1);
    expect(q('.aw-working.is-thinking')).toBeTruthy();
    expect(q('.aw-activity-item.is-thought.is-active')).toBeTruthy();
    expect(document.body.textContent).not.toContain('I reviewed the active tool policy');
    expect(
      qa('.aw-toasts .aw-toast').some((toast) => text(toast).includes('Regenerating response')),
    ).toBe(true);

    await advance(60000);
    const regenerated = q('.aw-msg-assistant');
    expect(text(regenerated)).toContain('I checked that against the workspace context');
    expect(text(regenerated)).not.toContain('I reviewed the active tool policy');
    expect(regenerated.querySelector('.aw-working')).toBeNull();
    expect(regenerated.querySelectorAll('.aw-activity-item.is-tool').length).toBeGreaterThan(0);
    expect(regenerated.querySelectorAll('.aw-activity-status')).toHaveLength(0);
    expect(findButton('Copy message', regenerated)).toBeTruthy();
    expect(findButton('Redo response', regenerated)).toBeTruthy();
  });

  it('shows simulated reasoning and working phases, auto-collapses the thought row, and toggles it open', async () => {
    vi.useFakeTimers();
    await mountDashboard();

    const composer = q<HTMLTextAreaElement>('.aw-composer-input');
    setValue(composer, 'Check the approval gate');
    await clickAct(q<HTMLButtonElement>('.aw-send-btn[aria-label="Send message"]'));
    await flushMicrotasks();

    const working = q('.aw-working.is-thinking');
    expect(text(q('.aw-working-label', working))).toBe('Thinking…');
    expect(q('.aw-working .aw-typing')).toBeTruthy();
    expect(q('.aw-working-shimmer')).toBeTruthy();
    const streamingAssistant = qa('.aw-msg-assistant').slice(-1)[0];
    const liveThought = q('.aw-activity-item.is-thought.is-active', streamingAssistant);
    expect(q('.aw-activity-body', liveThought).hidden).toBe(false);
    expect(text(q('.aw-activity-text', liveThought))).toContain('Reasoning about your request');
    expect(q('.aw-foot-status.is-busy')).toBeTruthy();

    await advance(200);
    expect(text(q('.aw-activity-text', liveThought))).toContain(
      'Reading the request: “Check the approval gate”.',
    );
    expect(liveThought.classList.contains('is-active')).toBe(true);
    expect(q('.aw-activity-body', liveThought).hidden).toBe(false);

    await advance(500);
    expect(q('.aw-working.is-tools')).toBeTruthy();
    expect(text(q('.aw-working-label'))).toBe('Running tools…');
    expect(liveThought.classList.contains('is-active')).toBe(false);
    expect(q('.aw-activity-body', liveThought).hidden).toBe(true);
    expect(text(q('.aw-activity-label', liveThought))).toBe('Thought');
    expect(text(q('.aw-activity-duration', liveThought))).toBe('620ms');
    expect(text(q('.aw-activity-text', liveThought))).toContain('Reading the request');

    await advance(800);
    expect(document.querySelector('.aw-working')).toBeNull();
    expect(q('.aw-bubble-assistant.is-streaming')).toBeTruthy();
    expect(q('.aw-stream-caret')).toBeTruthy();
    expect(q('.aw-working-inline')).toBeTruthy();
    expect(text(q('.aw-working-inline'))).toBe('Writing response…');
    expect(q('.aw-activity-body', liveThought).hidden).toBe(true);

    await advance(60000);
    expect(document.querySelector('.aw-working')).toBeNull();
    expect(document.querySelector('.aw-working-inline')).toBeNull();
    expect(document.querySelector('.aw-stream-caret')).toBeNull();
    expect(document.querySelector('.aw-typing')).toBeNull();
    expect(document.querySelector('.aw-foot-status.is-busy')).toBeNull();

    // The seeded assistant turn keeps its own compact thought row.
    const seededAssistant = qa('.aw-msg-assistant')[0];
    const seededThought = q('.aw-activity-item.is-thought', seededAssistant);
    expect(text(q('.aw-activity-duration', seededThought))).toBe('3.8s');
    expect(q('.aw-activity-body', seededThought).hidden).toBe(true);

    const lastAssistant = qa('.aw-msg-assistant').slice(-1)[0];
    expect(lastAssistant).toBeTruthy();
    expect(text(lastAssistant)).toContain('I checked that against the workspace context');
    const toggle = q<HTMLButtonElement>('.aw-activity-row', liveThought);
    expect(text(q('.aw-activity-label', liveThought))).toBe('Thought');
    expect(q('.aw-activity-body', liveThought).hidden).toBe(true);
    await clickAct(toggle);
    expect(q('.aw-activity-body', liveThought).hidden).toBe(false);
    expect(text(q('.aw-activity-text', liveThought))).toContain(
      'Reading the request: “Check the approval gate”.',
    );
    expect(text(q('.aw-activity-text', liveThought))).toContain(
      'Checking workspace permissions, tool results, and recent activity',
    );
  });

  it('accumulates live SSE thought and thinking events in the activity timeline', async () => {
    let emit: ((event: ChatStreamEvent) => void) | null = null;
    let resolveStream: (() => void) | null = null;
    const streamRequests: ChatRequest[] = [];
    const streamChatEvents = vi.fn(
      (
        data: ChatRequest,
        onEvent: (event: ChatStreamEvent) => void,
        _signal?: AbortSignal,
      ): Promise<void> => {
        streamRequests.push(data);
        emit = onEvent;
        return new Promise<void>((resolve) => {
          resolveStream = resolve;
        });
      },
    );
    const appendMessages = vi.fn().mockResolvedValue(undefined);
    apiState.api.getConversations = vi.fn().mockResolvedValue({ conversations: [LIVE_SESSION] });
    apiState.api.getConversation = vi
      .fn()
      .mockResolvedValue({ conversation: LIVE_SESSION, messages: [] });
    apiState.api.createConversation = vi.fn().mockResolvedValue(LIVE_SESSION);
    apiState.api.deleteConversation = vi.fn().mockResolvedValue(undefined);
    apiState.api.appendMessages = appendMessages;
    apiState.api.streamChatEvents = streamChatEvents;

    await mountDashboard();
    await flushAsync();
    await flushAsync();
    expect(text(q('.aw-conv-item'))).toContain('Live reasoning session');

    const composer = q<HTMLTextAreaElement>('.aw-composer-input');
    setValue(composer, 'Audit live reasoning');
    await clickAct(q<HTMLButtonElement>('.aw-send-btn[aria-label="Send message"]'));
    await flushAsync();

    expect(streamRequests).toHaveLength(1);
    expect(streamRequests[0]).toMatchObject({
      message: 'Audit live reasoning',
      session_id: LIVE_SESSION.id,
    });
    expect(emit).toBeTruthy();
    expect(q('.aw-working.is-thinking')).toBeTruthy();
    expect(q('.aw-activity-item.is-thought.is-active')).toBeTruthy();

    await act(async () => {
      emit?.({ type: 'thought', content: 'Planning the audit' });
    });
    expect(text(q('.aw-activity-text'))).toContain('Planning the audit');
    expect(q('.aw-activity-item.is-thought.is-active')).toBeTruthy();

    await act(async () => {
      emit?.({ type: 'thinking', content: 'Inspecting tool policy' });
    });
    expect(q('.aw-activity-text').textContent).toContain(
      'Planning the audit\n\nInspecting tool policy',
    );

    await act(async () => {
      emit?.({
        type: 'tool_start',
        tool_id: 'web_search',
        tool_name: 'web_search',
        params: { query: 'audit' },
      });
    });
    expect(q('.aw-working.is-tools')).toBeTruthy();
    expect(text(q('.aw-working-label'))).toBe('Running tools…');
    expect(q('.aw-activity-item.is-thought').classList.contains('is-active')).toBe(false);
    expect(q('.aw-activity-body', q('.aw-activity-item.is-thought')).hidden).toBe(true);
    expect(q('.aw-activity-item.is-tool')).toBeTruthy();
    expect(text(q('.aw-activity-label', q('.aw-activity-item.is-tool')))).toContain('Explored');

    await act(async () => {
      emit?.({ type: 'tool_end', tool_id: 'web_search', status: 'done' });
      emit?.({ type: 'answer', content: 'Live reasoning answer' });
      emit?.({ type: 'answer', content: ' continued' });
    });
    expect(q('.aw-bubble-assistant.is-streaming')).toBeTruthy();
    expect(text(q('.aw-bubble-assistant.is-streaming'))).toContain(
      'Live reasoning answer continued',
    );
    expect(q('.aw-stream-caret')).toBeTruthy();
    expect(text(q('.aw-working-inline'))).toBe('Writing response…');
    expect(q('.aw-activity-body', q('.aw-activity-item.is-thought')).hidden).toBe(true);

    await act(async () => {
      resolveStream?.();
      await Promise.resolve();
    });
    await flushAsync();
    await flushAsync();

    expect(document.querySelector('.aw-working-inline')).toBeNull();
    expect(document.querySelector('.aw-stream-caret')).toBeNull();
    expect(document.querySelector('.aw-typing')).toBeNull();
    expect(appendMessages).toHaveBeenCalledTimes(1);
    const persisted = appendMessages.mock.calls[0]?.[1] as Array<Record<string, unknown>>;
    expect(persisted).toHaveLength(2);
    expect(persisted[1]).toMatchObject({
      role: 'assistant',
      content: 'Live reasoning answer continued',
    });

    const assistant = q('.aw-msg-assistant');
    expect(text(assistant)).toContain('Live reasoning answer continued');
    expect(assistant.querySelectorAll('.aw-activity-item.is-tool')).toHaveLength(1);
    expect(assistant.querySelectorAll('.aw-activity-status')).toHaveLength(0);
    const thoughtRow = q('.aw-activity-item.is-thought', assistant);
    expect(text(q('.aw-activity-label', thoughtRow))).toBe('Thought');
    expect(q('.aw-activity-body', thoughtRow).hidden).toBe(true);
    expect(q('.aw-activity-text', thoughtRow).textContent).toContain(
      'Planning the audit\n\nInspecting tool policy',
    );
    expect(findButton('Copy message', assistant)).toBeTruthy();
    expect(findButton('Redo response', assistant)).toBeTruthy();

    await clickAct(q('.aw-activity-row', thoughtRow));
    expect(q('.aw-activity-body', thoughtRow).hidden).toBe(false);
  });
});
