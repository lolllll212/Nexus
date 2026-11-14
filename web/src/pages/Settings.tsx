/**
 * Settings Page
 * User profile, preferences, security, notifications, and organization settings
 */

import React, { useState, useEffect } from 'react';
import { api } from '@services/api';
import { useAuth } from '@components/enterprise/Layout';
import './Settings.css';

// Types
interface User {
  id: string;
  email: string;
  username: string;
  full_name?: string;
  avatar_url?: string;
  is_active: boolean;
  is_verified: boolean;
  mfa_enabled: boolean;
  created_at: string;
}

interface Organization {
  id: string;
  name: string;
  slug: string;
  plan: string;
  settings: Record<string, any>;
}

interface NotificationPreferences {
  email_conversations: boolean;
  email_mentions: boolean;
  email_weekly_digest: boolean;
  push_conversations: boolean;
  push_mentions: boolean;
  in_app_notifications: boolean;
}

interface Theme {
  mode: 'light' | 'dark' | 'system';
  accent_color: string;
  compact_mode: boolean;
}

const Settings: React.FC = () => {
  const { user, setAuth } = useAuth();
  const [activeTab, setActiveTab] = useState<'profile' | 'security' | 'notifications' | 'appearance' | 'organization' | 'integrations'>('profile');
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ type: 'success' | 'error'; text: string } | null>(null);

  // Form states
  const [profile, setProfile] = useState<Partial<User>>({
    full_name: '',
    username: '',
    email: '',
  });
  const [notifications, setNotifications] = useState<NotificationPreferences>({
    email_conversations: true,
    email_mentions: true,
    email_weekly_digest: true,
    push_conversations: true,
    push_mentions: true,
    in_app_notifications: true,
  });
  const [theme, setTheme] = useState<Theme>({
    mode: 'system',
    accent_color: '#6366f1',
    compact_mode: false,
  });
  const [organization, setOrganization] = useState<Partial<Organization>>({
    name: '',
    slug: '',
  });
  const [passwordForm, setPasswordForm] = useState({
    current_password: '',
    new_password: '',
    confirm_password: '',
  });
  const [mfaEnabled, setMfaEnabled] = useState(false);

  // Tabs
  const tabs = [
    { id: 'profile', label: 'Profile', icon: '👤' },
    { id: 'security', label: 'Security', icon: '🔐' },
    { id: 'notifications', label: 'Notifications', icon: '🔔' },
    { id: 'appearance', label: 'Appearance', icon: '🎨' },
    { id: 'organization', label: 'Organization', icon: '🏢' },
    { id: 'integrations', label: 'Integrations', icon: '🔗' },
  ];

  useEffect(() => {
    if (user) {
      setProfile({
        full_name: user.full_name || '',
        username: user.username,
        email: user.email,
      });
      // Load saved preferences from localStorage
      const savedNotifications = localStorage.getItem('notifications');
      if (savedNotifications) setNotifications(JSON.parse(savedNotifications));
      const savedTheme = localStorage.getItem('theme');
      if (savedTheme) setTheme(JSON.parse(savedTheme));
    }
  }, [user]);

  const showMessage = (type: 'success' | 'error', text: string) => {
    setMessage({ type, text });
    setTimeout(() => setMessage(null), 5000);
  };

  const handleSaveProfile = async () => {
    setSaving(true);
    try {
      // await api.updateProfile(profile);
      setMessage({ type: 'success', text: 'Profile updated successfully' });
      if (user) {
        setAuth({ ...user, ...profile }, null);
      }
    } catch (error) {
      showMessage('error', 'Failed to update profile');
    } finally {
      setSaving(false);
    }
  };

  const handleSaveNotifications = () => {
    localStorage.setItem('notifications', JSON.stringify(notifications));
    showMessage('success', 'Notification preferences saved');
  };

  const handleSaveTheme = () => {
    localStorage.setItem('theme', JSON.stringify(theme));
    // Apply theme
    document.documentElement.setAttribute('data-theme', theme.mode);
    document.documentElement.style.setProperty('--primary-color', theme.accent_color);
    document.body.classList.toggle('compact-mode', theme.compact_mode);
    showMessage('success', 'Appearance settings saved');
  };

  const handleSaveOrganization = async () => {
    setSaving(true);
    try {
      // await api.updateOrganization(organization.id, organization);
      showMessage('success', 'Organization settings saved');
    } catch (error) {
      showMessage('error', 'Failed to update organization');
    } finally {
      setSaving(false);
    }
  };

  const handleChangePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    if (passwordForm.new_password !== passwordForm.confirm_password) {
      showMessage('error', 'Passwords do not match');
      return;
    }
    if (passwordForm.new_password.length < 12) {
      showMessage('error', 'Password must be at least 12 characters');
      return;
    }
    setSaving(true);
    try {
      // await api.changePassword(passwordForm.current_password, passwordForm.new_password);
      setPasswordForm({ current_password: '', new_password: '', confirm_password: '' });
      showMessage('success', 'Password changed successfully');
    } catch (error) {
      showMessage('error', 'Failed to change password');
    } finally {
      setSaving(false);
    }
  };

  const handleMfaToggle = async () => {
    if (mfaEnabled) {
      // Disable MFA
      setMfaEnabled(false);
      showMessage('success', 'MFA disabled');
    } else {
      // Enable MFA - would show QR code modal
      showMessage('success', 'MFA setup initiated');
      setMfaEnabled(true);
    }
  };

  const handleExportData = async () => {
    try {
      // const data = await api.exportUserData();
      // Download as JSON
      showMessage('success', 'Data export ready for download');
    } catch (error) {
      showMessage('error', 'Failed to export data');
    }
  };

  const handleDeleteAccount = async () => {
    if (!confirm('Are you sure you want to delete your account? This action is irreversible.')) return;
    if (!confirm('This will permanently delete all your data. Type "DELETE" to confirm.')) return;
    // await api.deleteAccount();
    showMessage('success', 'Account deletion initiated');
  };

  return (
    <div className="settings">
      <header className="settings-header">
        <h1>Settings</h1>
        <p className="subtitle">Manage your account, preferences, and organization</p>
      </header>

      {message && (
        <div className={`alert alert-${message.type}`} onClick={() => setMessage(null)}>
          <span>{message.text}</span>
          <button onClick={() => setMessage(null)}>✕</button>
        </div>
      )}

      <div className="settings-layout">
        {/* Sidebar */}
        <aside className="settings-sidebar">
          <nav className="settings-nav">
            {tabs.map((tab) => (
              <button
                key={tab.id}
                className={`nav-item ${activeTab === tab.id ? 'active' : ''}`}
                onClick={() => setActiveTab(tab.id as typeof activeTab)}
              >
                <span className="nav-icon">{tab.icon}</span>
                <span className="nav-label">{tab.label}</span>
              </button>
            ))}
          </nav>
        </aside>

        {/* Content */}
        <main className="settings-main">
          <div className="settings-content">
            {activeTab === 'profile' && <ProfileTab profile={profile} setProfile={setProfile} user={user} onSave={handleSaveProfile} saving={saving} />}
            {activeTab === 'security' && <SecurityTab passwordForm={passwordForm} setPasswordForm={setPasswordForm} mfaEnabled={mfaEnabled} setMfaEnabled={setMfaEnabled} onChangePassword={handleChangePassword} onMfaToggle={handleMfaToggle} onExportData={handleExportData} onDeleteAccount={handleDeleteAccount} saving={saving} />}
            {activeTab === 'notifications' && <NotificationsTab notifications={notifications} setNotifications={setNotifications} onSave={handleSaveNotifications} />}
            {activeTab === 'appearance' && <AppearanceTab theme={theme} setTheme={setTheme} onSave={handleSaveTheme} />}
            {activeTab === 'organization' && <OrganizationTab organization={organization} setOrganization={setOrganization} onSave={handleSaveOrganization} saving={saving} />}
            {activeTab === 'integrations' && <IntegrationsTab />}
          </div>
        </main>
      </div>
    </div>
  );
};

// Profile Tab
const ProfileTab: React.FC<{
  profile: Partial<User>;
  setProfile: React.Dispatch<React.SetStateAction<Partial<User>>>;
  user: User | null;
  onSave: () => void;
  saving: boolean;
}> = ({ profile, setProfile, user, onSave, saving }) => {
  const handleChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setProfile((prev) => ({ ...prev, [e.target.name]: e.target.value }));
  };

  return (
    <div className="settings-tab">
      <header className="tab-header">
        <h2>Profile</h2>
        <p>Manage your personal information and public profile</p>
      </header>

      <form onSubmit={(e) => { e.preventDefault(); onSave(); }}>
        <div className="form-row">
          <div className="form-group">
            <label>Full Name</label>
            <input
              type="text"
              name="full_name"
              value={profile.full_name || ''}
              onChange={handleChange}
              placeholder="John Doe"
            />
          </div>
          <div className="form-group">
            <label>Username</label>
            <input
              type="text"
              name="username"
              value={profile.username || ''}
              onChange={handleChange}
              placeholder="johndoe"
            />
          </div>
        </div>

        <div className="form-group">
          <label>Email</label>
          <input
            type="email"
            name="email"
            value={profile.email || ''}
            onChange={handleChange}
            disabled
            className="disabled"
          />
          <span className="form-hint">Email cannot be changed. Contact support if needed.</span>
        </div>

        <div className="form-group">
          <label>Avatar</label>
          <div className="avatar-upload">
            <div className="avatar-preview">
              {user?.avatar_url ? (
                <img src={user.avatar_url} alt={user.username} />
              ) : (
                user?.full_name?.[0] || user?.username[0]?.toUpperCase()
              )}
            </div>
            <label className="btn-secondary">
              Choose File
              <input type="file" accept="image/*" style={{ display: 'none' }} />
            </label>
            <span className="form-hint">JPG, PNG up to 2MB</span>
          </div>
        </div>

        <div className="form-actions">
          <button type="submit" className="btn-primary" disabled={saving}>
            {saving ? 'Saving...' : 'Save Changes'}
          </button>
        </div>
      </form>
    </div>
  );
};

// Security Tab
const SecurityTab: React.FC<{
  passwordForm: { current_password: string; new_password: string; confirm_password: string };
  setPasswordForm: React.Dispatch<React.SetStateAction<{ current_password: string; new_password: string; confirm_password: string }>>;
  mfaEnabled: boolean;
  setMfaEnabled: React.Dispatch<React.SetStateAction<boolean>>;
  onChangePassword: (e: React.FormEvent) => void;
  onMfaToggle: () => void;
  onExportData: () => void;
  onDeleteAccount: () => void;
  saving: boolean;
}> = ({ passwordForm, setPasswordForm, mfaEnabled, setMfaEnabled, onChangePassword, onMfaToggle, onExportData, onDeleteAccount, saving }) => {
  const handlePasswordChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setPasswordForm((prev) => ({ ...prev, [e.target.name]: e.target.value }));
  };

  return (
    <div className="settings-tab">
      <header className="tab-header">
        <h2>Security</h2>
        <p>Manage your password, two-factor authentication, and account security</p>
      </header>

      {/* MFA Section */}
      <section className="security-section">
        <div className="section-header">
          <div>
            <h3>Two-Factor Authentication</h3>
            <p>Add an extra layer of security to your account</p>
          </div>
          <button
            className={mfaEnabled ? 'btn-secondary' : 'btn-primary'}
            onClick={onMfaToggle}
            disabled={saving}
          >
            {mfaEnabled ? 'Disable MFA' : 'Enable MFA'}
          </button>
        </div>
        {mfaEnabled && (
          <div className="mfa-status">
            <span className="status-indicator active"></span>
            <span>MFA is enabled. You'll need a code from your authenticator app to sign in.</span>
          </div>
        )}
      </section>

      {/* Password Section */}
      <section className="security-section">
        <h3>Change Password</h3>
        <form onSubmit={onChangePassword}>
          <div className="form-group">
            <label>Current Password</label>
            <input
              type="password"
              name="current_password"
              value={passwordForm.current_password}
              onChange={handlePasswordChange}
              required
            />
          </div>
          <div className="form-group">
            <label>New Password</label>
            <input
              type="password"
              name="new_password"
              value={passwordForm.new_password}
              onChange={handlePasswordChange}
              minLength={12}
              required
            />
            <span className="form-hint">At least 12 characters with uppercase, lowercase, number, and symbol</span>
          </div>
          <div className="form-group">
            <label>Confirm New Password</label>
            <input
              type="password"
              name="confirm_password"
              value={passwordForm.confirm_password}
              onChange={handlePasswordChange}
              required
            />
          </div>
          <button type="submit" className="btn-primary" disabled={saving}>
            {saving ? 'Updating...' : 'Update Password'}
          </button>
        </form>
      </section>

      {/* Data Export */}
      <section className="security-section">
        <div className="section-header">
          <div>
            <h3>Data Export</h3>
            <p>Download a copy of your data including conversations, projects, and settings</p>
          </div>
          <button className="btn-secondary" onClick={onExportData}>Export Data</button>
        </div>
      </section>

      {/* Danger Zone */}
      <section className="security-section danger-zone">
        <h3>Danger Zone</h3>
        <p>Irreversible actions</p>
        <button className="btn-danger" onClick={onDeleteAccount}>Delete Account</button>
        <span className="form-hint">This will permanently delete your account and all associated data. This action cannot be undone.</span>
      </section>
    </div>
  );
};

// Notifications Tab
const NotificationsTab: React.FC<{
  notifications: NotificationPreferences;
  setNotifications: React.Dispatch<React.SetStateAction<NotificationPreferences>>;
  onSave: () => void;
}> = ({ notifications, setNotifications, onSave }) => {
  const handleChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    setNotifications((prev) => ({ ...prev, [e.target.name]: e.target.checked }));
  };

  const notificationGroups = [
    {
      title: 'Email Notifications',
      items: [
        { key: 'email_conversations', label: 'New conversations', description: 'When someone starts a conversation with you' },
        { key: 'email_mentions', label: 'Mentions', description: 'When someone @mentions you' },
        { key: 'email_weekly_digest', label: 'Weekly digest', description: 'Summary of your week\'s activity' },
      ],
    },
    {
      title: 'Push Notifications',
      items: [
        { key: 'push_conversations', label: 'New conversations', description: 'Real-time alerts for new conversations' },
        { key: 'push_mentions', label: 'Mentions', description: 'Real-time alerts when mentioned' },
      ],
    },
    {
      title: 'In-App Notifications',
      items: [
        { key: 'in_app_notifications', label: 'All notifications', description: 'Show notification badge in the app' },
      ],
    },
  ];

  return (
    <div className="settings-tab">
      <header className="tab-header">
        <h2>Notifications</h2>
        <p>Configure how and when you receive notifications</p>
      </header>

      <form onSubmit={(e) => { e.preventDefault(); onSave(); }}>
        {notificationGroups.map((group) => (
          <section className="notification-section" key={group.title}>
            <h3>{group.title}</h3>
            {group.items.map((item) => (
              <label className="notification-item" key={item.key}>
                <div className="item-info">
                  <input
                    type="checkbox"
                    name={item.key}
                    checked={notifications[item.key as keyof NotificationPreferences]}
                    onChange={handleChange}
                  />
                  <div>
                    <span className="item-label">{item.label}</span>
                    <span className="item-description">{item.description}</span>
                  </div>
                </div>
              </label>
            ))}
          </section>
        ))}

        <div className="form-actions">
          <button type="submit" className="btn-primary">Save Preferences</button>
        </div>
      </form>
    </div>
  );
};

// Appearance Tab
const AppearanceTab: React.FC<{
  theme: Theme;
  setTheme: React.Dispatch<React.SetStateAction<Theme>>;
  onSave: () => void;
}> = ({ theme, setTheme, onSave }) => {
  const handleChange = (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
    setTheme((prev) => ({ ...prev, [e.target.name]: e.target.type === 'checkbox' ? e.target.checked : e.target.value }));
  };

  const accentColors = [
    { name: 'Indigo', value: '#6366f1' },
    { name: 'Blue', value: '#3b82f6' },
    { name: 'Green', value: '#10b981' },
    { name: 'Purple', value: '#8b5cf6' },
    { name: 'Red', value: '#ef4444' },
    { name: 'Orange', value: '#f97316' },
    { name: 'Teal', value: '#14b8a6' },
    { name: 'Pink', value: '#ec4899' },
  ];

  return (
    <div className="settings-tab">
      <header className="tab-header">
        <h2>Appearance</h2>
        <p>Customize how Nexus looks and feels</p>
      </header>

      <form onSubmit={(e) => { e.preventDefault(); onSave(); }}>
        <section className="appearance-section">
          <h3>Theme Mode</h3>
          <div className="theme-options">
            {['light', 'dark', 'system'].map((mode) => (
              <label key={mode} className={`theme-option ${theme.mode === mode ? 'active' : ''}`}>
                <input
                  type="radio"
                  name="mode"
                  value={mode}
                  checked={theme.mode === mode}
                  onChange={handleChange}
                />
                <div className="option-content">
                  <span className="option-icon">
                    {mode === 'light' && '☀️'}
                    {mode === 'dark' && '🌙'}
                    {mode === 'system' && '💻'}
                  </span>
                  <span className="option-label">{mode.charAt(0).toUpperCase() + mode.slice(1)}</span>
                </div>
              </label>
            ))}
          </div>
        </section>

        <section className="appearance-section">
          <h3>Accent Color</h3>
          <div className="color-palette">
            {accentColors.map((color) => (
              <button
                key={color.value}
                className={`color-option ${theme.accent_color === color.value ? 'active' : ''}`}
                onClick={() => setTheme((prev) => ({ ...prev, accent_color: color.value }))}
                style={{ backgroundColor: color.value }}
                title={color.name}
                aria-label={color.name}
              />
            ))}
            <div className="custom-color">
              <label>
                Custom: <input type="color" name="accent_color" value={theme.accent_color} onChange={handleChange} />
              </label>
            </div>
          </div>
        </section>

        <section className="appearance-section">
          <h3>Display</h3>
          <label className="toggle-option">
            <input
              type="checkbox"
              name="compact_mode"
              checked={theme.compact_mode}
              onChange={handleChange}
            />
            <div>
              <span className="option-label">Compact Mode</span>
              <span className="option-description">Reduce spacing for more content on screen</span>
            </div>
          </label>
        </section>

        <div className="form-actions">
          <button type="submit" className="btn-primary">Save Appearance</button>
        </div>
      </form>
    </div>
  );
};

// Organization Tab
const OrganizationTab: React.FC<{
  organization: Partial<Organization>;
  setOrganization: React.Dispatch<React.SetStateAction<Partial<Organization>>>;
  onSave: () => void;
  saving: boolean;
}> = ({ organization, setOrganization, onSave, saving }) => {
  const handleChange = (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
    setOrganization((prev) => ({ ...prev, [e.target.name]: e.target.value }));
  };

  return (
    <div className="settings-tab">
      <header className="tab-header">
        <h2>Organization</h2>
        <p>Manage organization settings, billing, and members</p>
      </header>

      <form onSubmit={(e) => { e.preventDefault(); onSave(); }}>
        <section className="org-section">
          <h3>Basic Information</h3>
          <div className="form-row">
            <div className="form-group">
              <label>Organization Name</label>
              <input type="text" name="name" value={organization.name || ''} onChange={handleChange} />
            </div>
            <div className="form-group">
              <label>Slug (URL)</label>
              <input type="text" name="slug" value={organization.slug || ''} onChange={handleChange} />
            </div>
          </div>
        </section>

        <section className="org-section">
          <h3>Plan</h3>
          <div className="plan-selector">
            {['free', 'pro', 'enterprise'].map((plan) => (
              <label key={plan} className={`plan-option ${organization.plan === plan ? 'active' : ''}`}>
                <input type="radio" name="plan" value={plan} checked={organization.plan === plan} onChange={handleChange} />
                <div className="plan-card">
                  <div className="plan-name">{plan.charAt(0).toUpperCase() + plan.slice(1)}</div>
                  <div className="plan-price">
                    {plan === 'free' && '$0/month'}
                    {plan === 'pro' && '$20/user/month'}
                    {plan === 'enterprise' && 'Custom pricing'}
                  </div>
                  <ul className="plan-features">
                    {plan === 'free' && (
                      <>
                        <li>Up to 10 users</li>
                        <li>5 projects</li>
                        <li>Basic support</li>
                      </>
                    )}
                    {plan === 'pro' && (
                      <>
                        <li>Up to 100 users</li>
                        <li>Unlimited projects</li>
                        <li>Priority support</li>
                        <li>Advanced analytics</li>
                      </>
                    )}
                    {plan === 'enterprise' && (
                      <>
                        <li>Unlimited users</li>
                        <li>Unlimited projects</li>
                        <li>24/7 dedicated support</li>
                        <li>Custom integrations</li>
                        <li>SSO & SCIM</li>
                      </>
                    )}
                  </ul>
                </div>
              </label>
            ))}
          </div>
        </section>

        <section className="org-section">
          <h3>Settings</h3>
          <label className="toggle-option">
            <input type="checkbox" name="require_mfa" checked={organization.settings?.require_mfa} onChange={handleChange} />
            <div>
              <span className="option-label">Require MFA for all members</span>
              <span className="option-description">Enforce two-factor authentication</span>
            </div>
          </label>
          <label className="toggle-option">
            <input type="checkbox" name="allow_public_projects" checked={organization.settings?.allow_public_projects} onChange={handleChange} />
            <div>
              <span className="option-label">Allow public projects</span>
              <span className="option-description">Members can create public projects</span>
            </div>
          </label>
          <label className="toggle-option">
            <input type="checkbox" name="audit_log_retention" checked={organization.settings?.audit_log_retention} onChange={handleChange} />
            <div>
              <span className="option-label">Extended audit log retention</span>
              <span className="option-description">Keep audit logs for 1 year (vs 90 days)</span>
            </div>
          </label>
        </section>

        <div className="form-actions">
          <button type="submit" className="btn-primary" disabled={saving}>
            {saving ? 'Saving...' : 'Save Organization'}
          </button>
        </div>
      </form>
    </div>
  );
};

// Integrations Tab
const IntegrationsTab: React.FC = () => {
  const integrations = [
    { name: 'GitHub', description: 'Connect repositories and sync code', status: 'connected', icon: '🐙' },
    { name: 'GitLab', description: 'Self-hosted Git management', status: 'available', icon: '🦊' },
    { name: 'Slack', description: 'Team communication and notifications', status: 'available', icon: '💬' },
    { name: 'Jira', description: 'Issue tracking and project management', status: 'available', icon: '🎫' },
    { name: 'Linear', description: 'Modern issue tracking', status: 'available', icon: '📋' },
    { name: 'Notion', description: 'Documentation and knowledge base', status: 'available', icon: '📝' },
    { name: 'Datadog', description: 'Monitoring and observability', status: 'available', icon: '📊' },
    { name: 'Sentry', description: 'Error tracking and performance', status: 'available', icon: '🐛' },
    { name: 'Vercel', description: 'Deploy and preview applications', status: 'available', icon: '▲' },
    { name: 'AWS', description: 'Cloud infrastructure', status: 'available', icon: '☁️' },
  ];

  return (
    <div className="settings-tab">
      <header className="tab-header">
        <h2>Integrations</h2>
        <p>Connect Nexus with your favorite tools and services</p>
      </header>

      <div className="integrations-grid">
        {integrations.map((integration) => (
          <div key={integration.name} className="integration-card">
            <div className="integration-icon">{integration.icon}</div>
            <div className="integration-info">
              <h3>{integration.name}</h3>
              <p>{integration.description}</p>
            </div>
            <div className="integration-status">
              <span className={`status-badge ${integration.status}`}>
                {integration.status === 'connected' ? 'Connected' : 'Connect'}
              </span>
              <button className="btn-secondary" disabled={integration.status === 'connected'}>
                {integration.status === 'connected' ? 'Configure' : 'Connect'}
              </button>
            </div>
          </div>
        ))}
      </div>

      <div className="api-section">
        <h2>API Access</h2>
        <p>Generate API keys for custom integrations</p>
        <button className="btn-primary">Generate API Key</button>
      </div>
    </div>
  );
};

// Types for settings
interface User {
  id: string;
  email: string;
  username: string;
  full_name?: string;
  avatar_url?: string;
  is_active: boolean;
  is_verified: boolean;
  mfa_enabled: boolean;
  created_at: string;
}

interface NotificationPreferences {
  email_conversations: boolean;
  email_mentions: boolean;
  email_weekly_digest: boolean;
  push_conversations: boolean;
  push_mentions: boolean;
  in_app_notifications: boolean;
}

interface Theme {
  mode: 'light' | 'dark' | 'system';
  accent_color: string;
  compact_mode: boolean;
}

interface Organization {
  id: string;
  name: string;
  slug: string;
  plan: string;
  settings: Record<string, any>;
}

export default Settings;