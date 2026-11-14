/**
 * Enterprise Dashboard Page
 * Overview with stats, recent activity, and quick actions
 */

import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '@services/api';
import { useAuth } from '@components/enterprise/Layout';
import './Dashboard.css';

// Types
interface Stats {
  total_projects: number;
  total_conversations: number;
  total_memory_items: number;
  total_tokens_used: number;
  active_users: number;
  api_calls_today: number;
}

interface RecentActivity {
  id: string;
  type: 'conversation' | 'project' | 'memory' | 'tool';
  title: string;
  description: string;
  timestamp: string;
  user: { username: string; avatar_url?: string };
}

interface QuickAction {
  icon: string;
  label: string;
  description: string;
  path: string;
}

const Dashboard: React.FC = () => {
  const { user, organization } = useAuth();
  const [stats, setStats] = useState<Stats | null>(null);
  const [recentActivity, setRecentActivity] = useState<RecentActivity[]>([]);
  const [loading, setLoading] = useState(true);

  const quickActions: QuickAction[] = [
    {
      icon: '💬',
      label: 'New Conversation',
      description: 'Start a new chat with AI',
      path: '/conversations/new',
    },
    {
      icon: '📁',
      label: 'Create Project',
      description: 'Organize your work in projects',
      path: '/projects/new',
    },
    {
      icon: '🧠',
      label: 'Search Memory',
      description: 'Find past conversations and insights',
      path: '/memory',
    },
    {
      icon: '🔧',
      label: 'Browse Tools',
      description: 'Discover and install new capabilities',
      path: '/tools',
    },
  ];

  useEffect(() => {
    const loadData = async () => {
      if (!organization) return;

      try {
        const [statsData, activityData] = await Promise.all([
          api.getAdminStats(), // Reusing admin stats for now
          api.getConversations(), // Recent conversations
        ]);

        setStats({
          total_projects: statsData.total_projects || 0,
          total_conversations: statsData.total_conversations || 0,
          total_memory_items: statsData.total_memory_items || 0,
          total_tokens_used: statsData.total_tokens_used || 0,
          active_users: statsData.active_users || 0,
          api_calls_today: statsData.api_calls_today || 0,
        });

        // Transform conversations to activity
        const activities: RecentActivity[] = (activityData.conversations || []).slice(0, 5).map((c: any) => ({
          id: c.id,
          type: 'conversation' as const,
          title: c.title || 'Untitled Conversation',
          description: `Updated ${new Date(c.updated_at).toLocaleDateString()}`,
          timestamp: c.updated_at,
          user: { username: user?.username || 'You', avatar_url: user?.avatar_url },
        }));

        setRecentActivity(activities);
      } catch (error) {
        console.error('Failed to load dashboard:', error);
      } finally {
        setLoading(false);
      }
    };

    loadData();
  }, [organization, user]);

  const statCards = [
    { label: 'Projects', value: stats?.total_projects || 0, icon: '📁', color: 'blue' },
    { label: 'Conversations', value: stats?.total_conversations || 0, icon: '💬', color: 'green' },
    { label: 'Memory Items', value: stats?.total_memory_items || 0, icon: '🧠', color: 'purple' },
    { label: 'Tokens Used', value: stats?.total_tokens_used?.toLocaleString() || '0', icon: '⚡', color: 'orange' },
  ];

  if (loading) {
    return (
      <div className="dashboard loading">
        <div className="skeleton-card" />
        <div className="skeleton-card" />
        <div className="skeleton-card" />
        <div className="skeleton-card" />
      </div>
    );
  }

  return (
    <div className="dashboard">
      <header className="dashboard-header">
        <div>
          <h1>Dashboard</h1>
          <p className="subtitle">Welcome back, {user?.full_name || user?.username}! Here's what's happening.</p>
        </div>
        {organization && (
          <div className="org-badge">
            <span className="plan-badge">{organization.plan.toUpperCase()}</span>
            {organization.name}
          </div>
        )}
      </header>

      <section className="stats-grid">
        {statCards.map((stat) => (
          <div key={stat.label} className={`stat-card ${stat.color}`}>
            <div className="stat-icon">{stat.icon}</div>
            <div className="stat-content">
              <div className="stat-value">{stat.value}</div>
              <div className="stat-label">{stat.label}</div>
            </div>
          </div>
        ))}
      </section>

      <div className="dashboard-grid">
        <section className="quick-actions">
          <h2>Quick Actions</h2>
          <div className="actions-grid">
            {quickActions.map((action) => (
              <Link key={action.path} to={action.path} className="action-card">
                <div className="action-icon">{action.icon}</div>
                <div className="action-content">
                  <div className="action-label">{action.label}</div>
                  <div className="action-description">{action.description}</div>
                </div>
              </Link>
            ))}
          </div>
        </section>

        <section className="recent-activity">
          <div className="section-header">
            <h2>Recent Activity</h2>
            <Link to="/conversations" className="view-all">View all →</Link>
          </div>
          <div className="activity-list">
            {recentActivity.length === 0 ? (
              <div className="empty-state">
                <div className="empty-icon">📭</div>
                <p>No recent activity</p>
                <Link to="/conversations/new" className="btn-primary">Start a conversation</Link>
              </div>
            ) : (
              recentActivity.map((activity) => (
                <div key={activity.id} className="activity-item">
                  <div className="activity-icon">
                    {activity.type === 'conversation' && '💬'}
                    {activity.type === 'project' && '📁'}
                    {activity.type === 'memory' && '🧠'}
                    {activity.type === 'tool' && '🔧'}
                  </div>
                  <div className="activity-content">
                    <div className="activity-title">{activity.title}</div>
                    <div className="activity-meta">
                      <span>{activity.description}</span>
                      <span className="activity-time">
                        {new Date(activity.timestamp).toLocaleString()}
                      </span>
                    </div>
                  </div>
                </div>
              ))
            )}
          </div>
        </section>
      </div>
    </div>
  );
};

export default Dashboard;