// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import React, { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';

import { ConversationWorkspace } from '../pages/workspace/ConversationWorkspace';
import { ToastProvider } from '../pages/workspace/ViewPrimitives';

interface MockStreamCall {
  sessionId: string;
  onEvent: (event: Record<string, unknown>) => void;
  signal?: AbortSignal;
  resolve: () => void;
  aborted: boolean;
}

const mockStreams: MockStreamCall[] = [];

const apiMocks = vi.hoisted(() => ({
  getModelCatalog: vi.fn(),
  streamChatEvents: vi.fn(),
  appendMessages: vi.fn(),
  createConversation: vi.fn(),
  getConversations: vi.fn(),
  getConversation: vi.fn(),
}));

vi.mock('../services/api', () => ({ api: apiMocks }));

const ACT_ENV = 'IS_REACT_ACT_ENVIRONMENT';

async function flush(): Promise<void> {
  for (let i = 0; i < 6; i += 1) {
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

describe('Multi-session concurrent chat & portaled model picker', () => {
  let container: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    (globalThis as Record<string, unknown>)[ACT_ENV] = true;
    mockStreams.length = 0;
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
      },
    });
    container = document.createElement('div');
    document.body.appendChild(container);
    root = createRoot(container);
    vi.clearAllMocks();

    apiMocks.getConversations.mockResolvedValue({ conversations: [] });
    apiMocks.getConversation.mockRejectedValue(new Error('not found'));
    apiMocks.createConversation.mockImplementation(async (data: { session_id?: string; title?: string }) => ({
      id: data.session_id || 'srv-new',
      title: data.title || 'New conversation',
      created_at: new Date().toISOString(),
      updated_at: new Date().toISOString(),
    }));
    apiMocks.appendMessages.mockResolvedValue({});
    apiMocks.getModelCatalog.mockResolvedValue({
      models: [
        { id: 'auto', name: 'NEXUS Auto', provider: 'NEXUS', context_window: null, description: 'Auto router' },
        { id: 'qwen/qwen4-35b-a3b', name: 'Qwen4 35B A3B', provider: 'Qwen / NVIDIA NIM', context_window: 131072, description: 'Fast MoE' },
        { id: 'deepseek-ai/deepseek-v4.1-flash', name: 'Deepseek V4.1 Flash', provider: 'DeepSeek / NVIDIA NIM', context_window: 131072, description: 'Live free model' },
      ],
    });
    apiMocks.streamChatEvents.mockImplementation(
      (req: { session_id?: string }, onEvent: (ev: Record<string, unknown>) => void, signal?: AbortSignal) =>
        new Promise<void>((resolve) => {
          const call: MockStreamCall = {
            sessionId: req.session_id ?? 'unknown',
            onEvent,
            signal,
            resolve,
            aborted: false,
          };
          signal?.addEventListener('abort', () => {
            call.aborted = true;
            resolve();
          });
          mockStreams.push(call);
        }),
    );
  });

  afterEach(async () => {
    await act(async () => {
      root.unmount();
    });
    container.remove();
  });

  it('portals model picker to document.body, filters models, and selects a live free model', async () => {
    await act(async () => {
      root.render(
        <ToastProvider>
          <ConversationWorkspace routeSessionId="sesssion395u39u9r39u" />
        </ToastProvider>,
      );
      await flush();
    });

    const trigger = container.querySelector('.aw-model-btn') as HTMLButtonElement | null;
    expect(trigger).toBeTruthy();

    await act(async () => {
      trigger?.click();
      await flush();
    });

    const portalMenu = document.body.querySelector('.aw-model-menu.is-portal');
    expect(portalMenu).toBeTruthy();
    expect(container.contains(portalMenu)).toBe(false);

    const search = portalMenu?.querySelector('input[aria-label="Filter models"]') as HTMLInputElement;
    await act(async () => {
      setNativeValue(search, 'deepseek');
      await flush();
    });

    const options = Array.from(portalMenu?.querySelectorAll('.aw-model-option') ?? []);
    expect(options).toHaveLength(1);
    expect(options[0].textContent).toContain('Deepseek V4.1 Flash');

    await act(async () => {
      (options[0] as HTMLButtonElement).click();
      await flush();
    });

    expect(document.body.querySelector('.aw-model-menu.is-portal')).toBeNull();
    expect(trigger?.textContent).toContain('Deepseek V4.1 Flash');
  });

  it('handles deep-linked routeSessionId and sends concurrently across two sessions without aborting either', async () => {
    const onRouteSessionChange = vi.fn();
    await act(async () => {
      root.render(
        <ToastProvider>
          <ConversationWorkspace
            routeSessionId="sesssion395u39u9r39u"
            onRouteSessionChange={onRouteSessionChange}
          />
        </ToastProvider>,
      );
      await flush();
    });

    // Send message in session A (the deep-linked URL session)
    const composerA = container.querySelector('.aw-composer-input') as HTMLTextAreaElement;
    await act(async () => {
      setNativeValue(composerA, 'hello from session A');
      await flush();
    });
    const sendBtnA = container.querySelector('.aw-send-btn') as HTMLButtonElement;
    await act(async () => {
      sendBtnA.click();
      await flush();
    });

    expect(mockStreams).toHaveLength(1);
    expect(mockStreams[0].sessionId).toBe('sesssion395u39u9r39u');

    // Start new session B and send while session A is still streaming
    const newBtn = container.querySelector('.aw-new-conv-btn') as HTMLButtonElement;
    await act(async () => {
      newBtn.click();
      await flush();
    });
    expect(onRouteSessionChange).toHaveBeenCalled();

    const composerB = container.querySelector('.aw-composer-input') as HTMLTextAreaElement;
    await act(async () => {
      setNativeValue(composerB, 'hello from session B');
      await flush();
    });
    const sendBtnB = container.querySelector('.aw-send-btn') as HTMLButtonElement;
    await act(async () => {
      sendBtnB.click();
      await flush();
    });

    // Both streams stay active simultaneously — session A was NOT aborted!
    expect(mockStreams).toHaveLength(2);
    expect(mockStreams[0].aborted).toBe(false);
    expect(mockStreams[1].aborted).toBe(false);
    expect(container.querySelector('.aw-running-pill')?.textContent).toContain('2 running');

    // Stop session B only; session A keeps running and delivers its answer.
    const stopBtnB = container.querySelector('.aw-send-btn.is-stop') as HTMLButtonElement;
    await act(async () => {
      stopBtnB.click();
      await flush();
    });
    expect(mockStreams[1].aborted).toBe(true);
    expect(mockStreams[0].aborted).toBe(false);

    await act(async () => {
      mockStreams[0].onEvent({ type: 'answer', content: 'reply A arrived!' });
      mockStreams[0].resolve();
      await flush();
    });

    // Switch back to session A and confirm its streamed answer is rendered
    const convButtons = Array.from(container.querySelectorAll('.aw-conv-select'));
    const convAButton = convButtons.find((el) => /hello from session A/i.test(el.textContent ?? '')) as HTMLButtonElement;
    expect(convAButton).toBeTruthy();
    await act(async () => {
      convAButton.click();
      await flush();
    });
    expect(container.textContent).toContain('reply A arrived!');
  });
});
