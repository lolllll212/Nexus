// @vitest-environment jsdom
/**
 * Regression guards for the "Invalid hook call" crash in Nexus Chat.
 *
 * Root cause: `NexusAuroraBackground` called `useCallback` *inside* its
 * `useEffect` callback. Effect callbacks are not components, so React threw
 * "Invalid hook call" on every chat mount and the `ChatErrorBoundary` replaced
 * the whole page with the error card.
 *
 * These tests mount the real chat surface (not a mock of it) so a regression
 * fails here instead of shipping.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import React, { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';

import { NexusAuroraBackground } from '../components/NexusAuroraBackground';
import { ClaudeChatWorkspace } from '../components/ClaudeChatWorkspace';
import type { ChatCapabilities, ConversationalMessage, ModelCatalog } from '../types';
import type { VoicePreferences } from '../utils/voiceManager';

const ACT_ENV = 'IS_REACT_ACT_ENVIRONMENT';

// The workspace loads tools/approvals/metrics on mount. Stub the API module so
// the test stays hermetic and never touches the network.
vi.mock('../api', () => ({
  executeNexusTool: vi.fn(async () => ({ ok: true, result: {} })),
  fetchNexusTools: vi.fn(async () => []),
  fetchToolApprovals: vi.fn(async () => ({})),
  grantToolApprovals: vi.fn(async () => ({})),
}));

function makeContext2D() {
  const noop = () => {};
  return {
    clearRect: noop,
    beginPath: noop,
    closePath: noop,
    moveTo: noop,
    lineTo: noop,
    arc: noop,
    stroke: noop,
    fill: noop,
    save: noop,
    restore: noop,
    scale: noop,
    translate: noop,
    setTransform: noop,
    fillStyle: '',
    strokeStyle: '',
    lineWidth: 1,
  } as unknown as CanvasRenderingContext2D;
}

function installBrowserStubs() {
  // jsdom returns null from getContext(). The original bug was hidden behind
  // that early return, so a real context stub is mandatory.
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(makeContext2D());

  vi.stubGlobal(
    'matchMedia',
    vi.fn().mockImplementation((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  );

  vi.stubGlobal(
    'ResizeObserver',
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );

  vi.stubGlobal(
    'requestAnimationFrame',
    vi.fn(() => 1),
  );
  vi.stubGlobal('cancelAnimationFrame', vi.fn());
}

let root: Root | null = null;
let container: HTMLDivElement | null = null;

beforeEach(() => {
  (globalThis as Record<string, unknown>)[ACT_ENV] = true;
  installBrowserStubs();
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(() => {
  if (root) {
    act(() => root?.unmount());
    root = null;
  }
  container?.remove();
  container = null;
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  delete (globalThis as Record<string, unknown>)[ACT_ENV];
});

describe('NexusAuroraBackground', () => {
  it('mounts without an invalid hook call', () => {
    expect(() => {
      act(() => {
        root?.render(React.createElement(NexusAuroraBackground, { active: true }));
      });
    }).not.toThrow();

    expect(container?.querySelector('.nexus-aurora')).not.toBeNull();

    act(() => {
      root?.render(React.createElement(NexusAuroraBackground, { active: false }));
    });

    expect(container?.querySelectorAll('.nexus-aurora').length).toBe(1);
  });
});

describe('hook-violation detection harness', () => {
  it('catches useCallback inside useEffect (positive control)', () => {
    // If this control ever stops throwing, the test above is no longer proving
    // anything and must be revisited.
    const Broken = () => {
      React.useEffect(() => {
        // Deliberately illegal: hooks cannot be called from an effect body.
        // This is the positive control — the lint error is the point, so it is
        // suppressed here rather than fixed.
        // eslint-disable-next-line react-hooks/rules-of-hooks
        const cb = React.useCallback(() => {}, []);
        void cb;
      }, []);
      return React.createElement('div', null, 'broken');
    };

    expect(() => {
      act(() => {
        root?.render(React.createElement(Broken));
      });
    }).toThrow(/Invalid hook call/i);
  });
});

const modelCatalog: ModelCatalog = {
  models: [
    {
      id: 'nexus-default',
      name: 'NEXUS Default',
      provider: 'nexus',
      description: 'Default model',
      tags: [],
      context_window: 32768,
      speed: 'balanced',
      best_for: 'general',
      capabilities: ['chat'],
      is_active: true,
      source: 'nexus-default',
    },
  ],
  active_model: 'nexus-default',
  default_model: 'nexus-default',
  provider_status: 'live',
  has_api_key: true,
  capability_labels: {},
};

const capabilities: ChatCapabilities = {
  extendedThinking: true,
  artifacts: true,
  deepResearch: false,
  voiceReplies: false,
  memory: true,
  effort: 'auto',
  codingFocus: 'auto',
  toolChoice: 'auto',
};

const voicePreferences: VoicePreferences = { accent: 'en-US', voiceURI: null, rate: 1, pitch: 1 };

async function renderWorkspace(messages: ConversationalMessage[]): Promise<string> {
  const noop = () => {};
  const noopAsync = async () => {};
  await act(async () => {
    root?.render(
      React.createElement(ClaudeChatWorkspace, {
        messages,
        isStreaming: false,
        onClose: noop,
        onSendMessage: noop,
        onStopGeneration: noop,
        modelCatalog,
        selectedModelId: 'nexus-default',
        onModelChange: noop,
        capabilities,
        onCapabilitiesChange: noop,
        voicePreferences,
        onVoicePreferencesChange: noop,
        agentStatus: 'idle',
        onAgentStatusChange: noop,
        sessions: [],
        historySource: 'backend',
        currentSessionId: 'session-1',
        onRefreshHistory: noopAsync,
        onNewChat: noopAsync,
        onOpenSession: noopAsync,
        onRenameSession: noopAsync,
        onDeleteSession: noopAsync,
        onClearHistory: noopAsync,
      } as never),
    );
  });
  return container?.textContent || '';
}

function assistantMessage(overrides: Partial<ConversationalMessage> = {}): ConversationalMessage {
  return {
    id: 'a-stats',
    role: 'assistant',
    content: 'The fees page is in projects/dav-school-fees/index.html.',
    timestamp: new Date().toISOString(),
    ...overrides,
  };
}

describe('ClaudeChatWorkspace', () => {
  it('renders the full chat surface with an assistant message', async () => {
    const text = await renderWorkspace([
      {
        id: 'u1',
        role: 'user',
        content: 'Hello NEXUS',
        timestamp: new Date().toISOString(),
      },
      {
        id: 'a1',
        role: 'assistant',
        content: 'Here is a plan.\n\n```ts\nconst x = 1;\n```',
        thinking: 'Considered the options.\n\nPicked a plan.',
        timestamp: new Date().toISOString(),
        toolsUsed: ['edit_file'],
        model: 'nexus-default',
      },
    ]);

    // Real conversation content rendered.
    expect(text).toContain('Hello NEXUS');
    expect(text).toContain('Here is a plan.');
    expect(text).toContain('const x = 1;');
    // Thinking accordion rendered (collapsed, so the trace text is not printed).
    expect(text).toContain('Thinking');
    // The aurora backdrop is part of the workspace render tree — the component
    // that used to throw "Invalid hook call" on mount.
    expect(container?.querySelector('.nexus-aurora')).not.toBeNull();
    // The error boundary never took over the page.
    expect(text).not.toContain('hit a rendering error');
    expect(text).not.toContain('Invalid hook call');
  });

  it('shows the tokens and seconds of the turn that produced the message', async () => {
    const text = await renderWorkspace([
      assistantMessage({ tokens: 20800, elapsedSeconds: 7.3 }),
    ]);

    expect(text).toContain('20800 tok');
    expect(text).toContain('7.3s');
  });

  it('omits stats for turns with no measured usage instead of printing zeros', async () => {
    const text = await renderWorkspace([
      assistantMessage({ tokens: undefined, elapsedSeconds: undefined }),
    ]);

    expect(text).not.toContain(' tok');
    expect(text).not.toContain('0.0s');
  });
});
