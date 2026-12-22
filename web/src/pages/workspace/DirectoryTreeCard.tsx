/**
 * High-UI interactive Directory Tree card.
 *
 * Parses ASCII/Unicode directory trees inside markdown fenced code blocks
 * (├── / └── / │   connectors OR indented folder/file listings with inline
 * comments) and renders a collapsible, searchable tree with:
 * - Tree | Code segmented switcher
 * - Live inline search (auto-expanding matching ancestor folders)
 * - Expand / Collapse all toggle
 * - Download & Copy raw tree buttons
 * - Extension-aware file icons + per-row hover "Copy path" action pill
 * - Floating scroll-to-bottom/top arrow pill when overflowing
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  ArrowDown,
  ArrowUp,
  Check,
  ChevronDown,
  ChevronRight,
  ChevronsDownUp,
  ChevronsUpDown,
  Code2,
  Copy,
  Download,
  File,
  FileJson,
  FileText,
  Folder,
  FolderOpen,
  Image as ImageIcon,
  Maximize2,
  Minimize2,
  Search,
  Settings,
  X,
} from 'lucide-react';
import { copyText, downloadTextFile } from './ViewPrimitives';

export interface DirectoryTreeNode {
  id: string;
  name: string;
  isDir: boolean;
  depth: number;
  comment: string;
  fullPath: string;
  children: DirectoryTreeNode[];
}

const KNOWN_ROOT_FILENAMES = new Set([
  'dockerfile',
  'makefile',
  'cmakelists.txt',
  'license',
  'readme',
  'cargo.toml',
  'cargo.lock',
  'pyproject.toml',
  '.gitignore',
  '.env',
  '.env.example',
]);

const FILE_EXT_RE = /\.[a-z0-9]{1,8}$/i;
const BOX_CONNECTOR_RE = /^([\s│|¦]*?)(?:├──|└──|├─|└─|\+--|\\--)\s*(.+)$/;
const COMMENT_SEP_RE = /^(\S+?)(?:\s{2,}(.+)|\s+(?:#|\/\/|—|–|-)\s*(.+))$/;

const PAREN_META_RE = /^(\S+)\s+(\([^)]{1,40}\))$/;

function splitNameAndComment(rawRest: string): { name: string; comment: string } {
  const trimmed = rawRest.trim();
  if (!trimmed) return { name: '', comment: '' };
  const parenMatch = trimmed.match(PAREN_META_RE);
  if (parenMatch) {
    return { name: parenMatch[1].trim(), comment: parenMatch[2].slice(1, -1).trim() };
  }
  const match = trimmed.match(COMMENT_SEP_RE);
  if (match) {
    const name = match[1].trim();
    const rawComment = (match[2] ?? match[3] ?? '').trim();
    const comment = rawComment.replace(/^(?:#|\/\/|—|–|-)\s*/, '').trim();
    return { name, comment };
  }
  const hashIdx = trimmed.indexOf(' #');
  if (hashIdx > 0) {
    return {
      name: trimmed.slice(0, hashIdx).trim(),
      comment: trimmed.slice(hashIdx + 2).trim(),
    };
  }
  const slashIdx = trimmed.indexOf(' //');
  if (slashIdx > 0) {
    return {
      name: trimmed.slice(0, slashIdx).trim(),
      comment: trimmed.slice(slashIdx + 3).trim(),
    };
  }
  return { name: trimmed, comment: '' };
}

function looksLikeEntryName(name: string): boolean {
  if (!name || name.length > 140) return false;
  if (name.endsWith('/')) return name.length > 1 && !name.includes('://');
  if (/[()[\]{}=;,"'`<>]/.test(name)) return false;
  const lower = name.toLowerCase();
  return KNOWN_ROOT_FILENAMES.has(lower) || FILE_EXT_RE.test(name);
}

function computePrefixDepth(prefix: string): number {
  const normalized = prefix.replace(/\t/g, '    ');
  // Every 4 chars of "│   " or "    " is one indent level; handle 2-3 char trees cleanly.
  if (!normalized) return 0;
  return Math.max(0, Math.floor(normalized.length / 4) + (normalized.length % 4 >= 2 ? 1 : 0));
}

export function isExplicitTreeLanguage(language: string): boolean {
  const norm = language.trim().toLowerCase();
  return norm === 'tree' || norm === 'dir' || norm === 'directory' || norm === 'filetree';
}

/**
 * Parse an ASCII/Unicode directory tree block into a nested node structure.
 * Returns `null` when the text does not look like a directory tree so regular
 * code blocks remain syntax-highlighted normally.
 */
export function parseDirectoryTree(
  raw: string,
  language = '',
): DirectoryTreeNode[] | null {
  const lines = raw
    .replace(/\r\n/g, '\n')
    .split('\n')
    .filter((l) => l.trim().length > 0 && !/^[│|\s]+$/.test(l) && !/^[….\s]*truncated$/i.test(l.trim()));

  if (lines.length < 2) return null;

  const explicitTree = isExplicitTreeLanguage(language);
  let connectorCount = 0;
  let dirCount = 0;
  const rawItems: Array<{ depth: number; name: string; isDir: boolean; comment: string }> = [];

  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    const boxMatch = line.match(BOX_CONNECTOR_RE);
    if (boxMatch) {
      connectorCount += 1;
      const depth = computePrefixDepth(boxMatch[1]) + 1;
      const { name, comment } = splitNameAndComment(boxMatch[2]);
      if (!name) continue;
      const isDir = name.endsWith('/');
      if (isDir) dirCount += 1;
      rawItems.push({ depth, name, isDir, comment });
      continue;
    }

    // Root header line (e.g., `nexus_world/` or `C:\path\repo`)
    const leadingSpaces = (line.match(/^(\s*)/)?.[1] ?? '').replace(/\t/g, '    ').length;
    const { name, comment } = splitNameAndComment(line.trim());
    if (i === 0 && leadingSpaces === 0 && name && !name.includes('  ')) {
      const rootLooksValid =
        explicitTree ||
        name.endsWith('/') ||
        name === '.' ||
        /^[a-zA-Z]:[\\/]/.test(name) ||
        /^[\w.-]+$/.test(name);
      if (rootLooksValid) {
        const isDir = name.endsWith('/') || !FILE_EXT_RE.test(name);
        if (isDir) dirCount += 1;
        rawItems.push({ depth: 0, name, isDir, comment });
        continue;
      }
    }

    // Indented non-connector listing (e.g. "  perception/" / "    raycast_avx2.c  desc")
    if (looksLikeEntryName(name)) {
      const isDir = name.endsWith('/');
      if (isDir) dirCount += 1;
      const depth = Math.max(0, Math.round(leadingSpaces / 2));
      rawItems.push({ depth, name, isDir, comment });
      continue;
    }

    // Unrecognized line: bail unless explicitly tagged as a tree language.
    if (!explicitTree) return null;
  }

  if (rawItems.length < 2) return null;
  if (!explicitTree && connectorCount < 2) {
    // Allow indented trees only when they clearly contain directories + multiple entries.
    if (dirCount < 1 || rawItems.length < 3) return null;
  }

  // Normalize minimum depth to 0 so trees without a root header start flush-left.
  const minDepth = Math.min(...rawItems.map((it) => it.depth));
  const roots: DirectoryTreeNode[] = [];
  const stack: DirectoryTreeNode[] = [];

  rawItems.forEach((item, idx) => {
    const depth = item.depth - minDepth;
    while (stack.length > 0 && stack[stack.length - 1].depth >= depth) {
      stack.pop();
    }
    const parent = stack[stack.length - 1];
    const cleanName = item.name.replace(/\/$/, '');
    const parentPath = parent ? parent.fullPath.replace(/\/$/, '') : '';
    const isRootDrive = /^[a-zA-Z]:[\\/]/.test(item.name);
    const fullPath = parentPath && !isRootDrive
      ? `${parentPath}/${cleanName}${item.isDir ? '/' : ''}`
      : `${cleanName}${item.isDir ? '/' : ''}`;

    const node: DirectoryTreeNode = {
      id: `node-${idx}-${cleanName}`,
      name: item.name,
      isDir: item.isDir,
      depth,
      comment: item.comment,
      fullPath,
      children: [],
    };
    if (parent) {
      parent.children.push(node);
    } else {
      roots.push(node);
    }
    if (item.isDir) {
      stack.push(node);
    }
  });

  // Promote any node that gained children into a directory.
  const promoteDirs = (nodes: DirectoryTreeNode[]) => {
    for (const n of nodes) {
      if (n.children.length > 0) {
        n.isDir = true;
        if (!n.name.endsWith('/')) n.name = `${n.name}/`;
        promoteDirs(n.children);
      }
    }
  };
  promoteDirs(roots);

  return roots;
}

/**
 * Extract a renderable DirectoryTreeCard payload from a NEXUS tool execution
 * output (supports JSON `{ "tree": "..." }` returned by `directory_tree` as
 * well as raw ASCII/Unicode trees).
 */
export function extractTreeFromToolOutput(
  tool: string,
  output: string,
): { raw: string; nodes: DirectoryTreeNode[] } | null {
  const trimmed = output.trim();
  if (!trimmed) return null;
  const isTreeTool = /directory_tree/i.test(tool);
  let candidate = trimmed;

  if (trimmed.startsWith('{')) {
    try {
      const parsed = JSON.parse(trimmed) as { tree?: unknown };
      if (typeof parsed.tree === 'string' && parsed.tree.trim()) {
        candidate = parsed.tree.trim();
      } else {
        return null;
      }
    } catch {
      return null;
    }
  } else if (!isTreeTool && !/[├└]/.test(trimmed)) {
    return null;
  }

  const nodes = parseDirectoryTree(candidate, isTreeTool ? 'tree' : '');
  return nodes ? { raw: candidate, nodes } : null;
}

function fileIconFor(name: string): React.ReactNode {
  const lower = name.toLowerCase();
  if (/\.(png|jpg|jpeg|webp|gif|svg|ico|bmp)$/.test(lower)) {
    return <ImageIcon size={14} className="aw-tree-icon is-image" aria-hidden="true" />;
  }
  if (/\.(json|ya?ml|toml|xml|lock)$/.test(lower)) {
    return <FileJson size={14} className="aw-tree-icon is-data" aria-hidden="true" />;
  }
  if (/\.(env|ini|cfg|conf)$/.test(lower) || lower === 'dockerfile' || lower === 'makefile') {
    return <Settings size={14} className="aw-tree-icon is-config" aria-hidden="true" />;
  }
  if (/\.(md|txt|rst|csv|log|pdf)$/.test(lower)) {
    return <FileText size={14} className="aw-tree-icon is-doc" aria-hidden="true" />;
  }
  if (/\.(c|h|cc|cpp|hpp|py|ts|tsx|js|jsx|mjs|cjs|rs|go|java|kt|cs|rb|php|sh|ps1|sql|css|html|ino)$/.test(lower)) {
    return <Code2 size={14} className="aw-tree-icon is-code" aria-hidden="true" />;
  }
  return <File size={14} className="aw-tree-icon" aria-hidden="true" />;
}

function collectStats(nodes: DirectoryTreeNode[]): { dirs: number; files: number; dirIds: string[] } {
  let dirs = 0;
  let files = 0;
  const dirIds: string[] = [];
  const walk = (list: DirectoryTreeNode[]) => {
    for (const n of list) {
      if (n.isDir) {
        dirs += 1;
        dirIds.push(n.id);
        walk(n.children);
      } else {
        files += 1;
      }
    }
  };
  walk(nodes);
  return { dirs, files, dirIds };
}

function filterTree(nodes: DirectoryTreeNode[], query: string): DirectoryTreeNode[] {
  const q = query.trim().toLowerCase();
  if (!q) return nodes;
  const walk = (list: DirectoryTreeNode[]): DirectoryTreeNode[] => {
    const out: DirectoryTreeNode[] = [];
    for (const n of list) {
      const selfMatches =
        n.name.toLowerCase().includes(q) ||
        n.comment.toLowerCase().includes(q) ||
        n.fullPath.toLowerCase().includes(q);
      const matchedChildren = n.children.length > 0 ? walk(n.children) : [];
      if (selfMatches || matchedChildren.length > 0) {
        out.push({
          ...n,
          children: selfMatches && matchedChildren.length === 0 ? n.children : matchedChildren,
        });
      }
    }
    return out;
  };
  return walk(nodes);
}

export interface DirectoryTreeCardProps {
  raw: string;
  nodes: DirectoryTreeNode[];
  title?: string;
}

export const DirectoryTreeCard: React.FC<DirectoryTreeCardProps> = ({
  raw,
  nodes,
  title = 'Directory tree',
}) => {
  const stats = useMemo(() => collectStats(nodes), [nodes]);
  const [mode, setMode] = useState<'tree' | 'code'>('tree');
  const [searchOpen, setSearchOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [collapsedIds, setCollapsedIds] = useState<Set<string>>(() => new Set());
  const [copiedRaw, setCopiedRaw] = useState(false);
  const [copiedPathId, setCopiedPathId] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [canScrollDown, setCanScrollDown] = useState(false);
  const [canScrollUp, setCanScrollUp] = useState(false);
  const bodyRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!expanded) return undefined;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setExpanded(false);
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [expanded]);

  const visibleNodes = useMemo(() => filterTree(nodes, query), [nodes, query]);
  const searching = query.trim().length > 0;
  const allCollapsed = stats.dirIds.length > 0 && collapsedIds.size >= stats.dirIds.length;

  const updateScrollState = useCallback(() => {
    const el = bodyRef.current;
    if (!el) return;
    setCanScrollDown(el.scrollTop + el.clientHeight < el.scrollHeight - 16);
    setCanScrollUp(el.scrollTop > 20);
  }, []);

  useEffect(() => {
    updateScrollState();
  }, [mode, visibleNodes, collapsedIds, updateScrollState]);

  const toggleDir = (id: string) => {
    setCollapsedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const toggleCollapseAll = () => {
    if (allCollapsed) {
      setCollapsedIds(new Set());
    } else {
      setCollapsedIds(new Set(stats.dirIds));
    }
  };

  const handleCopyRaw = async () => {
    const ok = await copyText(raw);
    if (!ok) return;
    setCopiedRaw(true);
    window.setTimeout(() => setCopiedRaw(false), 1600);
  };

  const handleCopyPath = async (node: DirectoryTreeNode) => {
    const ok = await copyText(node.fullPath);
    if (!ok) return;
    setCopiedPathId(node.id);
    window.setTimeout(() => {
      setCopiedPathId((curr) => (curr === node.id ? null : curr));
    }, 1500);
  };

  const handleDownload = () => {
    downloadTextFile('directory-tree.txt', raw, 'text/plain;charset=utf-8');
  };

  const renderRows = (list: DirectoryTreeNode[], level: number): React.ReactNode =>
    list.map((node) => {
      const isExpanded = searching || !collapsedIds.has(node.id);
      const isCopied = copiedPathId === node.id;
      return (
        <div key={node.id} className="aw-tree-group">
          <div
            className={`aw-tree-row${node.isDir ? ' is-dir' : ' is-file'}`}
            style={{ paddingLeft: `${12 + level * 20}px` }}
            role="treeitem"
            aria-expanded={node.isDir ? isExpanded : undefined}
          >
            {node.isDir ? (
              <button
                type="button"
                className="aw-tree-toggle"
                onClick={() => toggleDir(node.id)}
                aria-label={`${isExpanded ? 'Collapse' : 'Expand'} ${node.name}`}
              >
                {isExpanded ? (
                  <ChevronDown size={13} aria-hidden="true" />
                ) : (
                  <ChevronRight size={13} aria-hidden="true" />
                )}
              </button>
            ) : (
              <span className="aw-tree-spacer" aria-hidden="true" />
            )}

            <span className="aw-tree-label-wrap">
              {node.isDir ? (
                isExpanded ? (
                  <FolderOpen size={14} className="aw-tree-icon is-folder" aria-hidden="true" />
                ) : (
                  <Folder size={14} className="aw-tree-icon is-folder" aria-hidden="true" />
                )
              ) : (
                fileIconFor(node.name)
              )}
              <span className="aw-tree-name">{node.name}</span>
              {node.comment ? <span className="aw-tree-comment">{node.comment}</span> : null}
            </span>

            <button
              type="button"
              className={`aw-tree-copy-path${isCopied ? ' is-copied' : ''}`}
              onClick={() => void handleCopyPath(node)}
              aria-label={`Copy path ${node.fullPath}`}
            >
              {isCopied ? <Check size={11} aria-hidden="true" /> : <Copy size={11} aria-hidden="true" />}
              <span>{isCopied ? 'Copied' : 'Copy path'}</span>
            </button>
          </div>

          {node.isDir && isExpanded && node.children.length > 0 ? (
            <div className="aw-tree-children" role="group">
              {renderRows(node.children, level + 1)}
            </div>
          ) : null}
        </div>
      );
    });

  const cardEl = (
    <div className="aw-tree-card">
      <div className="aw-tree-head">
        <div className="aw-tree-title-group">
          <span className="aw-tree-title">{title}</span>
          <span className="aw-tree-stats">
            {stats.dirs} dirs · {stats.files} files
          </span>
        </div>

        <div className="aw-tree-actions">
          <div className="aw-tree-seg" role="group" aria-label="View mode">
            <button
              type="button"
              className={mode === 'tree' ? 'is-active' : undefined}
              onClick={() => setMode('tree')}
              aria-pressed={mode === 'tree'}
            >
              Tree
            </button>
            <button
              type="button"
              className={mode === 'code' ? 'is-active' : undefined}
              onClick={() => setMode('code')}
              aria-pressed={mode === 'code'}
            >
              Code
            </button>
          </div>

          <button
            type="button"
            className={`aw-tree-action-btn${searchOpen ? ' is-active' : ''}`}
            onClick={() => {
              setSearchOpen((prev) => !prev);
              if (searchOpen) setQuery('');
            }}
            aria-label="Search directory tree"
            title="Search directory tree"
          >
            <Search size={14} aria-hidden="true" />
          </button>

          {mode === 'tree' && stats.dirIds.length > 0 ? (
            <button
              type="button"
              className="aw-tree-action-btn"
              onClick={toggleCollapseAll}
              aria-label={allCollapsed ? 'Expand all folders' : 'Collapse all folders'}
              title={allCollapsed ? 'Expand all folders' : 'Collapse all folders'}
            >
              {allCollapsed ? (
                <ChevronsUpDown size={14} aria-hidden="true" />
              ) : (
                <ChevronsDownUp size={14} aria-hidden="true" />
              )}
            </button>
          ) : null}

          <button
            type="button"
            className="aw-tree-action-btn"
            onClick={handleDownload}
            aria-label="Download directory tree"
            title="Download directory tree"
          >
            <Download size={14} aria-hidden="true" />
          </button>

          <button
            type="button"
            className={`aw-tree-action-btn${copiedRaw ? ' is-copied' : ''}`}
            onClick={() => void handleCopyRaw()}
            aria-label={copiedRaw ? 'Directory tree copied' : 'Copy directory tree'}
            title={copiedRaw ? 'Copied' : 'Copy tree'}
          >
            {copiedRaw ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
          </button>

          <button
            type="button"
            className={`aw-tree-action-btn${expanded ? ' is-active' : ''}`}
            onClick={() => setExpanded((prev) => !prev)}
            aria-label={expanded ? 'Close fullscreen tree' : 'Expand directory tree'}
            title={expanded ? 'Close fullscreen (Esc)' : 'Expand fullscreen'}
          >
            {expanded ? <Minimize2 size={14} aria-hidden="true" /> : <Maximize2 size={14} aria-hidden="true" />}
          </button>
        </div>
      </div>

      {searchOpen ? (
        <div className="aw-tree-search">
          <Search size={13} aria-hidden="true" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filter files, folders, or descriptions…"
            aria-label="Filter directory tree"
            autoFocus
          />
          {query ? (
            <button
              type="button"
              onClick={() => setQuery('')}
              aria-label="Clear tree filter"
            >
              <X size={12} aria-hidden="true" />
            </button>
          ) : null}
        </div>
      ) : null}

      <div className="aw-tree-body-wrap">
        <div
          className="aw-tree-body"
          ref={bodyRef}
          onScroll={updateScrollState}
          role={mode === 'tree' ? 'tree' : undefined}
          aria-label={title}
        >
          {mode === 'code' ? (
            <pre className="aw-tree-raw">
              <code>{raw}</code>
            </pre>
          ) : visibleNodes.length === 0 ? (
            <div className="aw-tree-empty">No entries match “{query}”</div>
          ) : (
            renderRows(visibleNodes, 0)
          )}
        </div>

        {canScrollDown ? (
          <button
            type="button"
            className="aw-tree-scroll-btn"
            aria-label="Scroll tree down"
            onClick={() => {
              const el = bodyRef.current;
              if (!el) return;
              if (typeof el.scrollTo === 'function') {
                el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' });
              } else {
                el.scrollTop = el.scrollHeight;
              }
            }}
          >
            <ArrowDown size={13} aria-hidden="true" />
          </button>
        ) : canScrollUp ? (
          <button
            type="button"
            className="aw-tree-scroll-btn"
            aria-label="Scroll tree to top"
            onClick={() => {
              const el = bodyRef.current;
              if (!el) return;
              if (typeof el.scrollTo === 'function') {
                el.scrollTo({ top: 0, behavior: 'smooth' });
              } else {
                el.scrollTop = 0;
              }
            }}
          >
            <ArrowUp size={13} aria-hidden="true" />
          </button>
        ) : null}
      </div>
    </div>
  );

  if (expanded && typeof document !== 'undefined') {
    return createPortal(
      <div
        className="aw-scrim"
        role="presentation"
        onMouseDown={(e) => {
          if (e.target === e.currentTarget) setExpanded(false);
        }}
      >
        <div className="aw-expand-modal" role="dialog" aria-modal="true" aria-label={title}>
          {cardEl}
        </div>
      </div>,
      document.body,
    );
  }
  return cardEl;
};
