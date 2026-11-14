// @ts-nocheck
/**
 * Admin Page
 * User management, organization management, analytics, and audit logs
 */

import React, { useEffect, useState } from 'react';
import { api } from '@services/api';
import { useAuth } from '@components/enterprise/Layout';
import './Admin.css';

// Types
interface AdminStats {
  total_users: number;
  total_organizations: number;
  total_conversations: number;
  total_api_calls: number;
  active_users_today: number;
  tokens_used_today: number;
}

interface User {
  id: string;
  email: string;
  username: string;
  full_name?: string;
  is_active: boolean;
  is_verified: boolean;
  mfa_enabled: boolean;
  created_at: string;
  last_login_at?: string;
  organization_count: number;
}

interface Organization {
  id: string;
  name: string;
  slug: string;
  plan: string;
  owner_id: string;
  user_count: number;
  project_count: number;
  created_at: string;
  is_active: boolean;
}

interface AuditLog {
  id: string;
  organization_id?: string;
  user_id?: string;
  action: string;
  resource_type: string;
  resource_id?: string;
  ip_address?: string;
  user_agent?: string;
  success: boolean;
  created_at: string;
}

const Admin: React.FC = () => {
  const { user } = useAuth();
  const [activeTab, setActiveTab] = useState<'overview' | 'users' | 'organizations' | 'analytics' | 'audit'>('overview');
  const [stats, setStats] = useState<AdminStats | null>(null);
  const [users, setUsers] = useState<User[]>([]);
  const [organizations, setOrganizations] = useState<Organization[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLog[]>([]);
  const [loading, setLoading] = useState(false);
  const [userPage, setUserPage] = useState(1);
  const [orgPage, setOrgPage] = useState(1);
  const [auditPage, setAuditPage] = useState(1);
  const [userSearch, setUserSearch] = useState('');
  const [orgSearch, setOrgSearch] = useState('');

  useEffect(() => {
    loadData();
  }, [activeTab, userPage, orgPage, auditPage, userSearch, orgSearch]);

  const loadData = async () => {
    setLoading(true);
    try {
      if (activeTab === 'overview' || activeTab === 'analytics') {
        const data = await api.getAdminStats();
        setStats(data);
      }

      if (activeTab === 'users') {
        const data = await api.getAdminUsers({ page: userPage, limit: 20, search: userSearch });
        setUsers(data.users || []);
      }

      if (activeTab === 'organizations') {
        const data = await api.getAdminOrganizations({ page: orgPage, limit: 20, search: orgSearch });
        setOrganizations(data.organizations || []);
      }

      if (activeTab === 'audit') {
        const data = await api.getAuditLogs({ limit: 50, page: auditPage });
        setAuditLogs(data.logs || []);
      }
    } catch (error) {
      console.error('Failed to load admin data:', error);
    } finally {
      setLoading(false);
    }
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

  const getActionIcon = (action: string) => {
    if (action.includes('create')) return '➕';
    if (action.includes('update')) return '✏️';
    if (action.includes('delete')) return '🗑️';
    if (action.includes('login')) return '🔐';
    if (action.includes('invite')) return '📨';
    return '📝';
  };

  const tabs = [
    { id: 'overview', label: 'Overview', icon: '📊' },
    { id: 'users', label: 'Users', icon: '👥' },
    { id: 'organizations', label: 'Organizations', icon: '🏢' },
    { id: 'analytics', label: 'Analytics', icon: '📈' },
    { id: 'audit', label: 'Audit Logs', icon: '📋' },
  ];

  return (
    <div className="admin">
      <header className="admin-header">
        <h1>Admin Panel</h1>
        <p className="subtitle">Manage users, organizations, and monitor system health</p>
      </header>

      <nav className="admin-tabs">
        {tabs.map((tab) => (
          <button
            key={tab.id}
            className={`admin-tab ${activeTab === tab.id ? 'active' : ''}`}
            onClick={() => setActiveTab(tab.id as typeof activeTab)}
          >
            <span className="tab-icon">{tab.icon}</span>
            <span className="tab-label">{tab.label}</span>
          </button>
        ))}
      </nav>

      <div className="admin-content">
        {activeTab === 'overview' && <OverviewTab stats={stats} loading={loading} />}
        {activeTab === 'users' && <UsersTab users={users} loading={loading} page={userPage} setPage={setUserPage} search={userSearch} setSearch={setUserSearch} />}
        {activeTab === 'organizations' && <OrganizationsTab organizations={organizations} loading={loading} page={orgPage} setPage={setOrgPage} search={orgSearch} setSearch={setOrgSearch} />}
        {activeTab === 'analytics' && <AnalyticsTab stats={stats} loading={loading} />}
        {activeTab === 'audit' && <AuditTab logs={auditLogs} loading={loading} page={auditPage} setPage={setAuditPage} />}
      </div>
    </div>
  );
};

// Overview Tab
const OverviewTab: React.FC<{ stats: AdminStats | null; loading: boolean }> = ({ stats, loading }) => {
  if (loading) return <div className="admin-loading"><div className="skeleton-card" /><div className="skeleton-card" /><div className="skeleton-card" /><div className="skeleton-card" /></div>;

  const statCards = [
    { label: 'Total Users', value: stats?.total_users?.toLocaleString() || '0', icon: '👥', color: 'blue' },
    { label: 'Organizations', value: stats?.total_organizations?.toLocaleString() || '0', icon: '🏢', color: 'green' },
    { label: 'Conversations', value: stats?.total_conversations?.toLocaleString() || '0', icon: '💬', color: 'purple' },
    { label: 'API Calls Today', value: stats?.total_api_calls?.toLocaleString() || '0', icon: '📡', color: 'orange' },
    { label: 'Active Users Today', value: stats?.active_users_today?.toLocaleString() || '0', icon: '🟢', color: 'teal' },
    { label: 'Tokens Used Today', value: stats?.tokens_used_today?.toLocaleString() || '0', icon: '⚡', color: 'red' },
  ];

  return (
    <div className="overview-tab">
      <div className="stats-grid">
        {statCards.map((stat) => (
          <div key={stat.label} className={`stat-card ${stat.color}`}>
            <div className="stat-icon">{stat.icon}</div>
            <div className="stat-content">
              <div className="stat-value">{stat.value}</div>
              <div className="stat-label">{stat.label}</div>
            </div>
          </div>
        ))}
      </div>

      <div className="overview-sections">
        <section className="section-card">
          <h2>System Health</h2>
          <div className="health-grid">
            <div className="health-item healthy">
              <span className="health-indicator"></span>
              <span>API Status</span>
              <span className="health-status">Operational</span>
            </div>
            <div className="health-item healthy">
              <span className="health-indicator"></span>
              <span>Database</span>
              <span className="health-status">Connected</span>
            </div>
            <div className="health-item healthy">
              <span className="health-indicator"></span>
              <span>Memory Service</span>
              <span className="health-status">Running</span>
            </div>
            <div className="health-item warning">
              <span className="health-indicator"></span>
              <span>Queue Workers</span>
              <span className="health-status">2/3 Running</span>
            </div>
          </div>
        </section>

        <section className="section-card">
          <h2>Quick Actions</h2>
          <div className="quick-actions">
            <button className="action-btn">➕ Invite User</button>
            <button className="action-btn">🏢 Create Organization</button>
            <button className="action-btn">📊 Export Analytics</button>
            <button className="action-btn">🔍 View Audit Logs</button>
          </div>
        </section>
      </div>
    </div>
  );
};

// Users Tab
const UsersTab: React.FC<{
  users: User[];
  loading: boolean;
  page: number;
  setPage: (page: number) => void;
  search: string;
  setSearch: (search: string) => void;
}> = ({ users, loading, page, setPage, search, setSearch }) => {
  if (loading) return <div className="admin-loading"><div className="skeleton-card" /><div className="skeleton-card" /></div>;

  return (
    <div className="users-tab">
      <div className="tab-header">
        <div className="search-box">
          <input
            type="search"
            placeholder="Search users..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="search-input"
          />
        </div>
        <button className="btn-primary">+ Invite User</button>
      </div>

      <div className="table-container">
        <table className="admin-table">
          <thead>
            <tr>
              <th>User</th>
              <th>Email</th>
              <th>Status</th>
              <th>MFA</th>
              <th>Organizations</th>
              <th>Last Login</th>
              <th>Created</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {users.map((user) => (
              <tr key={user.id}>
                <td>
                  <div className="user-cell">
                    <div className="user-avatar-small">
                      {user.full_name?.[0] || user.username[0]?.toUpperCase()}
                    </div>
                    <div>
                      <span className="user-name">{user.full_name || user.username}</span>
                      <span className="user-username">@{user.username}</span>
                    </div>
                  </div>
                </td>
                <td>{user.email}</td>
                <td>
                  <span className={`status-badge ${user.is_active ? 'active' : 'inactive'}`}>
                    {user.is_active ? 'Active' : 'Inactive'}
                  </span>
                </td>
                <td>
                  <span className={`mfa-badge ${user.mfa_enabled ? 'enabled' : 'disabled'}`}>
                    {user.mfa_enabled ? '✅ Enabled' : '❌ Disabled'}
                  </span>
                </td>
                <td>{user.organization_count}</td>
                <td>{user.last_login_at ? formatDate(user.last_login_at) : 'Never'}</td>
                <td>{formatDate(user.created_at)}</td>
                <td>
                  <div className="action-buttons">
                    <button className="icon-btn" title="Edit">✏️</button>
                    <button className="icon-btn danger" title="Deactivate">🚫</button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="pagination">
        <button className="btn-secondary" onClick={() => setPage(page - 1)} disabled={page <= 1}>Previous</button>
        <span>Page {page}</span>
        <button className="btn-secondary" onClick={() => setPage(page + 1)}>Next</button>
      </div>
    </div>
  );
};

// Organizations Tab
const OrganizationsTab: React.FC<{
  organizations: Organization[];
  loading: boolean;
  page: number;
  setPage: (page: number) => void;
  search: string;
  setSearch: (search: string) => void;
}> = ({ organizations, loading, page, setPage, search, setSearch }) => {
  if (loading) return <div className="admin-loading"><div className="skeleton-card" /><div className="skeleton-card" /></div>;

  const getPlanBadge = (plan: string) => {
    const badges: Record<string, string> = {
      free: 'badge-free',
      pro: 'badge-pro',
      enterprise: 'badge-enterprise',
    };
    return badges[plan] || 'badge-free';
  };

  if (loading) return <div className="admin-loading"><div className="skeleton-card" /><div className="skeleton-card" /></div>;

  return (
    <div className="organizations-tab">
      <div className="tab-header">
        <div className="search-box">
          <input
            type="search"
            placeholder="Search organizations..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="search-input"
          />
        </div>
        <button className="btn-primary">+ Create Organization</button>
      </div>

      <div className="table-container">
        <table className="admin-table">
          <thead>
            <tr>
              <th>Organization</th>
              <th>Plan</th>
              <th>Owner</th>
              <th>Users</th>
              <th>Projects</th>
              <th>Status</th>
              <th>Created</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {organizations.map((org) => (
              <tr key={org.id}>
                <td>
                  <div className="org-cell">
                    <div className="org-avatar">{org.name[0].toUpperCase()}</div>
                    <div>
                      <span className="org-name">{org.name}</span>
                      <span className="org-slug">/{org.slug}</span>
                    </div>
                  </div>
                </td>
                <td><span className={`plan-badge ${getPlanBadge(org.plan)}`}>{org.plan}</span></td>
                <td>{org.owner_id.slice(0, 8)}...</td>
                <td>{org.user_count}</td>
                <td>{org.project_count}</td>
                <td>
                  <span className={`status-badge ${org.is_active ? 'active' : 'inactive'}`}>
                    {org.is_active ? 'Active' : 'Inactive'}
                  </span>
                </td>
                <td>{formatDate(org.created_at)}</td>
                <td>
                  <div className="action-buttons">
                    <button className="icon-btn" title="View">👁️</button>
                    <button className="icon-btn" title="Edit">✏️</button>
                    <button className="icon-btn danger" title="Deactivate">🚫</button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="pagination">
        <button className="btn-secondary" onClick={() => setPage(page - 1)} disabled={page <= 1}>Previous</button>
        <span>Page {page}</span>
        <button className="btn-secondary" onClick={() => setPage(page + 1)}>Next</button>
      </div>
    </div>
  );
};

// Analytics Tab
const AnalyticsTab: React.FC<{ stats: AdminStats | null; loading: boolean }> = ({ stats, loading }) => {
  if (loading) return <div className="admin-loading"><div className="skeleton-card" /><div className="skeleton-card" /></div>;

  return (
    <div className="analytics-tab">
      <div className="stats-grid">
        <div className="stat-card blue">
          <div className="stat-icon">👥</div>
          <div className="stat-content">
            <div className="stat-value">{stats?.total_users?.toLocaleString() || '0'}</div>
            <div className="stat-label">Total Users</div>
          </div>
        </div>
        <div className="stat-card green">
          <div className="stat-icon">🏢</div>
          <div className="stat-content">
            <div className="stat-value">{stats?.total_organizations?.toLocaleString() || '0'}</div>
            <div className="stat-label">Organizations</div>
          </div>
        </div>
        <div className="stat-card purple">
          <div className="stat-icon">💬</div>
          <div className="stat-content">
            <div className="stat-value">{stats?.total_conversations?.toLocaleString() || '0'}</div>
            <div className="stat-label">Conversations</div>
          </div>
        </div>
        <div className="stat-card orange">
          <div className="stat-icon">📡</div>
          <div className="stat-content">
            <div className="stat-value">{stats?.total_api_calls?.toLocaleString() || '0'}</div>
            <div className="stat-label">API Calls</div>
          </div>
        </div>
      </div>

      <div className="analytics-charts">
        <section className="chart-card">
          <h3>User Growth (30 days)</h3>
          <div className="chart-placeholder">📈 Chart would go here</div>
        </section>
        <section className="chart-card">
          <h3>API Usage by Endpoint</h3>
          <div className="chart-placeholder">📊 Chart would go here</div>
        </section>
        <section className="chart-card">
          <h3>Token Consumption</h3>
          <div className="chart-placeholder">⚡ Chart would go here</div>
        </section>
        <section className="chart-card">
          <h3>Error Rates</h3>
          <div className="chart-placeholder">📉 Chart would go here</div>
        </section>
      </div>
    </div>
  );
};

// Audit Tab
const AuditTab: React.FC<{
  logs: AuditLog[];
  loading: boolean;
  page: number;
  setPage: (page: number) => void;
}> = ({ logs, loading, page, setPage }) => {
  if (loading) return <div className="admin-loading"><div className="skeleton-card" /><div className="skeleton-card" /></div>;

  const getActionIcon = (action: string) => {
    if (action.includes('create')) return '➕';
    if (action.includes('update')) return '✏️';
    if (action.includes('delete')) return '🗑️';
    if (action.includes('login')) return '🔐';
    if (action.includes('invite')) return '📨';
    return '📝';
  };

  return (
    <div className="audit-tab">
      <div className="tab-header">
        <h2>Audit Logs</h2>
        <div className="filter-group">
          <select className="filter-select" style={{ width: 'auto' }}>
            <option value="all">All Actions</option>
            <option value="create">Create</option>
            <option value="update">Update</option>
            <option value="delete">Delete</option>
            <option value="login">Login</option>
          </select>
        </div>
      </div>

      <div className="table-container">
        <table className="admin-table">
          <thead>
            <tr>
              <th>Time</th>
              <th>Action</th>
              <th>Resource</th>
              <th>User</th>
              <th>Organization</th>
              <th>IP Address</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {logs.map((log) => (
              <tr key={log.id}>
                <td>{formatDate(log.created_at)}</td>
                <td>
                  <span className="action-cell">
                    <span className="action-icon">{getActionIcon(log.action)}</span>
                    <span className="action-name">{log.action}</span>
                  </span>
                </td>
                <td>
                  <span className="resource-type">{log.resource_type}</span>
                  {log.resource_id && <span className="resource-id">{log.resource_id.slice(0, 12)}...</span>}
                </td>
                <td>{log.user_id?.slice(0, 8) + '...' || 'System'}</td>
                <td>{log.organization_id?.slice(0, 8) + '...' || '-'}</td>
                <td>{log.ip_address || '-'}</td>
                <td>
                  <span className={`status-badge ${log.success ? 'success' : 'error'}`}>
                    {log.success ? 'Success' : 'Failed'}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="pagination">
        <button className="btn-secondary" onClick={() => setPage(page - 1)} disabled={page <= 1}>Previous</button>
        <span>Page {page}</span>
        <button className="btn-secondary" onClick={() => setPage(page + 1)}>Next</button>
      </div>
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

export default Admin;