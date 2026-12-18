// @vitest-environment jsdom
/**
 * Developer workbench view tests.
 *
 * Mounts the real `DeveloperView` against a mocked API client, verifying:
 * - live engine status (unlimited mode, fast engine, native helper)
 * - explorer navigation/filtering, multi-tab open/close, dirty-close guard
 * - editor undo/redo via buttons + keyboard shortcuts, Tab indentation, save
 * - find/replace + Ctrl/Cmd+F + workspace search with clickable hits
 * - new file/folder, rename, delete dialogs with inline errors + approval flow
 * - Python/shell runners (output, exit codes, duration, 403 approval grants)
 * - approval list grants, shortcut reference modal, clipboard, truncation notice
 * - graceful degradation with a partial API client and status error recovery
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import React, { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';

import { DeveloperView } from '../pages/workspace/DeveloperView';
import { ToastProvider } from '../pages/workspace/ViewPrimitives';

const apiMocks = vi.hoisted(() => ({
  getDeveloperStatus: vi.fn(),
  listDeveloperFiles: vi.fn(),
  readDeveloperFile: vi.fn(),
  searchDeveloperFiles: vi.fn(),
  saveDeveloperFile: vi.fn(),
  deleteDeveloperFile: vi.fn(),
  createDeveloperDirectory: vi.fn(),
  moveDeveloperPath: vi.fn(),
  runDeveloperPython: vi.fn(),
  runDeveloperShell: vi.fn(),
  getToolApprovals: vi.fn(),
  grantToolApprovals: vi.fn(),
}));

vi.mock('../services/api', () => ({ api: apiMocks }));

const ACT_ENV = 'IS_REACT_ACT_ENVIRONMENT';

const SAMPLE_STATUS = {
  status: 'ok',
  workspace_root: 'C:/Users/ashut/Nexus',
  sandbox: {
    active_backend: 'fast',
    configured_backend: 'fast',
    fast_available: true,
    binary_path: '/usr/local/bin/nexus-fast-worker',
    workers: 4,
  },
  native_helper: {
    available: true,
    path: '/usr/local/bin/nexus-fast-helper',
    version: '1.2.3',
    parallelism: 8,
    unlimited: true,
  },
  unlimited_enabled: true,
};

const BOUNDED_STATUS = {
  status: 'ok',
  workspace_root: 'C:/workspace',
  sandbox: {
    active_backend: 'docker',
    configured_backend: 'docker',
    fast_available: false,
    binary_path: '',
    workers: 2,
  },
  native_helper: {
    available: false,
    path: null,
    version: '0.0.0',
    parallelism: 0,
    unlimited: false,
  },
  unlimited_enabled: false,
};

function rootListing() {
  return {
    path: '.',
    entries: [
      {
        name: 'src',
        path: 'src',
        type: 'dir',
        size: 0,
        extension: '',
        is_symlink: false,
        modified_at: '2026-01-06T12:00:00Z',
      },
      {
        name: 'README.md',
        path: 'README.md',
        type: 'file',
        size: 2048,
        extension: '.md',
        is_symlink: false,
        modified_at: '2026-01-06T12:00:00Z',
      },
    ],
    total_entries: 2,
  };
}

function srcListing() {
  return {
    path: 'src',
    entries: [
      {
        name: 'main.py',
        path: 'src/main.py',
        type: 'file',
        size: 512,
        extension: '.py',
        is_symlink: false,
        modified_at: '2026-01-06T12:00:00Z',
      },
    ],
    total_entries: 1,
  };
}

const README_CONTENT = '# NEXUS\n\nHello world\n';
const MAIN_CONTENT = 'def main():\n    print("hello")\n';

const APPROVALS = [
  { tool_id: 'run_shell', action: 'tool:run_shell', approved: false },
  { tool_id: 'write_file', action: 'tool:write_file', approved: true },
];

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
    (button) =>
      text(button) === label ||
      button.getAttribute('aria-label') === label ||
      button.getAttribute('title') === label,
  );
  if (!found) throw new Error(`Button not found: ${label}`);
  return found;
}

function modal(): HTMLElement {
  return q('.aw-modal');
}

let root: Root | null = null;
let container: HTMLDivElement | null = null;

async function mountView(): Promise<void> {
  if (!container) {
    container = document.createElement('div');
    document.body.appendChild(container);
  }
  if (!root) root = createRoot(container);
  await act(async () => {
    root?.render(
      React.createElement(ToastProvider, null, React.createElement(DeveloperView)),
    );
  });
  await flushAsync();
}

async function unmountView(): Promise<void> {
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

async function pressKey(target: EventTarget, init: KeyboardEventInit): Promise<void> {
  await act(async () => {
    target.dispatchEvent(
      new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init }),
    );
  });
}

function toastTexts(): string[] {
  return qa('.aw-toasts .aw-toast').map((toast) => text(toast));
}

function entryNamed(name: string, scope: ParentNode = document): HTMLButtonElement {
  const found = qa<HTMLButtonElement>('.aw-dev-entry', scope).find(
    (button) => text(button) === name || text(button).includes(name),
  );
  if (!found) throw new Error(`Entry not found: ${name}`);
  return found;
}

function editorTextarea(): HTMLTextAreaElement {
  return q<HTMLTextAreaElement>('textarea[data-dev-editor="true"]');
}

/* ── Fixture setup ───────────────────────────────────────────────────────── */

beforeEach(() => {
  (globalThis as Record<string, unknown>)[ACT_ENV] = true;
  document.body.innerHTML = '';

  for (const mock of Object.values(apiMocks)) mock.mockReset();

  apiMocks.getDeveloperStatus.mockResolvedValue(SAMPLE_STATUS);
  apiMocks.listDeveloperFiles.mockImplementation(async (path = '.') => {
    const normalized = String(path).replace(/\/+$/, '') || '.';
    if (normalized === 'src') return srcListing();
    if (normalized === '.') return rootListing();
    return { path: normalized, entries: [] };
  });
  apiMocks.readDeveloperFile.mockImplementation(async (path: string) => {
    const key = String(path);
    if (key === 'README.md') {
      return { path: key, content: README_CONTENT, truncated: false };
    }
    if (key === 'src/main.py') {
      return { path: key, content: MAIN_CONTENT, truncated: false };
    }
    return { path: key, content: `# ${key}\n`, truncated: false };
  });
  apiMocks.searchDeveloperFiles.mockResolvedValue({
    matches: [],
    files_scanned: 0,
    truncated: false,
  });
  apiMocks.saveDeveloperFile.mockResolvedValue({ path: 'README.md', bytes_written: 0 });
  apiMocks.deleteDeveloperFile.mockResolvedValue({ deleted: true });
  apiMocks.createDeveloperDirectory.mockResolvedValue({ created: true });
  apiMocks.moveDeveloperPath.mockResolvedValue({ moved: true });
  apiMocks.runDeveloperPython.mockResolvedValue({ output: '4\n', error: '', duration_ms: 42 });
  apiMocks.runDeveloperShell.mockResolvedValue({
    stdout: 'hi\n',
    stderr: '',
    returncode: 0,
    duration_ms: 12,
  });
  apiMocks.getToolApprovals.mockResolvedValue(APPROVALS);
  apiMocks.grantToolApprovals.mockImplementation(async (ids: string[]) =>
    ids.map((id) => ({ tool_id: id, action: `tool:${id}`, approved: true })),
  );
});

afterEach(async () => {
  await unmountView();
  container?.remove();
  container = null;
  document.body.innerHTML = '';
  vi.restoreAllMocks();
  delete (globalThis as Record<string, unknown>)[ACT_ENV];
});

/* ── Tests ───────────────────────────────────────────────────────────────── */

describe('DeveloperView', () => {
  it('renders engine status, explorer entries, tool approvals, and opens a file', async () => {
    await mountView();
    await flushAsync();

    expect(q('.aw-view.aw-dev-view')).toBeTruthy();
    expect(text(q('h1'))).toBe('Developer');

    // Engine status card: unlimited mode + fast fast-engine badges and foot.
    expect(q('.aw-dev-status-card')).toBeTruthy();
    expect(qa('.aw-dev-status-badges .aw-badge').map((badge) => text(badge))).toEqual([
      'Unlimited mode',
      'Fast engine ready',
    ]);
    const foot = text(q('.aw-dev-status-foot'));
    expect(foot).toContain('Configured backend fast');
    expect(foot).toContain('Fast engine available');
    expect(foot).toContain('Native helper 1.2.3 (8 slots)');
    expect(foot).toContain('Unlimited execution enabled');
    expect(qa('.aw-dev-status-card .aw-stat-label').map((el) => text(el))).toEqual([
      'Active sandbox',
      'Worker pool',
      'Native helper',
      'Workspace root',
    ]);
    expect(text(q('.aw-dev-status-card .aw-stat-card .aw-stat-value'))).toBe('fast');

    // Explorer listing from GET /v1/dev/files.
    expect(apiMocks.listDeveloperFiles).toHaveBeenCalledWith('.');
    expect(qa('.aw-dev-explorer .aw-dev-entry-name').map((el) => text(el))).toEqual([
      'src',
      'README.md',
    ]);
    expect(text(q('.aw-dev-explorer'))).toContain('Folder');

    // Tool approvals list.
    const rows = qa('.aw-dev-approval-row');
    expect(rows.map((row) => row.getAttribute('data-tool'))).toEqual(['run_shell', 'write_file']);
    const pendingRow = q('.aw-dev-approval-row[data-tool="run_shell"]');
    expect(text(pendingRow)).toContain('Pending');
    expect(findButton('Grant run_shell', pendingRow)).toBeTruthy();
    const approvedRow = q('.aw-dev-approval-row[data-tool="write_file"]');
    expect(text(approvedRow)).toContain('Approved');
    expect(qa('button', approvedRow).some((button) => text(button).includes('Grant'))).toBe(false);

    // Opening a file loads content into a tab and editor.
    await clickAct(entryNamed('README.md'));
    await flushAsync();
    expect(apiMocks.readDeveloperFile).toHaveBeenCalledWith('README.md');
    expect(editorTextarea().value).toBe(README_CONTENT);
    expect(qa('[role="tab"]').map((tab) => text(tab))).toEqual(['README.md']);
    expect(q('[role="tab"]').getAttribute('aria-selected')).toBe('true');
    expect(text(q('.aw-dev-editor-status'))).toContain('All changes saved');
    expect(text(q('.aw-dev-editor-status'))).toContain('Ln 1, Col 1');
    expect(findButton('Undo').disabled).toBe(true);
    expect(findButton('Redo').disabled).toBe(true);
    expect(findButton('Save file').disabled).toBe(true);
  });

  it('navigates folders, filters entries, manages tabs, and warns on dirty close', async () => {
    await mountView();
    await flushAsync();

    // Enter src directory.
    await clickAct(entryNamed('src', q('.aw-dev-explorer')));
    await flushAsync();
    expect(apiMocks.listDeveloperFiles).toHaveBeenLastCalledWith('src');
    expect(text(q('.aw-dev-crumb'))).toBe('src');
    expect(entryNamed('..', q('.aw-dev-explorer'))).toBeTruthy();

    // Open a nested file, then return to parent.
    await clickAct(entryNamed('main.py', q('.aw-dev-explorer')));
    await flushAsync();
    expect(apiMocks.readDeveloperFile).toHaveBeenCalledWith('src/main.py');
    expect(editorTextarea().value).toBe(MAIN_CONTENT);
    await clickAct(entryNamed('..', q('.aw-dev-explorer')));
    await flushAsync();
    expect(apiMocks.listDeveloperFiles).toHaveBeenLastCalledWith('.');
    expect(text(q('.aw-dev-crumb'))).toBe('Workspace root');

    // Filter the explorer by name and clear it.
    const filterInput = q<HTMLInputElement>('input[aria-label="Filter files"]');
    await setValue(filterInput, 'read');
    expect(qa('.aw-dev-explorer .aw-dev-entry-name').map((el) => text(el))).toEqual([
      'README.md',
    ]);
    await clickAct(q('.aw-dev-explorer .aw-search-clear'));
    expect(qa('.aw-dev-explorer .aw-dev-entry').length).toBe(2);

    // Open a second file -> two tabs, newest active.
    await clickAct(entryNamed('README.md', q('.aw-dev-explorer')));
    await flushAsync();
    await clickAct(entryNamed('src', q('.aw-dev-explorer')));
    await flushAsync();
    await clickAct(entryNamed('main.py', q('.aw-dev-explorer')));
    await flushAsync();
    expect(qa('[role="tab"]').map((tab) => text(tab))).toEqual(['main.py', 'README.md']);
    expect(qa('[role="tab"]')[0].getAttribute('aria-selected')).toBe('true');

    // Switch tabs.
    await clickAct(qa('[role="tab"]')[1]);
    expect(text(q('[role="tab"][aria-selected="true"]'))).toBe('README.md');
    expect(q('textarea[aria-label="Editing README.md"]')).toBeTruthy();

    // Closing a dirty tab discards content with a toast and selects the survivor.
    await setValue(editorTextarea(), 'changed');
    expect(text(q('.aw-dev-editor-status .aw-badge'))).toBe('Unsaved changes');
    await clickAct(q('button[aria-label="Close README.md"]'));
    await flushAsync();
    expect(qa('[role="tab"]').map((tab) => text(tab))).toEqual(['main.py']);
    expect(q('textarea[aria-label="Editing main.py"]')).toBeTruthy();
    expect(
      toastTexts().some((toast) => toast.includes('unsaved changes were discarded')),
    ).toBe(true);
  });

  it('edits with undo/redo buttons, keyboard shortcuts, Tab indentation, and saves', async () => {
    await mountView();
    await flushAsync();
    await clickAct(entryNamed('README.md'));
    await flushAsync();

    // Two edits create two undo steps.
    await setValue(editorTextarea(), 'v1');
    expect(text(q('.aw-dev-editor-status .aw-badge'))).toBe('Unsaved changes');
    expect(findButton('Undo').disabled).toBe(false);
    expect(findButton('Redo').disabled).toBe(true);
    expect(findButton('Save file').disabled).toBe(false);
    await setValue(editorTextarea(), 'v2');

    // Undo button.
    await clickAct(findButton('Undo'));
    expect(editorTextarea().value).toBe('v1');
    expect(findButton('Redo').disabled).toBe(false);

    // Ctrl+Z on the editor undoes the rest and restores "saved" state.
    await pressKey(editorTextarea(), { key: 'z', ctrlKey: true });
    expect(editorTextarea().value).toBe(README_CONTENT);
    expect(findButton('Undo').disabled).toBe(true);
    expect(findButton('Redo').disabled).toBe(false);
    expect(text(q('.aw-dev-editor-status .aw-badge'))).toBe('All changes saved');

    // Ctrl+Shift+Z and Ctrl+Y redo through the future stack.
    await pressKey(editorTextarea(), { key: 'z', ctrlKey: true, shiftKey: true });
    expect(editorTextarea().value).toBe('v1');
    await pressKey(editorTextarea(), { key: 'y', ctrlKey: true });
    expect(editorTextarea().value).toBe('v2');

    // Ctrl+Z inside a non-editor field is ignored.
    const searchInput = q<HTMLInputElement>('input[aria-label="Search workspace files"]');
    await setValue(searchInput, 'abc');
    await pressKey(searchInput, { key: 'z', ctrlKey: true });
    expect(editorTextarea().value).toBe('v2');

    // Save button sends content with syntax validation.
    apiMocks.saveDeveloperFile.mockResolvedValue({ path: 'README.md', bytes_written: 2048 });
    await setValue(editorTextarea(), 'saved content\n');
    await clickAct(findButton('Save file'));
    await flushAsync();
    expect(apiMocks.saveDeveloperFile).toHaveBeenLastCalledWith({
      path: 'README.md',
      content: 'saved content\n',
      validate: true,
    });
    expect(text(q('.aw-dev-editor-status .aw-badge'))).toBe('All changes saved');
    expect(findButton('Save file').disabled).toBe(true);
    expect(toastTexts().some((toast) => toast.includes('Saved README.md (2 KB).'))).toBe(true);

    // Ctrl/Cmd+S saves the active file.
    await setValue(editorTextarea(), 'saved again\n');
    await pressKey(editorTextarea(), { key: 's', ctrlKey: true });
    await flushAsync();
    expect(apiMocks.saveDeveloperFile).toHaveBeenCalledTimes(2);
    expect(apiMocks.saveDeveloperFile).toHaveBeenLastCalledWith({
      path: 'README.md',
      content: 'saved again\n',
      validate: true,
    });

    // Tab inserts two spaces at the cursor instead of moving focus.
    await setValue(editorTextarea(), 'body');
    await act(async () => {
      editorTextarea().focus();
      editorTextarea().setSelectionRange(0, 0);
    });
    await pressKey(editorTextarea(), { key: 'Tab' });
    expect(editorTextarea().value).toBe('  body');
  });

  it('supports find and replace, match counts, and Ctrl/Cmd+F', async () => {
    await mountView();
    await flushAsync();
    await clickAct(entryNamed('README.md'));
    await flushAsync();
    await setValue(editorTextarea(), 'one two one');

    await clickAct(findButton('Find & replace'));
    const findInput = q<HTMLInputElement>('input[aria-label="Find in file"]');
    const replaceInput = q<HTMLInputElement>('input[aria-label="Replace with"]');
    await setValue(findInput, 'one');
    expect(text(q('.aw-dev-match-count'))).toBe('2 matches');

    // Find next advances the selection across occurrences.
    await act(async () => {
      editorTextarea().setSelectionRange(0, 0);
    });
    await clickAct(findButton('Find next'));
    expect(editorTextarea().selectionStart).toBe(0);
    expect(editorTextarea().selectionEnd).toBe(3);
    await clickAct(findButton('Find next'));
    expect(editorTextarea().selectionStart).toBe(8);
    expect(editorTextarea().selectionEnd).toBe(11);

    // Replace one and then all.
    await setValue(replaceInput, '1');
    await clickAct(findButton('Replace'));
    expect(editorTextarea().value).toBe('one two 1');
    await clickAct(findButton('Replace all'));
    expect(editorTextarea().value).toBe('1 two 1');
    expect(toastTexts().some((toast) => toast.includes('Replaced 1 occurrence.'))).toBe(true);
    expect(text(q('.aw-dev-match-count'))).toBe('0 matches');

    // Close button and Ctrl/Cmd+F shortcut.
    await clickAct(q('button[aria-label="Close find and replace"]'));
    expect(document.querySelector('input[aria-label="Find in file"]')).toBeNull();
    await pressKey(document.body, { key: 'f', ctrlKey: true });
    expect(q('input[aria-label="Find in file"]')).toBeTruthy();
  });

  it('creates, renames, and deletes files and folders through dialogs with errors and approvals', async () => {
    await mountView();
    await flushAsync();

    apiMocks.saveDeveloperFile
      .mockRejectedValueOnce(new Error('disk full'))
      .mockResolvedValueOnce({ path: 'notes/todo.txt', bytes_written: 0 })
      .mockRejectedValueOnce(
        Object.assign(new Error('forbidden'), {
          status: 403,
          detail: {
            error: "Approval required for 'tool:write_file'",
            action: 'tool:write_file',
            approval_required: true,
          },
        }),
      )
      .mockResolvedValueOnce({ path: 'notes/todo.txt', bytes_written: 2048 });

    // New file: inline error keeps the modal open, retry succeeds and opens it.
    await clickAct(findButton('New file', q('.aw-dev-explorer')));
    expect(text(q('h2', modal()))).toBe('New file');
    await setValue(q<HTMLInputElement>('.aw-modal input[aria-label="File path"]'), 'notes/todo.txt');
    await clickAct(findButton('Create file', modal()));
    await flushAsync();
    expect(q('.aw-modal')).toBeTruthy();
    expect(text(q('.aw-modal [role="alert"]'))).toContain('disk full');
    expect(toastTexts().some((toast) => toast.includes('disk full'))).toBe(true);

    await clickAct(findButton('Create file', modal()));
    await flushAsync();
    expect(document.querySelector('.aw-modal')).toBeNull();
    expect(apiMocks.saveDeveloperFile.mock.calls[1][0]).toEqual({
      path: 'notes/todo.txt',
      content: '',
    });
    expect(toastTexts().some((toast) => toast.includes('Created notes/todo.txt.'))).toBe(true);
    expect(q('textarea[aria-label="Editing todo.txt"]')).toBeTruthy();

    // Saving triggers an approval-required 403; the pending banner grants it.
    await setValue(q<HTMLTextAreaElement>('textarea[aria-label="Editing todo.txt"]'), 'hello');
    await clickAct(findButton('Save file'));
    await flushAsync();
    const banner = q('.aw-dev-approval-banner');
    expect(text(banner)).toContain('Approval required for write_file');
    expect(text(banner)).toContain('tool:write_file');
    expect(toastTexts().some((toast) => toast.includes('Approval required: write_file'))).toBe(true);
    expect(text(q('.aw-dev-editor-status .aw-badge'))).toBe('Unsaved changes');

    await clickAct(findButton('Grant write_file approval', banner));
    await flushAsync();
    expect(apiMocks.grantToolApprovals).toHaveBeenCalledWith(['write_file']);
    expect(document.querySelector('.aw-dev-approval-banner')).toBeNull();
    expect(toastTexts().some((toast) => toast.includes('write_file approved.'))).toBe(true);

    await clickAct(findButton('Save file'));
    await flushAsync();
    expect(apiMocks.saveDeveloperFile.mock.calls[3][0]).toEqual({
      path: 'notes/todo.txt',
      content: 'hello',
      validate: true,
    });
    expect(toastTexts().some((toast) => toast.includes('Saved todo.txt (2 KB).'))).toBe(true);
    expect(text(q('.aw-dev-editor-status .aw-badge'))).toBe('All changes saved');

    // New folder dialog.
    await clickAct(findButton('New folder', q('.aw-dev-explorer')));
    expect(text(q('h2', modal()))).toBe('New folder');
    await setValue(q<HTMLInputElement>('.aw-modal input[aria-label="Folder path"]'), 'scripts');
    await clickAct(findButton('Create folder', modal()));
    await flushAsync();
    expect(apiMocks.createDeveloperDirectory).toHaveBeenCalledWith('scripts', true);
    expect(toastTexts().some((toast) => toast.includes('Created folder scripts.'))).toBe(true);
    expect(document.querySelector('.aw-modal')).toBeNull();

    // Rename / move dialog updates the tab and active path.
    await clickAct(q('button[aria-label="Rename or move file"]'));
    expect(text(q('h2', modal()))).toBe('Rename or move file');
    const newPathInput = q<HTMLInputElement>('.aw-modal input[aria-label="New path"]');
    expect(newPathInput.value).toBe('notes/todo.txt');
    await setValue(newPathInput, 'notes/done.txt');
    await clickAct(findButton('Move file', modal()));
    await flushAsync();
    expect(apiMocks.moveDeveloperPath).toHaveBeenCalledWith(
      'notes/todo.txt',
      'notes/done.txt',
      false,
    );
    expect(q('textarea[aria-label="Editing done.txt"]')).toBeTruthy();
    expect(toastTexts().some((toast) => toast.includes('Moved notes/todo.txt to notes/done.txt.'))).toBe(true);

    // Delete dialog removes the file and closes the tab.
    await clickAct(q('.aw-dev-editor-actions button[aria-label="Delete file"]'));
    expect(text(q('h2', modal()))).toBe('Delete file');
    expect(text(modal())).toContain('notes/done.txt');
    await clickAct(findButton('Delete file', modal()));
    await flushAsync();
    expect(apiMocks.deleteDeveloperFile).toHaveBeenCalledWith('notes/done.txt', true);
    expect(document.querySelector('.aw-modal')).toBeNull();
    expect(qa('[role="tab"]').length).toBe(0);
    expect(text(q('.aw-dev-editor-card .aw-empty h3'))).toBe('No file open');
    expect(toastTexts().some((toast) => toast.includes('Deleted notes/done.txt.'))).toBe(true);
  });

  it('runs Python code and shows stdout, stderr, exit codes, durations, and approvals', async () => {
    await mountView();
    await flushAsync();

    const pythonInput = q<HTMLTextAreaElement>('textarea[aria-label="Python code"]');
    expect(pythonInput.value).toContain("print('Hello from NEXUS')");
    await setValue(pythonInput, 'print(2 + 2)');
    await clickAct(findButton('Run Python', q('.aw-dev-runner')));
    await flushAsync();
    expect(apiMocks.runDeveloperPython).toHaveBeenCalledWith('print(2 + 2)', 30);
    expect(qa('.aw-dev-run-meta .aw-badge').map((badge) => text(badge))).toEqual([
      'Exit code 0',
      '42 ms',
    ]);
    expect(q('.aw-dev-stdout').textContent).toBe('4\n');
    expect(document.querySelector('pre[aria-label="Run stderr"]')).toBeNull();
    expect(toastTexts().some((toast) => toast.includes('Python finished in 42 ms.'))).toBe(true);

    // Non-zero exit through stdout/stderr shape.
    apiMocks.runDeveloperPython.mockResolvedValueOnce({
      stdout: '',
      stderr: 'boom',
      returncode: 2,
      duration_ms: 1500,
    });
    await clickAct(findButton('Run Python', q('.aw-dev-runner')));
    await flushAsync();
    expect(qa('.aw-dev-run-meta .aw-badge').map((badge) => text(badge))).toEqual([
      'Exit code 2',
      '1.50 s',
    ]);
    expect(q('.aw-dev-stderr').textContent).toBe('boom');
    expect(document.querySelector('pre[aria-label="Run stdout"]')).toBeNull();
    expect(toastTexts().some((toast) => toast.includes('Python exited with code 2.'))).toBe(true);

    // Payload-level approval_required shows the grant banner and clears on grant.
    apiMocks.runDeveloperPython.mockResolvedValueOnce({
      approval_required: true,
      error: 'Approval required for tool:run_python',
    });
    await clickAct(findButton('Run Python', q('.aw-dev-runner')));
    await flushAsync();
    const banner = q('.aw-dev-runner .aw-banner.is-warning');
    expect(text(banner)).toContain('Approval required for run_python');
    expect(text(banner)).toContain('Approval required for tool:run_python');
    await clickAct(findButton('Grant run_python approval', banner));
    await flushAsync();
    expect(apiMocks.grantToolApprovals).toHaveBeenCalledWith(['run_python']);
    expect(document.querySelector('.aw-dev-runner .aw-banner.is-warning')).toBeNull();
    expect(document.querySelector('.aw-dev-runner .aw-banner.is-error')).toBeNull();
  });

  it('requires an approval grant before shell execution and updates the approvals list', async () => {
    await mountView();
    await flushAsync();

    await clickAct(findButton('Shell', q('.aw-dev-runner')));
    const shellInput = q<HTMLInputElement>('input[aria-label="Shell command"]');
    expect(shellInput.value).toBe('echo hello');
    await setValue(shellInput, 'echo hi');

    // First attempt returns a structured 403 approval error.
    apiMocks.runDeveloperShell.mockRejectedValueOnce(
      Object.assign(new Error('Request failed with status code 403'), {
        status: 403,
        detail: JSON.stringify({
          error: "Approval required for 'tool:run_shell'.",
          action: 'tool:run_shell',
          approval_required: true,
        }),
      }),
    );
    await clickAct(findButton('Run shell', q('.aw-dev-runner')));
    await flushAsync();
    expect(apiMocks.runDeveloperShell).toHaveBeenCalledWith('echo hi', 30);
    const banner = q('.aw-dev-runner .aw-banner.is-warning');
    expect(text(banner)).toContain('Approval required for run_shell');
    expect(text(banner)).toContain('tool:run_shell');
    expect(text(banner)).toContain("Approval required for 'tool:run_shell'.");
    expect(
      toastTexts().some((toast) => toast.includes('Approval required to run shell commands.')),
    ).toBe(true);

    // Granting from the runner banner updates the approvals card.
    await clickAct(findButton('Grant run_shell approval', banner));
    await flushAsync();
    expect(apiMocks.grantToolApprovals).toHaveBeenCalledWith(['run_shell']);
    expect(document.querySelector('.aw-dev-runner .aw-banner.is-warning')).toBeNull();
    expect(document.querySelector('.aw-dev-runner .aw-banner.is-error')).toBeNull();
    expect(toastTexts().some((toast) => toast.includes('run_shell approved.'))).toBe(true);
    const shellRow = q('.aw-dev-approval-row[data-tool="run_shell"]');
    expect(text(shellRow)).toContain('Approved');
    expect(qa('button', shellRow).some((button) => text(button).includes('Grant'))).toBe(false);

    // Retry succeeds and shows stdout with exit code + duration.
    await clickAct(findButton('Run shell', q('.aw-dev-runner')));
    await flushAsync();
    expect(apiMocks.runDeveloperShell).toHaveBeenCalledTimes(2);
    expect(text(q('.aw-dev-run-meta'))).toContain('Shell: echo hi');
    expect(qa('.aw-dev-run-meta .aw-badge').map((badge) => text(badge))).toEqual([
      'Exit code 0',
      '12 ms',
    ]);
    expect(q('.aw-dev-stdout').textContent).toBe('hi\n');
    expect(
      toastTexts().some((toast) => toast.includes('Shell command finished in 12 ms.')),
    ).toBe(true);
  });

  it('searches workspace files, opens hits, and reports search failures', async () => {
    await mountView();
    await flushAsync();

    apiMocks.searchDeveloperFiles.mockResolvedValueOnce({
      matches: [
        { file: 'src/main.py', line: 2, text: '    print("hello")' },
        { file: 'README.md', line: 3, text: 'Hello world' },
      ],
      files_scanned: 12,
      truncated: true,
    });
    const searchInput = q<HTMLInputElement>('input[aria-label="Search workspace files"]');
    await setValue(searchInput, 'hello');
    await clickAct(findButton('Search files', q('.aw-dev-search-card')));
    await flushAsync();
    expect(apiMocks.searchDeveloperFiles).toHaveBeenCalledWith('hello', '.', '', 100);
    expect(text(q('.aw-dev-search-card'))).toContain('2 matches across 12 files (truncated)');
    const hits = qa('.aw-dev-search-hit');
    expect(hits.length).toBe(2);
    expect(text(hits[0])).toContain('src/main.py:2');
    expect(text(hits[0])).toContain('print("hello")');
    expect(text(hits[1])).toContain('README.md:3');

    await clickAct(hits[0]);
    await flushAsync();
    expect(apiMocks.readDeveloperFile).toHaveBeenCalledWith('src/main.py');
    expect(editorTextarea().value).toBe(MAIN_CONTENT);
    expect(qa('[role="tab"]').map((tab) => text(tab))).toEqual(['main.py']);

    apiMocks.searchDeveloperFiles.mockRejectedValueOnce(new Error('invalid regex'));
    await setValue(searchInput, '[');
    await clickAct(findButton('Search files', q('.aw-dev-search-card')));
    await flushAsync();
    expect(qa('.aw-dev-search-hit').length).toBe(0);
    const banner = q('.aw-dev-search-card .aw-banner.is-warning');
    expect(text(banner)).toContain('Search failed');
    expect(text(banner)).toContain('invalid regex');
  });

  it('shows shortcut reference, warns on truncated previews, and copies active content', async () => {
    await mountView();
    await flushAsync();

    apiMocks.readDeveloperFile.mockResolvedValueOnce({
      path: 'README.md',
      content: 'preview',
      truncated: true,
      total_lines: 500,
    });
    await clickAct(entryNamed('README.md'));
    await flushAsync();
    expect(editorTextarea().value).toBe('preview');
    const notice = q('.aw-dev-editor-card .aw-banner.is-warning');
    expect(text(notice)).toContain('Preview notice');
    expect(text(notice)).toContain('Preview truncated at 7 characters');

    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText },
    });
    await clickAct(q('button[aria-label="Copy file content"]'));
    await flushAsync();
    expect(writeText).toHaveBeenCalledWith('preview');
    expect(toastTexts().some((toast) => toast.includes('Copied README.md to the clipboard.'))).toBe(true);
    delete (navigator as unknown as { clipboard?: unknown }).clipboard;

    // Shortcut reference modal.
    await clickAct(findButton('Shortcuts', q('.aw-view-head')));
    const dialog = modal();
    expect(text(q('h2', dialog))).toBe('Keyboard shortcuts');
    const shortcutText = text(dialog);
    expect(shortcutText).toContain('Undo last editor change');
    expect(shortcutText).toContain('Redo undone change');
    expect(shortcutText).toContain('Save the active file');
    expect(shortcutText).toContain('Open find and replace');
    expect(shortcutText).toContain('Insert two spaces in the editor');
    expect(shortcutText).toContain('Close dialogs and menus');
    expect(qa('kbd', dialog).map((kbd) => text(kbd))).toEqual(
      expect.arrayContaining(['Ctrl/Cmd', 'Z', 'Shift', 'Y', 'S', 'F', 'Tab', 'Esc']),
    );
    await clickAct(findButton('Close', q('.aw-modal-foot', dialog)));
    expect(document.querySelector('.aw-modal')).toBeNull();

    // Escape closes overlay modals.
    await clickAct(findButton('Shortcuts', q('.aw-view-head')));
    expect(q('.aw-modal')).toBeTruthy();
    await act(async () => {
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    });
    expect(document.querySelector('.aw-modal')).toBeNull();
  });

  it('degrades gracefully when the API client lacks developer methods', async () => {
    const saved: Record<string, unknown> = { ...apiMocks };
    const mutable = apiMocks as unknown as Record<string, unknown>;
    for (const key of Object.keys(apiMocks)) mutable[key] = undefined;
    try {
      await mountView();
      await flushAsync();

      expect(q('.aw-view.aw-dev-view')).toBeTruthy();
      expect(text(q('.aw-view > .aw-banner.is-warning'))).toContain('Engine status unavailable');
      expect(text(q('.aw-view > .aw-banner.is-warning'))).toContain(
        'Engine status is unavailable in this client build.',
      );
      expect(qa('.aw-dev-status-badges .aw-badge').map((badge) => text(badge))).toEqual([
        'Bounded mode',
        'Fast engine unavailable',
      ]);

      expect(text(q('.aw-dev-explorer .aw-banner.is-warning'))).toContain('File list unavailable');
      expect(text(q('.aw-dev-explorer .aw-banner.is-warning'))).toContain(
        'Workspace file listing is unavailable in this client build.',
      );

      expect(text(q('.aw-dev-approvals-card'))).toContain(
        'Approval status is unavailable in this client build.',
      );
      expect(findButton('Refresh approvals').disabled).toBe(true);

      await clickAct(findButton('Run Python', q('.aw-dev-runner')));
      await flushAsync();
      expect(text(q('.aw-dev-runner .aw-banner.is-error'))).toContain(
        'Python execution is unavailable in this client build.',
      );

      await clickAct(findButton('Shell', q('.aw-dev-runner')));
      await clickAct(findButton('Run shell', q('.aw-dev-runner')));
      await flushAsync();
      expect(text(q('.aw-dev-runner .aw-banner.is-error'))).toContain(
        'Shell execution is unavailable in this client build.',
      );

      await setValue(
        q<HTMLInputElement>('input[aria-label="Search workspace files"]'),
        'hello',
      );
      await clickAct(findButton('Search files', q('.aw-dev-search-card')));
      await flushAsync();
      expect(text(q('.aw-dev-search-card .aw-banner.is-warning'))).toContain(
        'Workspace search is unavailable in this client build.',
      );

      await clickAct(findButton('New file', q('.aw-dev-explorer')));
      await setValue(
        q<HTMLInputElement>('.aw-modal input[aria-label="File path"]'),
        'new.txt',
      );
      await clickAct(findButton('Create file', modal()));
      await flushAsync();
      expect(q('.aw-modal')).toBeTruthy();
      expect(text(q('.aw-modal [role="alert"]'))).toContain(
        'Saving files is unavailable in this client build.',
      );
      await clickAct(findButton('Cancel', modal()));
      expect(document.querySelector('.aw-modal')).toBeNull();
    } finally {
      Object.assign(apiMocks, saved);
    }
  });

  it('shows bounded mode status and recovers from a failed status refresh', async () => {
    apiMocks.getDeveloperStatus.mockRejectedValueOnce(new Error('backend offline'));
    await mountView();
    await flushAsync();

    expect(text(q('.aw-view > .aw-banner.is-warning'))).toContain('Engine status unavailable');
    expect(text(q('.aw-view > .aw-banner.is-warning'))).toContain('backend offline');
    expect(qa('.aw-dev-status-badges .aw-badge').map((badge) => text(badge))).toEqual([
      'Bounded mode',
      'Fast engine unavailable',
    ]);

    apiMocks.getDeveloperStatus.mockResolvedValueOnce(BOUNDED_STATUS);
    const listCallsBefore = apiMocks.listDeveloperFiles.mock.calls.length;
    await clickAct(findButton('Refresh', q('.aw-view-head')));
    await flushAsync();
    expect(apiMocks.getDeveloperStatus).toHaveBeenCalledTimes(2);
    expect(apiMocks.listDeveloperFiles.mock.calls.length).toBeGreaterThan(listCallsBefore);
    expect(document.querySelector('.aw-view > .aw-banner.is-warning')).toBeNull();
    expect(qa('.aw-dev-status-badges .aw-badge').map((badge) => text(badge))).toEqual([
      'Bounded mode',
      'Fast engine unavailable',
    ]);
    const foot = text(q('.aw-dev-status-foot'));
    expect(foot).toContain('Configured backend docker');
    expect(foot).toContain('Fast engine unavailable');
    expect(foot).toContain('Native helper offline');
    expect(foot).toContain('Unlimited execution disabled');
    expect(text(q('.aw-dev-status-card'))).toContain('Configured: docker');
  });
});
