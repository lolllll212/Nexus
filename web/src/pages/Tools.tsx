/**
 * Tools — the capabilities this instance actually exposes.
 *
 * The previous page invented a marketplace: mock "skills" with ratings, a
 * fake install/uninstall that POSTed `{action:'install'}` to
 * `/v1/tools/execute` (which expects `{tool_id, params}` and therefore failed
 * every time while showing a success toast), and category tiles derived from
 * nothing. The backend only offers three things: list, execute, and per-tool
 * metadata - plus admin-only tenant approvals for mutating tools. The page now
 * does exactly those, validates parameters against the tool's own schema, and
 * renders structured search/research results instead of only raw JSON.
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  Check,
  ChevronDown,
  Code2,
  ExternalLink,
  Filter,
  Play,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldCheck,
  Sparkles,
  Terminal,
  Wrench,
  X,
} from 'lucide-react';
import { api, ApiError, type Tool, type ToolApprovalInfo } from '@services/api';
import {
  EmptyState,
  ErrorState,
  LoadingState,
  Modal,
  Notice,
  PageHeader,
  Spinner,
} from '@components/ui';
import { ReaWorkbench } from '@components/ReaWorkbench';
import { formatNumber } from '@utils/format';
import './Tools.css';

type StatusFilter = 'all' | 'active' | 'pending';
type JsonRecord = Record<string, unknown>;

type ResultView = 'search' | 'research' | 'markdown' | 'fetch' | 'markdown-text';

interface ExecutionResult {
  toolName: string;
  response: { tool_id: string; result: unknown };
  raw: string;
}

/** Starter params so the built-in runner is usable without reading JSON docs. */
const TOOL_PARAM_PRESETS: Record<string, Record<string, unknown>> = {
  web_search: { query: '', max_results: 5 },
  web_markdown: { query: '', max_results: 5, fetch_pages: 1 },
  deep_research: { query: '', max_sources: 4 },
  web_fetch: { url: '', max_chars: 5000 },
  http_request: { url: '', method: 'GET' },
  calculator: { expression: '2 + 2' },
  rea: { command: 'capabilities' },
  blueprint_query: { query: '', k: 3 },
  blueprint_save: { title: '', goal: '' },
};

function asRecord(value: unknown): JsonRecord | null {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    ? (value as JsonRecord)
    : null;
}

const JSON_TYPE_LABELS: Record<string, string> = {
  string: 'a string',
  number: 'a number',
  integer: 'an integer',
  boolean: 'true or false',
  array: 'an array',
  object: 'an object',
};

function matchesJsonType(expected: string, value: unknown): boolean {
  switch (expected) {
    case 'string':
      return typeof value === 'string';
    case 'number':
      return typeof value === 'number' && Number.isFinite(value);
    case 'integer':
      return typeof value === 'number' && Number.isInteger(value);
    case 'boolean':
      return typeof value === 'boolean';
    case 'array':
      return Array.isArray(value);
    case 'object':
      return asRecord(value) !== null;
    case 'null':
      return value === null;
    default:
      return true;
  }
}

/**
 * Client-side mirror of the backend's schema checks so obvious mistakes are
 * reported before the request leaves the page. The backend remains the
 * authority (and still rejects anything it disagrees with).
 */
function validateToolParams(schema: unknown, params: JsonRecord): string[] {
  const root = asRecord(schema);
  if (!root) return [];
  const properties = asRecord(root.properties) ?? {};
  const required = Array.isArray(root.required)
    ? root.required.filter((item): item is string => typeof item === 'string')
    : [];
  const errors: string[] = [];

  for (const key of required) {
    if (!(key in params) || params[key] === undefined || params[key] === null) {
      errors.push(`Missing required field: ${key}.`);
    } else if (typeof params[key] === 'string' && (params[key] as string).trim() === '') {
      errors.push(`Field "${key}" cannot be empty.`);
    }
  }

  for (const [key, value] of Object.entries(params)) {
    const property = asRecord(properties[key]);
    if (!property) {
      errors.push(`Unexpected field: ${key}.`);
      continue;
    }
    if (value === undefined || value === null) continue;
    const expectedType = typeof property.type === 'string' ? property.type : null;
    if (expectedType && !matchesJsonType(expectedType, value)) {
      errors.push(`Field "${key}" must be ${JSON_TYPE_LABELS[expectedType] ?? expectedType}.`);
      continue;
    }
    if (Array.isArray(property.enum) && !property.enum.includes(value)) {
      errors.push(`Field "${key}" must be one of: ${property.enum.map(String).join(', ')}.`);
    }
    if (typeof value === 'number') {
      if (typeof property.minimum === 'number' && value < property.minimum) {
        errors.push(`Field "${key}" must be at least ${property.minimum}.`);
      }
      if (typeof property.maximum === 'number' && value > property.maximum) {
        errors.push(`Field "${key}" must be at most ${property.maximum}.`);
      }
    }
    if (expectedType === 'array' && Array.isArray(value)) {
      const items = asRecord(property.items);
      const itemType = typeof items?.type === 'string' ? items.type : null;
      if (itemType && value.some((item) => !matchesJsonType(itemType, item))) {
        errors.push(`Every item in "${key}" must be ${JSON_TYPE_LABELS[itemType] ?? itemType}.`);
      }
    }
  }
  return errors;
}

function schemaFieldSummary(schema: unknown): { required: string[]; optional: string[] } {
  const root = asRecord(schema);
  const properties = asRecord(root?.properties) ?? {};
  const required = Array.isArray(root?.required)
    ? root.required.filter((item): item is string => typeof item === 'string')
    : [];
  return {
    required,
    optional: Object.keys(properties).filter((name) => !required.includes(name)),
  };
}

function detectResultView(result: unknown): ResultView | null {
  const record = asRecord(result);
  if (!record) return null;
  const results = Array.isArray(record.results) ? record.results : null;
  const sources = Array.isArray(record.sources) ? record.sources : null;
  const pages = Array.isArray(record.pages) ? record.pages : null;
  const markdown = typeof record.markdown === 'string' ? record.markdown : null;
  const content = typeof record.content === 'string' ? record.content : null;

  if (sources && sources.length > 0) return 'research';
  if (pages && (pages.length > 0 || typeof record.markdown === 'string')) return 'markdown';
  if (results && results.length > 0) return 'search';
  if (content !== null && ('status' in record || 'final_url' in record)) return 'fetch';
  if (markdown && markdown.trim().length > 0) return 'markdown-text';
  return null;
}

function statusLabel(
  tool: Tool,
  approved: boolean,
): { text: string; tone: 'active' | 'pending' | 'off' } {
  if (tool.requires_approval) {
    return approved
      ? { text: 'Approved', tone: 'active' }
      : { text: 'Needs approval', tone: 'pending' };
  }
  const normalised = (tool.status ?? '').toLowerCase();
  if (normalised === 'active' || normalised === 'available' || normalised === 'ready') {
    return { text: 'Active', tone: 'active' };
  }
  if (normalised) return { text: normalised, tone: 'off' };
  return { text: 'Registered', tone: 'off' };
}

const SearchResultList: React.FC<{ items: JsonRecord[] }> = ({ items }) => (
  <ol className="tool-search-results">
    {items.map((item, index) => {
      const title = typeof item.title === 'string' && item.title ? item.title : 'Untitled result';
      const url = typeof item.url === 'string' ? item.url : '';
      const snippet = typeof item.snippet === 'string' ? item.snippet : '';
      return (
        <li key={`${url}-${index}`}>
          <div className="tool-search-result-head">
            {url ? (
              <a href={url} target="_blank" rel="noreferrer noopener">
                {title}
                <ExternalLink size={11} aria-hidden="true" />
              </a>
            ) : (
              <span>{title}</span>
            )}
          </div>
          {url && <span className="tool-search-result-url">{url}</span>}
          {snippet && <p>{snippet}</p>}
        </li>
      );
    })}
  </ol>
);

const ResultSummary: React.FC<{ view: ResultView; result: JsonRecord }> = ({ view, result }) => {
  const results = Array.isArray(result.results)
    ? result.results.filter((item): item is JsonRecord => asRecord(item) !== null)
    : [];
  const sources = Array.isArray(result.sources)
    ? result.sources.filter((item): item is JsonRecord => asRecord(item) !== null)
    : [];
  const pages = Array.isArray(result.pages)
    ? result.pages.filter((item): item is JsonRecord => asRecord(item) !== null)
    : [];
  const markdown = typeof result.markdown === 'string' ? result.markdown : '';
  const content = typeof result.content === 'string' ? result.content : '';
  const source = typeof result.source === 'string' ? result.source : '';
  const query = typeof result.query === 'string' ? result.query : '';

  if (view === 'search') {
    return (
      <div className="tool-result-structured">
        <div className="tool-result-meta">
          {source && (
            <span>
              source: <strong>{source}</strong>
            </span>
          )}
          {query && (
            <span>
              query: <strong>{query}</strong>
            </span>
          )}
          <span>
            <strong>{results.length}</strong> result{results.length === 1 ? '' : 's'}
          </span>
        </div>
        <SearchResultList items={results} />
      </div>
    );
  }

  if (view === 'research') {
    return (
      <div className="tool-result-structured">
        <div className="tool-result-meta">
          {query && (
            <span>
              query: <strong>{query}</strong>
            </span>
          )}
          {typeof result.source_count === 'number' && (
            <span>
              <strong>{result.source_count}</strong> source
              {result.source_count === 1 ? '' : 's'}
            </span>
          )}
          {typeof result.undated_count === 'number' && result.undated_count > 0 && (
            <span>
              <strong>{result.undated_count}</strong> undated
            </span>
          )}
          {typeof result.as_of === 'string' && (
            <span>
              as of <strong>{result.as_of}</strong>
            </span>
          )}
        </div>
        <ol className="tool-search-results">
          {sources.map((item, index) => {
            const title =
              typeof item.title === 'string' && item.title
                ? item.title
                : typeof item.url === 'string' && item.url
                  ? item.url
                  : `Source ${index + 1}`;
            const url = typeof item.url === 'string' ? item.url : '';
            const excerpt = typeof item.excerpt === 'string' ? item.excerpt : '';
            const published = typeof item.published === 'string' ? item.published : '';
            return (
              <li key={`${url}-${index}`}>
                <div className="tool-search-result-head">
                  {url ? (
                    <a href={url} target="_blank" rel="noreferrer noopener">
                      <span className="tool-result-index">{index + 1}.</span> {title}
                      <ExternalLink size={11} aria-hidden="true" />
                    </a>
                  ) : (
                    <span>
                      <span className="tool-result-index">{index + 1}.</span> {title}
                    </span>
                  )}
                  {published && <span className="tool-badge">{published}</span>}
                </div>
                {excerpt && <p>{excerpt}</p>}
              </li>
            );
          })}
        </ol>
        {markdown && (
          <details className="tool-schema">
            <summary>Evidence pack markdown</summary>
            <pre>{markdown}</pre>
          </details>
        )}
      </div>
    );
  }

  if (view === 'markdown') {
    const firstPage = pages[0];
    const title = typeof firstPage?.title === 'string' ? firstPage.title : '';
    const finalUrl =
      typeof firstPage?.final_url === 'string'
        ? firstPage.final_url
        : typeof result.url === 'string'
          ? result.url
          : '';
    return (
      <div className="tool-result-structured">
        <div className="tool-result-meta">
          {source && (
            <span>
              source: <strong>{source}</strong>
            </span>
          )}
          {query && (
            <span>
              query: <strong>{query}</strong>
            </span>
          )}
          {pages.length > 0 && (
            <span>
              <strong>{pages.length}</strong> page{pages.length === 1 ? '' : 's'}
            </span>
          )}
          {result.truncated === true && (
            <span className="tool-badge tool-badge--warn">truncated</span>
          )}
        </div>
        {title && <div className="tool-result-title">{title}</div>}
        {finalUrl && <div className="tool-search-result-url">{finalUrl}</div>}
        {results.length > 0 && <SearchResultList items={results} />}
        {markdown && <pre className="tool-markdown">{markdown}</pre>}
        {pages.length > 1 && (
          <details className="tool-schema">
            <summary>{pages.length} fetched pages</summary>
            <ul className="tool-page-list">
              {pages.map((page, index) => {
                const pageUrl =
                  typeof page.final_url === 'string'
                    ? page.final_url
                    : typeof page.url === 'string'
                      ? page.url
                      : '';
                const pageTitle =
                  typeof page.title === 'string' && page.title
                    ? page.title
                    : pageUrl || `Page ${index + 1}`;
                const status = typeof page.status === 'number' ? page.status : null;
                return (
                  <li key={`${pageUrl}-${index}`}>
                    {pageUrl ? (
                      <a href={pageUrl} target="_blank" rel="noreferrer noopener">
                        {pageTitle}
                      </a>
                    ) : (
                      pageTitle
                    )}
                    {status !== null && <span className="tool-badge">HTTP {status}</span>}
                  </li>
                );
              })}
            </ul>
          </details>
        )}
      </div>
    );
  }

  if (view === 'fetch') {
    const title = typeof result.title === 'string' ? result.title : '';
    const url =
      typeof result.final_url === 'string'
        ? result.final_url
        : typeof result.url === 'string'
          ? result.url
          : '';
    const status = typeof result.status === 'number' ? result.status : null;
    return (
      <div className="tool-result-structured">
        <div className="tool-result-meta">
          {status !== null && (
            <span>
              status: <strong>HTTP {status}</strong>
            </span>
          )}
          {result.truncated === true && (
            <span className="tool-badge tool-badge--warn">truncated</span>
          )}
        </div>
        {title && <div className="tool-result-title">{title}</div>}
        {url && <div className="tool-search-result-url">{url}</div>}
        {content && <pre className="tool-markdown">{content}</pre>}
      </div>
    );
  }

  return (
    <div className="tool-result-structured">
      <pre className="tool-markdown">{markdown}</pre>
    </div>
  );
};

const Tools: React.FC = () => {
  const [tools, setTools] = useState<Tool[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [approvals, setApprovals] = useState<ToolApprovalInfo[]>([]);
  const [approvalsAvailable, setApprovalsAvailable] = useState(false);
  const [approvalError, setApprovalError] = useState<string | null>(null);
  const [grantingId, setGrantingId] = useState<string | null>(null);
  const [grantErrors, setGrantErrors] = useState<Record<string, string>>({});

  const [query, setQuery] = useState('');
  const [category, setCategory] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all');

  const [running, setRunning] = useState<Tool | null>(null);
  const [paramsText, setParamsText] = useState('{}');
  const [executing, setExecuting] = useState(false);
  const [execError, setExecError] = useState<string | null>(null);
  const [execResult, setExecResult] = useState<ExecutionResult | null>(null);
  const [workbenchOpen, setWorkbenchOpen] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const approvalsRequest: Promise<{ items: ToolApprovalInfo[] | null; error: string | null }> =
        typeof api.getToolApprovals === 'function'
          ? api
              .getToolApprovals()
              .then((items) => ({ items, error: null }))
              .catch((err: unknown) => ({
                items: null,
                error:
                  err instanceof ApiError ? err.detail : 'Could not load tool approvals.',
              }))
          : Promise.resolve({ items: null, error: null });

      const [data, approvalState] = await Promise.all([api.getTools(), approvalsRequest]);
      setTools(data.tools);
      if (approvalState.items) {
        setApprovals(approvalState.items);
        setApprovalsAvailable(true);
        setApprovalError(null);
      } else {
        setApprovals([]);
        setApprovalsAvailable(false);
        setApprovalError(approvalState.error);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Could not load the tool registry.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const approvedIds = useMemo(
    () =>
      new Set(
        approvals.filter((item) => item.approved).map((item) => item.tool_id),
      ),
    [approvals],
  );

  const approvalGatedCount = useMemo(
    () => tools.filter((tool) => tool.requires_approval).length,
    [tools],
  );
  const approvedGatedCount = useMemo(
    () =>
      tools.filter((tool) => tool.requires_approval && approvedIds.has(tool.id)).length,
    [tools, approvedIds],
  );

  const categories = useMemo(() => {
    const counts = new Map<string, number>();
    for (const tool of tools) {
      const key = tool.category?.trim() || 'uncategorised';
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
    return Array.from(counts.entries())
      .map(([name, count]) => ({ name, count }))
      .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));
  }, [tools]);

  const filtered = useMemo(() => {
    const term = query.trim().toLowerCase();
    return tools.filter((tool) => {
      if (category && (tool.category?.trim() || 'uncategorised') !== category) return false;
      if (statusFilter === 'active') {
        const normalised = (tool.status ?? '').toLowerCase();
        if (!['active', 'available', 'ready'].includes(normalised)) return false;
      }
      if (
        statusFilter === 'pending' &&
        !(tool.requires_approval && !approvedIds.has(tool.id))
      ) {
        return false;
      }
      if (!term) return true;
      return (
        tool.name.toLowerCase().includes(term) ||
        tool.description.toLowerCase().includes(term) ||
        tool.category?.toLowerCase().includes(term) ||
        tool.tags.some((tag) => tag.toLowerCase().includes(term))
      );
    });
  }, [tools, query, category, statusFilter, approvedIds]);

  const openRunner = (tool: Tool) => {
    setRunning(tool);
    setExecError(null);
    setExecResult(null);
    setParamsText(JSON.stringify(TOOL_PARAM_PRESETS[tool.id] ?? {}, null, 2));
  };

  const closeRunner = () => {
    if (executing) return;
    setRunning(null);
    setExecError(null);
    setExecResult(null);
  };

  const resetPreset = () => {
    if (!running) return;
    setParamsText(JSON.stringify(TOOL_PARAM_PRESETS[running.id] ?? {}, null, 2));
    setExecError(null);
  };

  const handleGrant = async (toolId: string) => {
    if (typeof api.grantToolApprovals !== 'function') return;
    setGrantingId(toolId);
    setGrantErrors((previous) => {
      const next = { ...previous };
      delete next[toolId];
      return next;
    });
    try {
      const granted = await api.grantToolApprovals([toolId]);
      setApprovals((previous) => {
        const byId = new Map(previous.map((item) => [item.tool_id, item]));
        for (const item of granted ?? []) byId.set(item.tool_id, item);
        if (!byId.has(toolId)) {
          byId.set(toolId, { tool_id: toolId, action: `tool:${toolId}`, approved: true });
        }
        return Array.from(byId.values());
      });
      setApprovalsAvailable(true);
      setApprovalError(null);
    } catch (err) {
      setGrantErrors((previous) => ({
        ...previous,
        [toolId]: err instanceof ApiError ? err.detail : 'Could not grant approval.',
      }));
    } finally {
      setGrantingId(null);
    }
  };

  const handleExecute = async () => {
    if (!running) return;

    let params: Record<string, unknown>;
    try {
      const parsed = JSON.parse(paramsText || '{}');
      if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
        setExecError('Parameters must be a JSON object, for example {"query": "hello"}.');
        return;
      }
      params = parsed as Record<string, unknown>;
    } catch {
      setExecError('That is not valid JSON.');
      return;
    }

    const schemaErrors = validateToolParams(running.input_schema, params);
    if (schemaErrors.length > 0) {
      setExecError(`Parameters do not match this tool's schema: ${schemaErrors.join(' ')}`);
      return;
    }

    setExecuting(true);
    setExecError(null);
    setExecResult(null);
    try {
      const response = await api.executeTool(running.id, params);
      setExecResult({
        toolName: running.name,
        response,
        raw: JSON.stringify(response, null, 2),
      });
      // A successful run changes use_count / success_rate; refresh quietly.
      void load();
    } catch (err) {
      setExecError(err instanceof ApiError ? err.detail : 'The tool run failed.');
    } finally {
      setExecuting(false);
    }
  };

  const runningFields = schemaFieldSummary(running?.input_schema);
  const resultRecord = execResult ? asRecord(execResult.response.result) : null;
  const resultView = execResult ? detectResultView(execResult.response.result) : null;
  const resultError =
    resultRecord && typeof resultRecord.error === 'string' && resultRecord.error.trim()
      ? resultRecord.error.trim()
      : null;

  return (
    <div className="tools">
      <PageHeader
        title="Tools"
        subtitle={`${tools.length} tool${tools.length === 1 ? '' : 's'} registered on this instance. Tools are built in, not installed.`}
        actions={
          <>
            <button type="button" className="nx-btn" onClick={() => setWorkbenchOpen(true)}>
              <Terminal size={15} aria-hidden="true" />
              REA Workbench
            </button>
            <button type="button" className="nx-btn" onClick={() => void load()} disabled={loading}>
              <RefreshCw size={15} className={loading ? 'nx-spin' : undefined} aria-hidden="true" />
              Refresh
            </button>
          </>
        }
      />

      {error && <ErrorState message={error} onRetry={() => void load()} />}

      {approvalError && (
        <Notice tone="warning">
          Tool approvals are unavailable ({approvalError}) Approval-gated tools stay disabled
          until an admin API key grants them.
        </Notice>
      )}

      {approvalsAvailable && approvalGatedCount > 0 && (
        <div className="tools-approval-summary">
          <ShieldCheck size={14} aria-hidden="true" />
          <span>
            {approvedGatedCount} of {approvalGatedCount} approval-gated tool
            {approvalGatedCount === 1 ? '' : 's'} approved for this tenant.
          </span>
        </div>
      )}

      {loading && tools.length === 0 ? (
        <LoadingState label="Loading tools" rows={5} />
      ) : tools.length === 0 ? (
        <EmptyState
          title="No tools registered"
          description="The tool registry is empty. Self-generated tools appear here after the assistant creates and validates one."
          icon={<Wrench size={18} />}
        />
      ) : (
        <>
          <div className="tools-toolbar">
            <div className="tools-search">
              <Search size={15} aria-hidden="true" />
              <input
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Search tools by name, description, or tag"
                aria-label="Search tools"
              />
              {query && (
                <button
                  type="button"
                  className="tools-search-clear"
                  onClick={() => setQuery('')}
                  aria-label="Clear search"
                >
                  <X size={14} />
                </button>
              )}
            </div>

            <div className="tools-status" role="group" aria-label="Filter by status">
              {(['all', 'active', 'pending'] as StatusFilter[]).map((value) => (
                <button
                  key={value}
                  type="button"
                  className={`tools-status-btn${statusFilter === value ? ' active' : ''}`}
                  onClick={() => setStatusFilter(value)}
                >
                  {value === 'all' ? 'All' : value === 'active' ? 'Active' : 'Needs approval'}
                </button>
              ))}
            </div>
          </div>

          <div className="tools-layout">
            <nav className="tools-categories" aria-label="Tool categories">
              <div className="tools-categories-header">
                <Filter size={13} aria-hidden="true" />
                Categories
              </div>
              <button
                type="button"
                className={`category-item${category === null ? ' active' : ''}`}
                onClick={() => setCategory(null)}
              >
                <span>All tools</span>
                <span className="category-count">{tools.length}</span>
              </button>
              {categories.map((entry) => (
                <button
                  key={entry.name}
                  type="button"
                  className={`category-item${category === entry.name ? ' active' : ''}`}
                  onClick={() => setCategory(category === entry.name ? null : entry.name)}
                >
                  <span>{entry.name}</span>
                  <span className="category-count">{entry.count}</span>
                </button>
              ))}
            </nav>

            <section aria-label="Tool list" className="tools-main">
              {filtered.length === 0 ? (
                <EmptyState
                  title="No tools match"
                  description="Adjust the search term, category, or status filter."
                  icon={<Search size={18} />}
                  action={
                    <button
                      type="button"
                      className="nx-btn"
                      onClick={() => {
                        setQuery('');
                        setCategory(null);
                        setStatusFilter('all');
                      }}
                    >
                      Reset filters
                    </button>
                  }
                />
              ) : (
                <ul className="tools-grid">
                  {filtered.map((tool) => {
                    const approved = approvedIds.has(tool.id);
                    const status = statusLabel(tool, approved);
                    const runnable = !tool.requires_approval || approved;
                    const canGrant =
                      tool.requires_approval &&
                      !approved &&
                      approvalsAvailable &&
                      typeof api.grantToolApprovals === 'function';
                    return (
                      <li key={tool.id} className="tool-card">
                        <div className="tool-card-head">
                          <span className="tool-icon" aria-hidden="true">
                            <Wrench size={15} />
                          </span>
                          <div className="tool-heading">
                            <h3>{tool.name}</h3>
                            <span className="tool-category">{tool.category || 'uncategorised'}</span>
                          </div>
                          <span className={`tool-status tool-status--${status.tone}`}>
                            {status.tone === 'active' ? (
                              <Check size={11} aria-hidden="true" />
                            ) : (
                              <AlertTriangle size={11} aria-hidden="true" />
                            )}
                            {status.text}
                          </span>
                        </div>

                        <p className="tool-description">{tool.description || 'No description.'}</p>

                        <div className="tool-badges">
                          {tool.is_self_generated && (
                            <span className="tool-badge">
                              <Sparkles size={10} aria-hidden="true" />
                              self-generated
                            </span>
                          )}
                          {tool.requires_approval &&
                            (approved ? (
                              <span className="tool-badge tool-badge--approved">
                                <ShieldCheck size={10} aria-hidden="true" />
                                approved
                              </span>
                            ) : (
                              <span className="tool-badge tool-badge--warn">
                                <AlertTriangle size={10} aria-hidden="true" />
                                approval required
                              </span>
                            ))}
                          {tool.tags
                            .filter((tag) => tag !== tool.category)
                            .slice(0, 3)
                            .map((tag) => (
                              <span key={tag} className="tool-badge">
                                {tag}
                              </span>
                            ))}
                        </div>

                        <div className="tool-stats">
                          <span>
                            <strong>{formatNumber(tool.use_count)}</strong> runs
                          </span>
                          <span>
                            success{' '}
                            <strong>
                              {tool.use_count > 0
                                ? `${Math.round(tool.success_rate * 100)}%`
                                : '—'}
                            </strong>
                          </span>
                        </div>

                        {grantErrors[tool.id] && (
                          <div className="tool-inline-error" role="alert">
                            {grantErrors[tool.id]}
                          </div>
                        )}

                        <div className="tool-actions">
                          <button
                            type="button"
                            className="nx-btn"
                            onClick={() => openRunner(tool)}
                            disabled={!runnable}
                            title={
                              runnable
                                ? undefined
                                : tool.requires_approval
                                  ? approvalsAvailable
                                    ? 'Grant tenant approval for this tool before running it.'
                                    : 'This tool needs approval; an admin must grant it first.'
                                  : undefined
                            }
                          >
                            <Play size={13} aria-hidden="true" />
                            Run
                          </button>
                          {canGrant && (
                            <button
                              type="button"
                              className="nx-btn nx-btn--primary"
                              onClick={() => void handleGrant(tool.id)}
                              disabled={grantingId === tool.id}
                            >
                              {grantingId === tool.id ? (
                                <Spinner label="Granting approval" />
                              ) : (
                                <ShieldCheck size={13} aria-hidden="true" />
                              )}
                              {grantingId === tool.id ? 'Granting…' : 'Grant approval'}
                            </button>
                          )}
                          {tool.input_schema && (
                            <details className="tool-schema">
                              <summary>
                                <Code2 size={13} aria-hidden="true" />
                                Schema
                                <ChevronDown size={12} aria-hidden="true" />
                              </summary>
                              <pre>{JSON.stringify(tool.input_schema, null, 2)}</pre>
                            </details>
                          )}
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>
          </div>
        </>
      )}

      <Modal
        open={Boolean(running)}
        title={running ? `Run ${running.name}` : 'Run tool'}
        description={
          running
            ? running.requires_approval
              ? `Calls POST /v1/tools/execute. Tenant approval is granted for tool:${running.id}.`
              : 'Calls POST /v1/tools/execute with the JSON object below.'
            : undefined
        }
        onClose={closeRunner}
        size="md"
        footer={
          <>
            <button type="button" className="nx-btn" onClick={closeRunner} disabled={executing}>
              Close
            </button>
            <button
              type="button"
              className="nx-btn nx-btn--primary"
              onClick={() => void handleExecute()}
              disabled={executing}
            >
              {executing ? <Spinner label="Running" /> : <Play size={14} aria-hidden="true" />}
              {executing ? 'Running…' : 'Execute'}
            </button>
          </>
        }
      >
        <div className="nx-form">
          {execError && <Notice tone="danger">{execError}</Notice>}

          <div className="nx-field">
            <div className="tool-params-head">
              <label className="nx-field-label" htmlFor="tools-params-json">
                Parameters (JSON object)
              </label>
              <button
                type="button"
                className="nx-btn tool-preset-reset"
                onClick={resetPreset}
                disabled={executing}
              >
                <RotateCcw size={12} aria-hidden="true" />
                Reset preset
              </button>
            </div>
            <textarea
              id="tools-params-json"
              className="nx-input tool-params"
              value={paramsText}
              onChange={(event) => {
                setParamsText(event.target.value);
                if (execError) setExecError(null);
              }}
              rows={6}
              spellCheck={false}
            />
            {running?.input_schema && (
              <div className="tool-param-hint">
                {runningFields.required.length > 0 ? (
                  <span>
                    Required: <code>{runningFields.required.join(', ')}</code>
                  </span>
                ) : (
                  <span>No required fields.</span>
                )}
                {runningFields.optional.length > 0 && (
                  <span>
                    Optional: <code>{runningFields.optional.join(', ')}</code>
                  </span>
                )}
              </div>
            )}
          </div>

          {running?.input_schema && (
            <details className="tool-schema tool-schema--inline">
              <summary>Expected schema</summary>
              <pre>{JSON.stringify(running.input_schema, null, 2)}</pre>
            </details>
          )}

          {execResult && (
            <div className="tool-result">
              <span className="tool-result-label">Result · {execResult.toolName}</span>
              {resultError && <Notice tone="danger">{resultError}</Notice>}
              {resultView && resultRecord && (
                <ResultSummary view={resultView} result={resultRecord} />
              )}
              {resultView ? (
                <details className="tool-schema tool-result-raw">
                  <summary>Raw JSON</summary>
                  <pre>{execResult.raw}</pre>
                </details>
              ) : (
                <pre>{execResult.raw}</pre>
              )}
            </div>
          )}
        </div>
      </Modal>

      <ReaWorkbench isOpen={workbenchOpen} onClose={() => setWorkbenchOpen(false)} />
    </div>
  );
};

export default Tools;
