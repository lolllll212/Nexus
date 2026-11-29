/**
 * Tools — the capabilities this instance actually exposes.
 *
 * The previous page invented a marketplace: mock "skills" with ratings, a
 * fake install/uninstall that POSTed `{action:'install'}` to
 * `/v1/tools/execute` (which expects `{tool_id, params}` and therefore failed
 * every time while showing a success toast), and category tiles derived from
 * nothing. The backend only offers three things: list, execute, and per-tool
 * metadata. The page now does exactly those.
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  Check,
  ChevronDown,
  Code2,
  Filter,
  Play,
  RefreshCw,
  Search,
  Sparkles,
  Terminal,
  Wrench,
  X,
} from 'lucide-react';
import { api, ApiError, type Tool } from '@services/api';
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

/** Starter params so the built-in runner is usable without reading JSON docs. */
const TOOL_PARAM_PRESETS: Record<string, Record<string, unknown>> = {
  rea: { command: 'capabilities' },
  blueprint_query: { query: '', k: 3 },
  blueprint_save: { title: '', goal: '' },
};

function statusLabel(tool: Tool): { text: string; tone: 'active' | 'pending' | 'off' } {
  if (tool.requires_approval) return { text: 'Needs approval', tone: 'pending' };
  const normalised = (tool.status ?? '').toLowerCase();
  if (normalised === 'active' || normalised === 'available' || normalised === 'ready') {
    return { text: 'Active', tone: 'active' };
  }
  if (normalised) return { text: normalised, tone: 'off' };
  return { text: 'Registered', tone: 'off' };
}

const Tools: React.FC = () => {
  const [tools, setTools] = useState<Tool[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [query, setQuery] = useState('');
  const [category, setCategory] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all');

  const [running, setRunning] = useState<Tool | null>(null);
  const [paramsText, setParamsText] = useState('{}');
  const [executing, setExecuting] = useState(false);
  const [execError, setExecError] = useState<string | null>(null);
  const [execResult, setExecResult] = useState<string | null>(null);
  const [workbenchOpen, setWorkbenchOpen] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.getTools();
      setTools(data.tools);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Could not load the tool registry.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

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
      if (statusFilter === 'active' && !(tool.status === 'active' || tool.status === 'available')) {
        return false;
      }
      if (statusFilter === 'pending' && !tool.requires_approval) return false;
      if (!term) return true;
      return (
        tool.name.toLowerCase().includes(term) ||
        tool.description.toLowerCase().includes(term) ||
        tool.category?.toLowerCase().includes(term) ||
        tool.tags.some((tag) => tag.toLowerCase().includes(term))
      );
    });
  }, [tools, query, category, statusFilter]);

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

    setExecuting(true);
    setExecError(null);
    setExecResult(null);
    try {
      const response = await api.executeTool(running.id, params);
      setExecResult(JSON.stringify(response, null, 2));
      // A successful run changes use_count / success_rate; refresh quietly.
      void load();
    } catch (err) {
      setExecError(err instanceof ApiError ? err.detail : 'The tool run failed.');
    } finally {
      setExecuting(false);
    }
  };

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
                    const status = statusLabel(tool);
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
                          {tool.requires_approval && (
                            <span className="tool-badge tool-badge--warn">
                              <AlertTriangle size={10} aria-hidden="true" />
                              approval required
                            </span>
                          )}
                          {tool.tags.slice(0, 3).map((tag) => (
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

                        <div className="tool-actions">
                          <button
                            type="button"
                            className="nx-btn"
                            onClick={() => openRunner(tool)}
                            disabled={tool.requires_approval}
                            title={
                              tool.requires_approval
                                ? 'This tool needs approval before it can be run from the UI.'
                                : undefined
                            }
                          >
                            <Play size={13} aria-hidden="true" />
                            Run
                          </button>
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
            ? 'Calls POST /v1/tools/execute with the JSON object below.'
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

          <label className="nx-field">
            <span className="nx-field-label">Parameters (JSON object)</span>
            <textarea
              className="nx-input tool-params"
              value={paramsText}
              onChange={(event) => setParamsText(event.target.value)}
              rows={6}
              spellCheck={false}
            />
          </label>

          {running?.input_schema && (
            <details className="tool-schema tool-schema--inline">
              <summary>Expected schema</summary>
              <pre>{JSON.stringify(running.input_schema, null, 2)}</pre>
            </details>
          )}

          {execResult && (
            <div className="tool-result">
              <span className="tool-result-label">Result</span>
              <pre>{execResult}</pre>
            </div>
          )}
        </div>
      </Modal>

      <ReaWorkbench isOpen={workbenchOpen} onClose={() => setWorkbenchOpen(false)} />
    </div>
  );
};

export default Tools;
