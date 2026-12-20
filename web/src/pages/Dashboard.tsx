/**
 * Dashboard — landing page.
 *
 * Previously this page could hang on four unstyled skeleton boxes forever: the
 * effect returned early when `organization` was null, skipping `setLoading`,
 * and `.skeleton-card` is defined in Dashboard.css which the initial frame did
 * not load. It also called the admin-only stats endpoint from a non-admin page,
 * and printed the same date twice on every activity row.
 *
 * Now: one request fan-out with an explicit error state, real relative
 * timestamps, and the shared header/state primitives.
 */

import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  ArrowUpRight,
  Brain,
  FolderKanban,
  MessageSquare,
  Plus,
  Sparkles,
  Wrench,
  Zap,
} from 'lucide-react';
import { api, ApiError, type Conversation } from '@services/api';
import { useAuth } from '@components/enterprise/Layout';
import { EmptyState, ErrorState, LoadingState, PageHeader } from '@components/ui';
import { formatCompactNumber, formatRelativeTime, truncate } from '@utils/format';
import './Dashboard.css';

interface Overview {
  projects: number;
  conversations: number;
  memoryItems: number;
  tokens: number;
}

const QUICK_ACTIONS = [
  {
    icon: MessageSquare,
    label: 'New conversation',
    description: 'Start a fresh chat with the assistant',
    to: '/conversations/new',
  },
  {
    icon: FolderKanban,
    label: 'Create a project',
    description: 'Group files and context for reuse',
    to: '/projects/new',
  },
  {
    icon: Brain,
    label: 'Search memory',
    description: 'Recall past decisions and insights',
    to: '/memory',
  },
  {
    icon: Wrench,
    label: 'Browse tools',
    description: 'See the capabilities this instance exposes',
    to: '/tools',
  },
];

const Dashboard: React.FC = () => {
  const { user, organization } = useAuth();
  const [overview, setOverview] = useState<Overview | null>(null);
  const [recent, setRecent] = useState<Conversation[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [stats, conversations] = await Promise.all([
        api.getOverviewStats(),
        api.getConversations(),
      ]);

      setOverview({
        projects: stats.total_projects,
        conversations: stats.total_conversations,
        memoryItems: stats.total_memory_items,
        tokens: stats.total_tokens_used,
      });

      setRecent(
        [...conversations.conversations]
          .sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime())
          .slice(0, 5)
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Could not load the dashboard.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const statCards = [
    { label: 'Projects', value: overview?.projects ?? 0, icon: FolderKanban, tone: 'clay' as const },
    {
      label: 'Conversations',
      value: overview?.conversations ?? 0,
      icon: MessageSquare,
      tone: 'sage' as const,
    },
    { label: 'Memory items', value: overview?.memoryItems ?? 0, icon: Brain, tone: 'sky' as const },
    {
      label: 'Tokens used',
      value: overview?.tokens ?? 0,
      icon: Zap,
      tone: 'amber' as const,
      compact: true,
    },
  ];

  const greetingName = user?.full_name || user?.username || 'there';

  return (
    <div className="dashboard">
      <PageHeader
        title="Dashboard"
        subtitle={`Welcome back, ${greetingName}. Here is what this workspace has been doing.`}
        actions={
          <>
            <a className="nx-btn" href="/chat.html">
              <Sparkles size={15} aria-hidden="true" />
              Open chat
            </a>
            <Link className="nx-btn nx-btn--primary" to="/conversations/new">
              <Plus size={15} aria-hidden="true" />
              New conversation
            </Link>
          </>
        }
      />

      {error ? (
        <ErrorState message={error} onRetry={() => void load()} />
      ) : loading ? (
        <LoadingState label="Loading dashboard" rows={2} />
      ) : (
        <>
          <section className="stats-grid" aria-label="Workspace totals">
            {statCards.map((card) => {
              const Icon = card.icon;
              return (
                <article key={card.label} className={`stat-card stat-card--${card.tone}`}>
                  <span className="stat-icon" aria-hidden="true">
                    <Icon size={18} />
                  </span>
                  <div className="stat-content">
                    <span className="stat-value">
                      {card.compact ? formatCompactNumber(card.value) : card.value}
                    </span>
                    <span className="stat-label">{card.label}</span>
                  </div>
                </article>
              );
            })}
          </section>

          <div className="dashboard-grid">
            <section className="dashboard-panel" aria-labelledby="recent-heading">
              <div className="panel-header">
                <h2 id="recent-heading">Recent conversations</h2>
                <Link to="/conversations" className="panel-link">
                  View all
                  <ArrowUpRight size={14} aria-hidden="true" />
                </Link>
              </div>

              {recent.length === 0 ? (
                <EmptyState
                  title="Nothing here yet"
                  description="Start a conversation and it will show up here."
                  icon={<MessageSquare size={18} />}
                  action={
                    <Link className="nx-btn nx-btn--primary" to="/conversations/new">
                      Start chatting
                    </Link>
                  }
                />
              ) : (
                <ul className="recent-list">
                  {recent.map((conversation) => (
                    <li key={conversation.id}>
                      <Link className="recent-row" to={`/conversations/${conversation.id}`}>
                        <span className="recent-icon" aria-hidden="true">
                          <MessageSquare size={15} />
                        </span>
                        <span className="recent-body">
                          <span className="recent-title">
                            {conversation.title || 'Untitled conversation'}
                          </span>
                          <span className="recent-preview">
                            {conversation.last_message
                              ? truncate(conversation.last_message, 96)
                              : 'No messages yet'}
                          </span>
                        </span>
                        <span className="recent-meta">
                          <span className="recent-time">{formatRelativeTime(conversation.updated_at)}</span>
                          <span className="recent-count">
                            {conversation.message_count} msg
                          </span>
                        </span>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="dashboard-panel" aria-labelledby="actions-heading">
              <div className="panel-header">
                <h2 id="actions-heading">Quick actions</h2>
              </div>
              <div className="actions-grid">
                {QUICK_ACTIONS.map((action) => {
                  const Icon = action.icon;
                  return (
                    <Link key={action.to} to={action.to} className="action-card">
                      <span className="action-icon" aria-hidden="true">
                        <Icon size={16} />
                      </span>
                      <span className="action-content">
                        <span className="action-label">{action.label}</span>
                        <span className="action-description">{action.description}</span>
                      </span>
                    </Link>
                  );
                })}
              </div>

              {organization && (
                <p className="workspace-note">
                  Workspace <strong>{organization.name}</strong> · {organization.plan}
                </p>
              )}
            </section>
          </div>
        </>
      )}
    </div>
  );
};

export default Dashboard;
