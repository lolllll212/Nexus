/**
 * Static guard: React hooks must never be called from a non-component scope.
 *
 * This is the check that would have caught the Nexus Chat crash in seconds.
 * `NexusAuroraBackground` called `useCallback` inside its `useEffect` body, which
 * throws "Invalid hook call" the moment the chat page mounts — the runtime
 * component tests in `aurora-render.test.tsx` pin that specific case; this scan
 * covers the rest of the tree so the same mistake elsewhere fails fast.
 */
import { describe, expect, it } from 'vitest';
import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';

function findSrcDir(): string {
  const marker = join('__tests__', 'no-nested-hooks.test.ts');
  let dir = process.cwd();
  for (let i = 0; i < 6; i += 1) {
    if (existsSync(join(dir, 'src', marker))) return join(dir, 'src');
    if (existsSync(join(dir, marker))) return dir;
    const parent = dirname(dir);
    if (parent === dir) break;
    dir = parent;
  }
  throw new Error(`could not locate web/src from ${process.cwd()}`);
}

const HOOK_NAMES = [
  'useState',
  'useEffect',
  'useMemo',
  'useCallback',
  'useRef',
  'useReducer',
  'useContext',
  'useLayoutEffect',
  'useDeferredValue',
  'useTransition',
  'useId',
  'useSyncExternalStore',
  'useImperativeHandle',
  'useDebugValue',
  'useOptimistic',
];

const HOOK_RE = new RegExp(`\\b(${HOOK_NAMES.join('|')})\\s*\\(`, 'g');
const ITER_RE = /\.(map|forEach|filter|reduce|flatMap|some|every|find|findIndex|sort)\s*\(/g;

/** Blank out comments and string/template literals so bracket matching is reliable. */
function strip(src: string): string {
  let out = '';
  let i = 0;
  while (i < src.length) {
    const c = src[i];
    const d = src[i + 1];
    if (c === '/' && d === '/') {
      while (i < src.length && src[i] !== '\n') {
        out += ' ';
        i += 1;
      }
      continue;
    }
    if (c === '/' && d === '*') {
      out += '  ';
      i += 2;
      while (i < src.length && !(src[i] === '*' && src[i + 1] === '/')) {
        out += src[i] === '\n' ? '\n' : ' ';
        i += 1;
      }
      out += '  ';
      i += 2;
      continue;
    }
    if (c === "'" || c === '"' || c === '`') {
      const quote = c;
      out += ' ';
      i += 1;
      while (i < src.length) {
        if (src[i] === '\\') {
          out += '  ';
          i += 2;
          continue;
        }
        if (src[i] === quote) {
          out += ' ';
          i += 1;
          break;
        }
        out += src[i] === '\n' ? '\n' : ' ';
        i += 1;
      }
      continue;
    }
    out += c;
    i += 1;
  }
  return out;
}

function lineOf(src: string, idx: number): number {
  let line = 1;
  for (let i = 0; i < idx; i += 1) if (src[i] === '\n') line += 1;
  return line;
}

function matchBracket(src: string, openIdx: number): number {
  const open = src[openIdx];
  const close = open === '(' ? ')' : open === '[' ? ']' : '}';
  let depth = 0;
  for (let i = openIdx; i < src.length; i += 1) {
    if (src[i] === open) depth += 1;
    else if (src[i] === close) {
      depth -= 1;
      if (depth === 0) return i;
    }
  }
  return src.length - 1;
}

function collectFiles(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const p = join(dir, entry.name);
    if (entry.isDirectory()) {
      if (entry.name === 'node_modules' || entry.name === '__tests__') continue;
      collectFiles(p, out);
    } else if (/\.(tsx?|jsx?)$/.test(entry.name)) {
      out.push(p);
    }
  }
  return out;
}

function hooksIn(match: RegExpMatchArray | null): string[] {
  if (!match) return [];
  return [...new Set(match.map((h) => h.replace(/[\s(]/g, '')))];
}

describe('hooks are only called from component scope', () => {
  const root = findSrcDir();
  const files = collectFiles(root);

  it('finds files to scan', () => {
    expect(files.length).toBeGreaterThan(20);
  });

  it('has no hooks nested inside useEffect or useEffect-like bodies', () => {
    const violations: string[] = [];

    for (const file of files) {
      const src = strip(readFileSync(file, 'utf8'));
      const re = /\buseEffect\s*\(/g;
      let m: RegExpExecArray | null;
      while ((m = re.exec(src))) {
        const openIdx = src.indexOf('(', m.index);
        const body = src.slice(openIdx, matchBracket(src, openIdx));
        const hooks = hooksIn(body.match(HOOK_RE)).filter((h) => h !== 'useEffect');
        if (hooks.length) {
          violations.push(`${relative(root, file)}:${lineOf(src, m.index)} -> ${hooks.join(', ')}`);
        }
      }
    }

    expect(violations).toEqual([]);
  });

  it('has no hooks nested inside array iteration callbacks', () => {
    const violations: string[] = [];

    for (const file of files) {
      const src = strip(readFileSync(file, 'utf8'));
      const re = new RegExp(ITER_RE.source, 'g');
      let m: RegExpExecArray | null;
      while ((m = re.exec(src))) {
        const openIdx = src.indexOf('(', m.index);
        const body = src.slice(openIdx, matchBracket(src, openIdx));
        const hooks = hooksIn(body.match(HOOK_RE));
        if (hooks.length) {
          violations.push(`${relative(root, file)}:${lineOf(src, m.index)} -> ${hooks.join(', ')}`);
        }
      }
    }

    expect(violations).toEqual([]);
  });
});
