/**
 * Memory Page
 * Semantic search over past conversations, insights, and knowledge
 * Enterprise-grade memory with vector search and contextual recall
 */

import React, { useState, useEffect, useRef, useCallback } from 'react';
import { api } from '@services/api';
import { useAuth } from '@components/enterprise/Layout';
import './Memory.css';

// Types
interface MemoryItem {
  id: string;
  type: 'conversation' | 'insight' | 'fact' | 'code' | 'decision';
  title: string;
  content: string;
  summary?: string;
  tags: string[];
  project_id?: string;
  conversation_id?: string;
  relevance_score?: number;
  created_at: string;
  updated_at: string;
  metadata: Record<string, any>;
}

interface MemoryStats {
  total_items: number;
  by_type: Record<string, number>;
  total_conversations: number;
  storage_used_mb: number;
}

interface SearchResult {
  items: MemoryItem[];
  total: number;
  query: string;
  took_ms: number;
}

const Memory: React.FC = () => {
  const { organization } = useAuth();
  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState<MemoryItem[]>([]);
  const [recentItems, setRecentItems] = useState<MemoryItem[]>([]);
  const [stats, setStats] = useState<MemoryStats | null>(null);
  const [loading, setLoading] = useState(false);
  const [searchLoading, setSearchLoading] = useState(false);
  const [activeTab, setActiveTab] = useState<'search' | 'recent' | 'insights'>('search');
  const [selectedItem, setSelectedItem] = useState<MemoryItem | null>(null);
  const [filters, setFilters] = useState<{
    types: string[];
    dateRange: 'all' | 'week' | 'month' | 'year';
    projectId: string | null;
  }>({
    types: [],
    dateRange: 'all',
    projectId: null,
  });

  const searchInputRef = useRef<HTMLInputElement>(null);
  const searchTimeoutRef = useRef<NodeJS.Timeout | null>(null);

  // Load stats on mount
  useEffect(() => {
    const loadStats = async () => {
      if (!organization) return;
      try {
        const data = await api.getMemoryStats();
        setStats(data);
      } catch (error) {
        console.error('Failed to load memory stats:', error);
      }
    };
    loadStats();
  }, [organization]);

  // Load recent items
  useEffect(() => {
    const loadRecent = async () => {
      if (!organization) return;
      try {
        const data = await api.searchMemory('', { limit: 20 });
        setRecentItems(data.items || []);
      } catch (error) {
        console.error('Failed to load recent items:', error);
      }
    };
    loadRecent();
  }, [organization]);

  // Debounced search
  const performSearch = useCallback(async (query: string) => {
    if (!organization || !query.trim()) {
      setSearchResults([]);
      return;
    }

    setSearchLoading(true);
    try {
      const data = await api.searchMemory(query, {
        limit: 50,
        project_id: filters.projectId || undefined,
      });
      setSearchResults(data.items || []);
    } catch (error) {
      console.error('Search failed:', error);
      setSearchResults([]);
    } finally {
      setSearchLoading(false);
    }
  }, [organization, filters]);

  const handleSearchChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const value = e.target.value;
    setSearchQuery(value);

    if (searchTimeoutRef.current) {
      clearTimeout(searchTimeoutRef.current);
    }

    searchTimeoutRef.current = setTimeout(() => {
      performSearch(value);
    }, 300);
  };

  const handleFilterChange = (key: keyof typeof filters, value: any) => {
    setFilters((prev) => ({ ...prev, [key]: value }));
    if (searchQuery.trim()) {
      performSearch(searchQuery);
    }
  };

  const handleItemClick = (item: MemoryItem) => {
    setSelectedItem(item);
  };

  const closeDetail = () => {
    setSelectedItem(null);
  };

  const formatDate = (dateString: string) => {
    return new Date(dateString).toLocaleDateString('en-US', {
      year: 'numeric',
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    });
  };

  const getTypeIcon = (type: string) => {
    const icons: Record<string, string> = {
      conversation: '💬',
      insight: '💡',
      fact: '📌',
      code: '💻',
      decision: '✅',
    };
    return icons[type] || '📄';
  };

  const getTypeColor = (type: string) => {
    const colors: Record<string, string> = {
      conversation: 'blue',
      insight: 'yellow',
      fact: 'green',
      code: 'purple',
      decision: 'red',
    };
    return colors[type] || 'gray';
  };

  if (!organization) {
    return (
      <div className="memory">
        <div className="empty-state">
          <p>Please select an organization to view memory</p>
        </div>
      </div>
    );
  }

  return (
    <div className="memory">
      <header className="memory-header">
        <div>
          <h1>Memory</h1>
          <p className="subtitle">Search and explore your organizational knowledge</p>
        </div>
        <div className="header-stats">
          {stats && (
            <>
              <span className="stat-chip">
                <span className="stat-value">{stats.total_items.toLocaleString()}</span>
                <span className="stat-label">Total Items</span>
              </span>
              <span className="stat-chip">
                <span className="stat-value">{stats.storage_used_mb} MB</span>
                <span className="stat-label">Storage</span>
              </span>
            </>
          )}
        </div>
      </header>

      <div className="memory-layout">
        {/* Sidebar */}
        <aside className="memory-sidebar">
          {/* Search */}
          <div className="search-section">
            <div className="search-input-wrapper">
              <input
                ref={searchInputRef}
                type="search"
                placeholder="Search conversations, insights, decisions..."
                value={searchQuery}
                onChange={handleSearchChange}
                className="search-input"
                autoFocus
              />
              <span className="search-icon">🔍</span>
              {searchLoading && <span className="search-spinner" />}
            </div>
          </div>

          {/* Filters */}
          <div className="filters-section">
            <h3>Filters</h3>

            <div className="filter-group">
              <label>Type</label>
              <div className="filter-options">
                {['conversation', 'insight', 'fact', 'code', 'decision'].map((type) => (
                  <label key={type} className="filter-option">
                    <input
                      type="checkbox"
                      checked={filters.types.includes(type)}
                      onChange={(e) => handleFilterChange('types', e.target.checked ? [...filters.types, type] : filters.types.filter((t) => t !== type))}
                    />
                    <span className="option-content">
                      <span className="option-icon">{getTypeIcon(type)}</span>
                      <span className="option-label">{type.charAt(0).toUpperCase() + type.slice(1)}</span>
                    </span>
                  </label>
                ))}
              </div>
            </div>

            <div className="filter-group">
              <label>Time Range</label>
              <select
                value={filters.dateRange}
                onChange={(e) => handleFilterChange('dateRange', e.target.value)}
                className="filter-select"
              >
                <option value="all">All Time</option>
                <option value="week">Past Week</option>
                <option value="month">Past Month</option>
                <option value="year">Past Year</option>
              </select>
            </div>
          </div>

          {/* Stats by type */}
          {stats && (
            <div className="sidebar-stats">
              <h3>By Type</h3>
              <div className="type-stats">
                {Object.entries(stats.by_type).map(([type, count]) => (
                  <div key={type} className="type-stat">
                    <span className={`type-icon ${getTypeColor(type)}`}>{getTypeIcon(type)}</span>
                    <span className="type-name">{type}</span>
                    <span className="type-count">{count}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </aside>

        {/* Main Content */}
        <main className="memory-main">
          {/* Tabs */}
          <div className="memory-tabs">
            <button
              className={`tab ${activeTab === 'search' ? 'active' : ''}`}
              onClick={() => setActiveTab('search')}
            >
              🔍 Search
              {searchQuery && <span className="tab-count">{searchResults.length}</span>}
            </button>
            <button
              className={`tab ${activeTab === 'recent' ? 'active' : ''}`}
              onClick={() => { setActiveTab('recent'); setSearchQuery(''); }}
            >
              📅 Recent
              <span className="tab-count">{recentItems.length}</span>
            </button>
            <button
              className={`tab ${activeTab === 'insights' ? 'active' : ''}`}
              onClick={() => { setActiveTab('insights'); setSearchQuery(''); }}
            >
              💡 Insights
            </button>
          </div>

          {/* Content */}
          <div className="memory-content">
            {activeTab === 'search' && (
              <SearchResults
                query={searchQuery}
                results={searchResults}
                loading={searchLoading}
                onItemClick={handleItemClick}
              />
            )}

            {activeTab === 'recent' && (
              <RecentItems
                items={recentItems}
                onItemClick={handleItemClick}
              />
            )}

            {activeTab === 'insights' && (
              <InsightsView
                organizationId={organization.id}
                onItemClick={handleItemClick}
              />
            )}
          </div>
        </main>
      </div>

      {/* Detail Panel */}
      {selectedItem && (
        <div className="detail-panel-overlay" onClick={closeDetail}>
          <div className="detail-panel" onClick={(e) => e.stopPropagation()}>
            <header className="detail-header">
              <div className="detail-type">
                <span className={`type-badge ${getTypeColor(selectedItem.type)}`}>
                  {getTypeIcon(selectedItem.type)} {selectedItem.type}
                </span>
                <h2>{selectedItem.title}</h2>
              </div>
              <button className="detail-close" onClick={closeDetail}>✕</button>
            </header>

            <div className="detail-content">
              {selectedItem.summary && (
                <div className="detail-summary">
                  <h3>Summary</h3>
                  <p>{selectedItem.summary}</p>
                </div>
              )}

              <div className="detail-full">
                <h3>Full Content</h3>
                <pre>{selectedItem.content}</pre>
              </div>

              {selectedItem.tags.length > 0 && (
                <div className="detail-tags">
                  <h3>Tags</h3>
                  <div className="tags-list">
                    {selectedItem.tags.map((tag) => (
                      <span key={tag} className="tag">{tag}</span>
                    ))}
                  </div>
                </div>
              )}

              <div className="detail-meta">
                <div className="meta-item">
                  <span className="meta-label">Created</span>
                  <span className="meta-value">{formatDate(selectedItem.created_at)}</span>
                </div>
                <div className="meta-item">
                  <span className="meta-label">Updated</span>
                  <span className="meta-value">{formatDate(selectedItem.updated_at)}</span>
                </div>
                {selectedItem.conversation_id && (
                  <div className="meta-item">
                    <span className="meta-label">Conversation</span>
                    <span className="meta-value">{selectedItem.conversation_id.slice(0, 8)}...</span>
                  </div>
                )}
                {selectedItem.project_id && (
                  <div className="meta-item">
                    <span className="meta-label">Project</span>
                    <span className="meta-value">{selectedItem.project_id.slice(0, 8)}...</span>
                  </div>
                )}
              </div>
            </div>

            <footer className="detail-footer">
              <button className="btn-secondary">📋 Copy</button>
              <button className="btn-secondary">🔗 Share</button>
              <button className="btn-primary">💬 Continue Chat</button>
            </footer>
          </div>
        </div>
      )}
    </div>
  );
};

// Search Results Component
const SearchResults: React.FC<{
  query: string;
  results: MemoryItem[];
  loading: boolean;
  onItemClick: (item: MemoryItem) => void;
}> = ({ query, results, loading, onItemClick }) => {
  if (!query.trim()) {
    return (
      <div className="empty-search">
        <div className="empty-icon">🔍</div>
        <h2>Search your memory</h2>
        <p>Type a query to find conversations, insights, code snippets, and decisions</p>
        <div className="search-suggestions">
          <span>Try: "authentication bug fix"</span>
          <span>Try: "database schema decisions"</span>
          <span>Try: "API integration patterns"</span>
        </div>
      </div>
    );
  }

  if (loading) {
    return (
      <div className="results-loading">
        <div className="skeleton-result" />
        <div className="skeleton-result" />
        <div className="skeleton-result" />
      </div>
    );
  }

  if (results.length === 0) {
    return (
      <div className="no-results">
        <div className="empty-icon">🔍</div>
        <h2>No results for "{query}"</h2>
        <p>Try different keywords or adjust your filters</p>
      </div>
    );
  }

  return (
    <div className="results-list">
      <div className="results-header">
        <span>{results.length} result{results.length !== 1 ? 's' : ''}</span>
      </div>
      {results.map((item) => (
        <article key={item.id} className="result-item" onClick={() => onItemClick(item)}>
          <div className="result-type">
            <span className={`type-indicator ${item.type}`}>{item.type.charAt(0).toUpperCase()}</span>
          </div>
          <div className="result-content">
            <h3>{item.title}</h3>
            <p>{item.content.slice(0, 200)}{item.content.length > 200 ? '...' : ''}</p>
            <div className="result-meta">
              <span className={`type-tag ${item.type}`}>{item.type}</span>
              {item.relevance_score && (
                <span className="relevance">{(item.relevance_score * 100).toFixed(0)}% match</span>
              )}
              <span className="date">{new Date(item.updated_at).toLocaleDateString()}</span>
            </div>
          </div>
        </article>
      ))}
    </div>
  );
};

// Recent Items Component
const RecentItems: React.FC<{
  items: MemoryItem[];
  onItemClick: (item: MemoryItem) => void;
}> = ({ items, onItemClick }) => {
  if (items.length === 0) {
    return (
      <div className="empty-search">
        <div className="empty-icon">📅</div>
        <h2>No recent items</h2>
        <p>Start conversations to build your memory</p>
      </div>
    );
  }

  return (
    <div className="recent-list">
      <div className="results-header">
        <span>{items.length} recent items</span>
      </div>
      {items.map((item) => (
        <article key={item.id} className="result-item" onClick={() => onItemClick(item)}>
          <div className="result-type">
            <span className={`type-indicator ${item.type}`}>{item.type.charAt(0).toUpperCase()}</span>
          </div>
          <div className="result-content">
            <h3>{item.title}</h3>
            <p>{item.content.slice(0, 200)}{item.content.length > 200 ? '...' : ''}</p>
            <div className="result-meta">
              <span className={`type-tag ${item.type}`}>{item.type}</span>
              <span className="date">{new Date(item.updated_at).toLocaleDateString()}</span>
            </div>
          </div>
        </article>
      ))}
    </div>
  );
};

// Insights View Component
const InsightsView: React.FC<{
  organizationId: string;
  onItemClick: (item: MemoryItem) => void;
}> = ({ organizationId, onItemClick }) => {
  const [insights, setInsights] = useState<MemoryItem[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const loadInsights = async () => {
      try {
        const data = await api.searchMemory('insight OR decision OR learning', {
          limit: 20,
        });
        setInsights(data.items || []);
      } catch (error) {
        console.error('Failed to load insights:', error);
      } finally {
        setLoading(false);
      }
    };
    loadInsights();
  }, [organizationId]);

  if (loading) {
    return (
      <div className="results-loading">
        <div className="skeleton-result" />
        <div className="skeleton-result" />
        <div className="skeleton-result" />
      </div>
    );
  }

  return (
    <div className="insights-grid">
      <div className="insights-header">
        <h2>Extracted Insights</h2>
        <p>Key learnings, decisions, and patterns from your conversations</p>
      </div>
      {insights.length === 0 ? (
        <div className="empty-search">
          <div className="empty-icon">💡</div>
          <h2>No insights yet</h2>
          <p>Insights are automatically extracted from conversations with sufficient context</p>
        </div>
      ) : (
        <div className="insights-list">
          {insights.map((item) => (
            <article key={item.id} className="insight-card" onClick={() => onItemClick(item)}>
              <div className="insight-header">
                <span className="insight-type">{item.type}</span>
                <span className="insight-date">{new Date(item.updated_at).toLocaleDateString()}</span>
              </div>
              <h3>{item.title}</h3>
              <p>{item.summary || item.content.slice(0, 300)}</p>
              <div className="insight-tags">
                {item.tags.slice(0, 4).map((tag) => (
                  <span key={tag} className="tag">{tag}</span>
                ))}
              </div>
            </article>
          ))}
        </div>
      )}
    </div>
  );
};

const formatDate = (dateString: string) => {
  return new Date(dateString).toLocaleDateString('en-US', {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
};

export default Memory;