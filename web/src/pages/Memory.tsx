/**
 * Memory — semantic search over stored memories plus the knowledge graph.
 *
 * Rewritten because the previous page:
 *   - loaded stats/recent items only `if (organization)`, so a null org left it
 *     stuck on an empty frame forever;
 *   - pushed a debounce timer into a ref that was never cleared on unmount, so
 *     navigating away fired a `setState` on an unmounted component;
 *   - sent a `types`/`dateRange`/`projectId` filter object that the backend has
 *     no parameters for — the UI silently ignored what the operator selected;
 *   - rendered `storage_used_mb` under a "Storage" label that was computed from
 *     a hand-wavy byte count.
 *
 * The backend contract is narrow, so the page is narrow: `/v1/memory/search`
 * (query + limit), `/v1/memory/concepts` (limit), and the insights preset query
 * `insight OR decision OR learning`. Filters apply to the rows already returned
 * and say so.
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  BookOpen,
  Brain,
  Lightbulb,
  Loader2,
  Network,
  Search,
  Tag,
  X,
} from 'lucide-react';
import { api, ApiError, type Concept, type MemoryItem, type MemoryStats } from '@services/api';
import {
  EmptyState,
  ErrorState,
  LoadingState,
  PageHeader,
  Spinner,
} from '@components/ui';
import { formatNumber, formatRelativeTime, truncate } from '@utils/format';
import './Memory.css';

type Tab = 'search' | 'insights' | 'concepts';

const INSIGHT_QUERY = 'insight OR decision OR learning';
const SEARCH_DEBOUNCE_MS = 320;

const TYPE_LABEL: Record<string, string> = {
  conversation: 'Conversation',
  insight: 'Insight',
  fact: 'Fact',
  code: 'Code',
  decision: 'Decision',
};

const Memory: React.FC = () => {
  const [tab, setTab] = useState<Tab>('search');

  const [query, setQuery] = useState('');
  const [results, setResults] = useState<MemoryItem[]>([]);
  const [searchedFor, setSearchedFor] = useState('');
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [typeFilter, setTypeFilter] = useState<string | null>(null);

  const [insights, setInsights] = useState<MemoryItem[]>([]);
  const [insightsLoading, setInsightsLoading] = useState(true);
  const [insightsError, setInsightsError] = useState<string | null>(null);

  const [concepts, setConcepts] = useState<Concept[]>([]);
  const [conceptsLoading, setConceptsLoading] = useState(true);
  const [conceptsError, setConceptsError] = useState<string | null>(null);

  const [stats, setStats] = useState<MemoryStats | null>(null);

  const [selected, setSelected] = useState<MemoryItem | null>(null);

  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Monotonic id so a slow response cannot overwrite a newer one.
  const requestIdRef = useRef(0);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      if (debounceRef.current) clearTimeout(debounceRef.current);
    };
  }, []);

  const loadStats = useCallback(async () => {
    try {
      const data = await api.getMemoryStats();
      if (mountedRef.current) setStats(data);
    } catch {
      // Stats are decorative; the panels below already surface real errors.
      if (mountedRef.current) setStats(null);
    }
  }, []);

  const loadInsights = useCallback(async () => {
    setInsightsLoading(true);
    setInsightsError(null);
    try {
      const data = await api.searchMemory(INSIGHT_QUERY, { limit: 40 });
      if (!mountedRef.current) return;
      setInsights(data.items);
    } catch (err) {
      if (!mountedRef.current) return;
      setInsightsError(
        err instanceof ApiError ? err.detail : 'Could not load insights from memory.'
      );
    } finally {
      if (mountedRef.current) setInsightsLoading(false);
    }
  }, []);

  const loadConcepts = useCallback(async () => {
    setConceptsLoading(true);
    setConceptsError(null);
    try {
      const data = await api.getConcepts(100);
      if (!mountedRef.current) return;
      setConcepts(data);
    } catch (err) {
      if (!mountedRef.current) return;
      setConceptsError(
        err instanceof ApiError ? err.detail : 'Could not load the knowledge graph.'
      );
    } finally {
      if (mountedRef.current) setConceptsLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadStats();
    void loadInsights();
    void loadConcepts();
  }, [loadStats, loadInsights, loadConcepts]);

  const runSearch = useCallback(async (raw: string) => {
    const term = raw.trim();
    const requestId = ++requestIdRef.current;

    if (!term) {
      setResults([]);
      setSearchedFor('');
      setSearchError(null);
      setSearching(false);
      return;
    }

    setSearching(true);
    setSearchError(null);
    try {
      const data = await api.searchMemory(term, { limit: 25 });
      if (!mountedRef.current || requestId !== requestIdRef.current) return;
      setResults(data.items);
      setSearchedFor(term);
    } catch (err) {
      if (!mountedRef.current || requestId !== requestIdRef.current) return;
      setResults([]);
      setSearchError(err instanceof ApiError ? err.detail : 'The search request failed.');
    } finally {
      if (mountedRef.current && requestId === requestIdRef.current) setSearching(false);
    }
  }, []);

  // Debounce keystrokes and cancel the pending timer on unmount / teardown.
  useEffect(() => {
    if (debounceRef.current) clearTimeout(debounceRef.current);

    if (!query.trim()) {
      void runSearch('');
      return;
    }

    debounceRef.current = setTimeout(() => {
      void runSearch(query);
    }, SEARCH_DEBOUNCE_MS);

    return () => {
      if (debounceRef.current) clearTimeout(debounceRef.current);
    };
  }, [query, runSearch]);

  const visibleResults = useMemo(() => {
    if (!typeFilter) return results;
    return results.filter((item) => item.type === typeFilter);
  }, [results, typeFilter]);

  const availableTypes = useMemo(() => {
    const seen = new Set<string>();
    for (const item of results) seen.add(item.type);
    return Array.from(seen);
  }, [results]);

  const clearSearch = () => {
    setQuery('');
    setTypeFilter(null);
    requestIdRef.current += 1;
    setResults([]);
    setSearchedFor('');
    setSearchError(null);
  };

  const tabs: { id: Tab; label: string; icon: React.ComponentType<{ size?: number }>; count?: number }[] =
    [
      { id: 'search', label: 'Search', icon: Search },
      { id: 'insights', label: 'Insights', icon: Lightbulb, count: insights.length },
      { id: 'concepts', label: 'Concepts', icon: Network, count: concepts.length },
    ];

  const renderItem = (item: MemoryItem) => (
    <li key={item.id} className="memory-item">
      <button type="button" className="memory-item-button" onClick={() => setSelected(item)}>
        <span className="memory-type" data-type={item.type}>
          {TYPE_LABEL[item.type] ?? item.type}
        </span>
        <span className="memory-item-body">
          <span className="memory-title">{item.title}</span>
          <span className="memory-snippet">{truncate(item.content, 180)}</span>
          <span className="memory-meta">
            <span>{formatRelativeTime(item.updated_at)}</span>
            {item.relevance_score !== undefined && (
              <span className="memory-score">
                relevance {(item.relevance_score * 100).toFixed(0)}%
              </span>
            )}
            {item.tags.length > 0 && (
              <span className="memory-tags">
                {item.tags.slice(0, 3).map((tag) => (
                  <span key={tag} className="memory-tag">
                    <Tag size={10} aria-hidden="true" />
                    {tag}
                  </span>
                ))}
              </span>
            )}
          </span>
        </span>
      </button>
    </li>
  );

  return (
    <div className="memory">
      <PageHeader
        title="Memory"
        subtitle="Everything this instance has retained: stored memories, distilled insights, and graph concepts."
      />

      <section className="memory-stats" aria-label="Memory totals">
        <div className="memory-stat">
          <span className="memory-stat-icon" aria-hidden="true">
            <Brain size={17} />
          </span>
          <div>
            <span className="memory-stat-value">{formatNumber(stats?.total_items ?? 0)}</span>
            <span className="memory-stat-label">Memory hits</span>
          </div>
        </div>
        <div className="memory-stat">
          <span className="memory-stat-icon" aria-hidden="true">
            <Network size={17} />
          </span>
          <div>
            <span className="memory-stat-value">{formatNumber(stats?.total_concepts ?? 0)}</span>
            <span className="memory-stat-label">Graph concepts</span>
          </div>
        </div>
        <div className="memory-stat">
          <span className="memory-stat-icon" aria-hidden="true">
            <BookOpen size={17} />
          </span>
          <div>
            <span className="memory-stat-value">
              {formatNumber(stats?.total_conversations ?? 0)}
            </span>
            <span className="memory-stat-label">Source sessions</span>
          </div>
        </div>
        <div className="memory-stat">
          <span className="memory-stat-icon" aria-hidden="true">
            <Lightbulb size={17} />
          </span>
          <div>
            <span className="memory-stat-value">{formatNumber(insights.length)}</span>
            <span className="memory-stat-label">Insights</span>
          </div>
        </div>
      </section>

      <div className="memory-tabs" role="tablist" aria-label="Memory views">
        {tabs.map((entry) => {
          const Icon = entry.icon;
          return (
            <button
              key={entry.id}
              type="button"
              role="tab"
              aria-selected={tab === entry.id}
              className={`memory-tab${tab === entry.id ? ' active' : ''}`}
              onClick={() => setTab(entry.id)}
            >
              <Icon size={15} />
              {entry.label}
              {entry.count !== undefined && <span className="memory-tab-count">{entry.count}</span>}
            </button>
          );
        })}
      </div>

      {tab === 'search' && (
        <section className="memory-panel" aria-label="Search memory">
          <div className="memory-search">
            {searching ? (
              <Loader2 size={16} className="nx-spin" aria-hidden="true" />
            ) : (
              <Search size={16} aria-hidden="true" />
            )}
            <input
              type="search"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Search memories — try “deployment”, “auth”, “vector store”"
              aria-label="Search memory"
              autoFocus
            />
            {query && (
              <button type="button" className="memory-search-clear" onClick={clearSearch}>
                <X size={15} aria-hidden="true" />
                <span className="sr-only">Clear search</span>
              </button>
            )}
          </div>

          {availableTypes.length > 1 && (
            <div className="memory-filters">
              <span className="memory-filter-label">Filter these results:</span>
              <button
                type="button"
                className={`memory-chip${typeFilter === null ? ' active' : ''}`}
                onClick={() => setTypeFilter(null)}
              >
                All
              </button>
              {availableTypes.map((type) => (
                <button
                  key={type}
                  type="button"
                  className={`memory-chip${typeFilter === type ? ' active' : ''}`}
                  onClick={() => setTypeFilter(typeFilter === type ? null : type)}
                >
                  {TYPE_LABEL[type] ?? type}
                </button>
              ))}
            </div>
          )}

          {searchError ? (
            <ErrorState
              title="Search failed"
              message={searchError}
              onRetry={() => void runSearch(query)}
            />
          ) : !query.trim() ? (
            <EmptyState
              title="Search the memory store"
              description="Type a query to run a semantic search across everything this instance has retained."
              icon={<Search size={18} />}
            />
          ) : searching && results.length === 0 ? (
            <LoadingState label="Searching memory" rows={3} />
          ) : visibleResults.length === 0 ? (
            <EmptyState
              title={`No memories matched “${searchedFor || query.trim()}”`}
              description={
                typeFilter
                  ? `Nothing of type ${TYPE_LABEL[typeFilter] ?? typeFilter} matched. Clear the filter to widen the search.`
                  : 'Try a shorter phrase, or a different name for the concept.'
              }
              icon={<Search size={18} />}
              action={
                typeFilter ? (
                  <button type="button" className="nx-btn" onClick={() => setTypeFilter(null)}>
                    Clear filter
                  </button>
                ) : undefined
              }
            />
          ) : (
            <>
              <p className="memory-result-count">
                {visibleResults.length} result{visibleResults.length === 1 ? '' : 's'} for{' '}
                <strong>{searchedFor}</strong>
              </p>
              <ul className="memory-list">{visibleResults.map(renderItem)}</ul>
            </>
          )}
        </section>
      )}

      {tab === 'insights' && (
        <section className="memory-panel" aria-label="Insights">
          <p className="memory-panel-hint">
            Memories matching <code>{INSIGHT_QUERY}</code>, newest first.
          </p>
          {insightsError ? (
            <ErrorState
              title="Could not load insights"
              message={insightsError}
              onRetry={() => void loadInsights()}
            />
          ) : insightsLoading ? (
            <LoadingState label="Loading insights" rows={3} />
          ) : insights.length === 0 ? (
            <EmptyState
              title="No insights retained yet"
              description="When the assistant records a decision or a learning, it shows up here."
              icon={<Lightbulb size={18} />}
            />
          ) : (
            <ul className="memory-list">{insights.map(renderItem)}</ul>
          )}
        </section>
      )}

      {tab === 'concepts' && (
        <section className="memory-panel" aria-label="Knowledge graph concepts">
          <p className="memory-panel-hint">
            Concepts extracted from stored memories. Strength is how often the graph reinforced the
            node.
          </p>
          {conceptsError ? (
            <ErrorState
              title="Could not load concepts"
              message={conceptsError}
              onRetry={() => void loadConcepts()}
            />
          ) : conceptsLoading ? (
            <LoadingState label="Loading concepts" rows={4} />
          ) : concepts.length === 0 ? (
            <EmptyState
              title="The graph is empty"
              description="Concepts appear once memories are ingested and linked."
              icon={<Network size={18} />}
            />
          ) : (
            <ul className="concept-grid">
              {concepts.map((concept) => (
                <li key={concept.id} className="concept-card">
                  <span className="concept-type">{concept.concept_type}</span>
                  <span className="concept-label">{concept.label}</span>
                  <span className="concept-meta">
                    <span>strength {concept.strength.toFixed(2)}</span>
                    <span>{concept.access_count} reads</span>
                  </span>
                  <span className="concept-bar" aria-hidden="true">
                    <span
                      className="concept-bar-fill"
                      style={{
                        width: `${Math.max(4, Math.min(100, Math.round(concept.strength * 100)))}%`,
                      }}
                    />
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {selected && (
        <div
          className="memory-drawer-scrim"
          role="presentation"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setSelected(null);
          }}
        >
          <aside
            className="memory-drawer"
            role="dialog"
            aria-modal="true"
            aria-label={selected.title}
          >
            <header className="memory-drawer-header">
              <div>
                <span className="memory-type" data-type={selected.type}>
                  {TYPE_LABEL[selected.type] ?? selected.type}
                </span>
                <h2>{selected.title}</h2>
                <p>
                  Updated {formatRelativeTime(selected.updated_at)}
                  {selected.relevance_score !== undefined &&
                    ` · relevance ${(selected.relevance_score * 100).toFixed(0)}%`}
                </p>
              </div>
              <button
                type="button"
                className="memory-drawer-close"
                onClick={() => setSelected(null)}
                aria-label="Close memory"
              >
                <X size={18} />
              </button>
            </header>
            <div className="memory-drawer-body">
              <pre>{selected.content}</pre>
            </div>
            {selected.tags.length > 0 && (
              <footer className="memory-drawer-footer">
                {selected.tags.map((tag) => (
                  <span key={tag} className="memory-tag">
                    <Tag size={10} aria-hidden="true" />
                    {tag}
                  </span>
                ))}
              </footer>
            )}
          </aside>
        </div>
      )}

      {searching && results.length > 0 && (
        <span className="memory-refreshing" aria-live="polite">
          <Spinner label="Refreshing results" /> Refreshing…
        </span>
      )}
    </div>
  );
};

export default Memory;
