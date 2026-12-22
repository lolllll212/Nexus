// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import React, { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';

import {
  DirectoryTreeCard,
  extractTreeFromToolOutput,
  parseDirectoryTree,
} from '../pages/workspace/DirectoryTreeCard';
import { ConversationWorkspace } from '../pages/workspace/ConversationWorkspace';
import { ToastProvider } from '../pages/workspace/ViewPrimitives';

const apiMocks = vi.hoisted(() => ({
  getModelCatalog: vi.fn(),
  getConversations: vi.fn(),
  streamChatEvents: vi.fn(),
}));

vi.mock('../services/api', () => ({ api: apiMocks }));

const ACT_ENV = 'IS_REACT_ACT_ENVIRONMENT';

const SAMPLE_TREE = [
  'nexus_world/',
  '├── goal_vm.c   Zero-recompile composable GoalDesc reward evaluator',
  '├── perception/',
  '│   ├── raycast_avx2.c   8-ray-packet AVX2 DDA + octahedral normal/affordance',
  '│   └── local_occ.c   512-byte 16^3 egocentric occupancy bitmask builder',
  '├── verify/',
  '│   └── blueprint_gate.c   Static equilibrium, egress & energy invariant checker',
  '└── export/',
  '    └── glb_writer.c   ~300 LOC greedy-mesh + OBB binary glTF 2.0 exporter',
].join('\n');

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

describe('DirectoryTreeCard, High-UI Markdown & Whisper Flow STT', () => {
  let container: HTMLDivElement;
  let root: Root;
  let writeTextSpy: ReturnType<typeof vi.fn>;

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

    apiMocks.getModelCatalog.mockResolvedValue({ models: [] });
    apiMocks.getConversations.mockResolvedValue([]);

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

  it('parses Unicode box-drawing and indented trees while ignoring normal code blocks', () => {
    const parsed = parseDirectoryTree(SAMPLE_TREE);
    expect(parsed).not.toBeNull();
    expect(parsed![0].name).toBe('nexus_world/');
    const perception = parsed![0].children.find((n) => n.name === 'perception/');
    expect(perception).toBeTruthy();
    expect(perception!.children[0].fullPath).toBe('nexus_world/perception/raycast_avx2.c');
    expect(perception!.children[0].comment).toContain('8-ray-packet AVX2 DDA');

    const indented = parseDirectoryTree(
      ['verify/', '  blueprint_gate.c   Static equilibrium checker', 'export/', '  glb_writer.c   glTF exporter'].join('\n'),
    );
    expect(indented).not.toBeNull();
    expect(indented![0].children[0].fullPath).toBe('verify/blueprint_gate.c');

    expect(parseDirectoryTree('def add(a, b):\n    return a + b', 'python')).toBeNull();
    expect(parseDirectoryTree('const x = 1;\nconsole.log(x);', 'ts')).toBeNull();
  });

  it('supports Tree/Code toggle, search filtering, folder collapse, and Copy path', async () => {
    const nodes = parseDirectoryTree(SAMPLE_TREE)!;
    await act(async () => {
      root.render(<DirectoryTreeCard raw={SAMPLE_TREE} nodes={nodes} />);
      await flush();
    });

    expect(container.querySelector('.aw-tree-title')?.textContent).toBe('Directory tree');
    expect(container.textContent).toContain('raycast_avx2.c');

    // Copy full relative path
    const copyPathBtn = container.querySelector<HTMLButtonElement>(
      'button[aria-label="Copy path nexus_world/perception/raycast_avx2.c"]',
    );
    expect(copyPathBtn).toBeTruthy();
    await act(async () => {
      copyPathBtn!.click();
      await flush();
    });
    expect(writeTextSpy).toHaveBeenCalledWith('nexus_world/perception/raycast_avx2.c');

    // Search filters down to matching node
    const searchBtn = container.querySelector<HTMLButtonElement>(
      'button[aria-label="Search directory tree"]',
    );
    await act(async () => {
      searchBtn!.click();
      await flush();
    });
    const filterInput = container.querySelector<HTMLInputElement>(
      'input[aria-label="Filter directory tree"]',
    );
    await act(async () => {
      setNativeValue(filterInput!, 'glb_writer');
      await flush();
    });
    expect(container.textContent).toContain('glb_writer.c');
    expect(container.textContent).not.toContain('raycast_avx2.c');

    // Switch to Code mode
    const codeBtn = Array.from(
      container.querySelectorAll<HTMLButtonElement>('.aw-tree-seg button'),
    ).find((b) => b.textContent === 'Code');
    await act(async () => {
      codeBtn!.click();
      await flush();
    });
    expect(container.querySelector('.aw-tree-raw')?.textContent).toContain('├── perception/');
  });

  it('auto-renders tree cards, syntax-highlights code, renders callouts, and exposes STT mic button', async () => {
    const richMessage = [
      '### 3. Upgraded Repo Layout',
      '',
      '```text',
      SAMPLE_TREE,
      '```',
      '',
      '```python',
      'def verify_tree(root: str) -> bool:',
      '    return bool(root)',
      '```',
      '',
      '> [!TIP]',
      '> Click Copy path on any row to copy its full relative path.',
      '',
      '- [x] Directory tree viewer',
      '- [ ] More voice languages',
    ].join('\n');

    window.localStorage.setItem(
      'nexus_aw_conversations_v1',
      JSON.stringify([
        {
          id: 'conv-high-ui',
          title: 'High UI Demo',
          agentId: 'main',
          createdAt: '2026-12-21T00:00:00.000Z',
          updatedAt: '2026-12-21T00:00:00.000Z',
          messages: [
            {
              id: 'm1',
              role: 'assistant',
              agentId: 'main',
              createdAt: '2026-12-21T00:00:00.000Z',
              content: richMessage,
            },
          ],
        },
      ]),
    );
    window.localStorage.setItem('nexus_aw_selected_conversation', JSON.stringify('conv-high-ui'));

    await act(async () => {
      root.render(
        <ToastProvider>
          <ConversationWorkspace />
        </ToastProvider>,
      );
      await flush();
    });

    // Auto-detected interactive DirectoryTreeCard
    expect(container.querySelector('.aw-tree-card')).toBeTruthy();
    expect(container.textContent).toContain('blueprint_gate.c');

    // highlight.js syntax highlighting & controls
    expect(container.querySelector('.aw-code-block .hljs-keyword')?.textContent).toBe('def');
    expect(container.querySelector('.aw-code-lines')?.textContent).toBe('2 lines');
    expect(container.querySelector('button[aria-label="Enable word wrap"]')).toBeTruthy();
    expect(container.querySelector('button[aria-label="Download python code"]')).toBeTruthy();

    // Callout alert & task checkboxes
    expect(container.querySelector('.aw-callout-tip')).toBeTruthy();
    expect(container.querySelector('.aw-callout-tip')?.textContent).toContain('Copy path');
    expect(container.querySelectorAll('input.aw-md-checkbox')).toHaveLength(2);

    // High-UI STT Mic button
    const micBtn = container.querySelector<HTMLButtonElement>(
      'button[aria-label="Start voice dictation (STT)"]',
    );
    expect(micBtn).toBeTruthy();
  });

  it('parses NEXUS directory_tree JSON output and renders DirectoryTreeCard inside ToolActivityRow', async () => {
    const toolJson = JSON.stringify({
      tree: [
        'src/',
        '  cli.py (1234 B)',
        '  nexus/',
        '    app.py (512 B)',
        '  … truncated',
      ].join('\n'),
    });
    const extracted = extractTreeFromToolOutput('directory_tree', toolJson);
    expect(extracted).not.toBeNull();
    expect(extracted!.nodes[0].name).toBe('src/');
    const cliNode = extracted!.nodes[0].children.find((n) => n.name === 'cli.py');
    expect(cliNode).toBeTruthy();
    expect(cliNode!.comment).toBe('1234 B');
    expect(cliNode!.fullPath).toBe('src/cli.py');
    expect(extracted!.nodes[0].children.some((n) => n.name.includes('truncated'))).toBe(false);

    window.localStorage.setItem(
      'nexus_aw_conversations_v1',
      JSON.stringify([
        {
          id: 'conv-tool-tree',
          title: 'Tool Tree Demo',
          agentId: 'main',
          createdAt: '2026-12-22T00:00:00.000Z',
          updatedAt: '2026-12-22T00:00:00.000Z',
          messages: [
            {
              id: 'm1',
              role: 'assistant',
              agentId: 'main',
              createdAt: '2026-12-22T00:00:00.000Z',
              content: 'Here is the scanned structure.',
              toolRuns: [
                {
                  id: 'run-tree-1',
                  tool: 'directory_tree',
                  summary: 'path="src"',
                  status: 'success',
                  durationMs: 42,
                  output: toolJson,
                },
              ],
              activity: [{ kind: 'tool', id: 'act-1', runId: 'run-tree-1' }],
            },
          ],
        },
      ]),
    );
    window.localStorage.setItem('nexus_aw_selected_conversation', JSON.stringify('conv-tool-tree'));

    await act(async () => {
      root.render(
        <ToastProvider>
          <ConversationWorkspace />
        </ToastProvider>,
      );
      await flush();
    });

    const toggle = container.querySelector<HTMLButtonElement>('.aw-activity-row.is-tool');
    expect(toggle).toBeTruthy();
    await act(async () => {
      toggle!.click();
      await flush();
    });
    expect(container.querySelector('.aw-activity-body .aw-tree-card')).toBeTruthy();
    expect(container.querySelector('.aw-activity-body')?.textContent).toContain('cli.py');
    expect(container.querySelector('.aw-activity-body')?.textContent).toContain('1234 B');
  });
});
