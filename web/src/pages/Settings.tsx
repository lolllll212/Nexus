/**
 * Settings — the parts of this deployment that can actually be changed.
 *
 * The previous page was largely fiction: five separate handlers printed
 * "Profile updated successfully", "Password changed", "MFA enabled",
 * "Notifications saved" and "Organization updated" without issuing a single
 * request, and it re-declared four interfaces at the bottom of the file which
 * produced four `no-redeclare` errors and an uncontrolled/controlled checkbox
 * warning. There is no user record to update, no password, and no MFA in an
 * API-key deployment, so those forms are gone.
 *
 * What remains is real: the API key (the identity), the theme, and a
 * diagnostics panel reading live backend health.
 */

import React, { useCallback, useEffect, useState } from 'react';
import {
  Check,
  Copy,
  Info,
  KeyRound,
  LogOut,
  Moon,
  Palette,
  RefreshCw,
  Shield,
  Sun,
  User as UserIcon,
} from 'lucide-react';
import {
  api,
  API_ORIGIN,
  ApiError,
  getApiKey,
} from '@services/api';
import { useAuth } from '@components/enterprise/Layout';
import { ErrorState, LoadingState, Notice, PageHeader, Spinner } from '@components/ui';
import { formatNumber } from '@utils/format';
import './Settings.css';

type Tab = 'connection' | 'profile' | 'appearance' | 'diagnostics';

type ThemeChoice = 'light' | 'dark';

const THEME_KEY = 'nexus_theme';

function readTheme(): ThemeChoice {
  try {
    return localStorage.getItem(THEME_KEY) === 'dark' ? 'dark' : 'light';
  } catch {
    return 'light';
  }
}

function maskKey(key: string): string {
  if (!key) return '—';
  if (key.length <= 8) return '••••';
  return `${key.slice(0, 4)}${'•'.repeat(Math.min(18, key.length - 8))}${key.slice(-4)}`;
}

const Settings: React.FC = () => {
  const { user, organization, error: authError, connect, refresh, logout } = useAuth();

  const [tab, setTab] = useState<Tab>('connection');

  const [storedKey, setStoredKey] = useState(() => getApiKey());
  const [keyDraft, setKeyDraft] = useState('');
  const [connecting, setConnecting] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [notice, setNotice] = useState<{ tone: 'success' | 'danger' | 'info'; text: string } | null>(
    null
  );

  const [theme, setTheme] = useState<ThemeChoice>(readTheme);

  const [health, setHealth] = useState<{ status: string; tools_loaded?: number } | null>(null);
  const [healthLoading, setHealthLoading] = useState(true);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const loadHealth = useCallback(async () => {
    setHealthLoading(true);
    setHealthError(null);
    try {
      setHealth(await api.getHealth());
    } catch (err) {
      setHealth(null);
      setHealthError(err instanceof ApiError ? err.detail : 'Could not reach the backend.');
    } finally {
      setHealthLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadHealth();
  }, [loadHealth]);

  // Apply and persist the theme. The shell reads `nexus_theme` on boot.
  const applyTheme = (next: ThemeChoice) => {
    setTheme(next);
    document.documentElement.dataset.theme = next;
    try {
      localStorage.setItem(THEME_KEY, next);
    } catch {
      /* storage unavailable */
    }
  };

  const handleConnect = async (event: React.FormEvent) => {
    event.preventDefault();
    const trimmed = keyDraft.trim();
    if (!trimmed) {
      setNotice({ tone: 'danger', text: 'Enter an API key first.' });
      return;
    }

    setConnecting(true);
    setNotice(null);
    try {
      await connect(trimmed);
      setStoredKey(getApiKey());
      setKeyDraft('');
      setNotice({ tone: 'success', text: 'Connected. Requests now use the new key.' });
    } catch (err) {
      setNotice({
        tone: 'danger',
        text: err instanceof ApiError ? err.detail : 'That key could not be verified.',
      });
    } finally {
      setConnecting(false);
    }
  };

  const handleRefresh = async () => {
    setRefreshing(true);
    setNotice(null);
    try {
      await refresh();
      await loadHealth();
      setNotice({ tone: 'success', text: 'Connection re-checked.' });
    } catch (err) {
      setNotice({
        tone: 'danger',
        text: err instanceof ApiError ? err.detail : 'Could not re-check the connection.',
      });
    } finally {
      setRefreshing(false);
    }
  };

  const copyDiagnostics = async () => {
    const report = [
      '# NEXUS diagnostics',
      `origin: ${API_ORIGIN}`,
      `user-agent: ${navigator.userAgent}`,
      `theme: ${theme}`,
      `api-key: ${maskKey(storedKey)}`,
      `health: ${health ? `${health.status} (${health.tools_loaded ?? 0} tools)` : (healthError ?? 'unknown')}`,
      `identity: ${user ? `${user.username} <${user.email}>` : 'unresolved'}`,
      `tenant: ${organization?.name ?? 'unknown'}`,
      `time: ${new Date().toISOString()}`,
    ].join('\n');

    try {
      await navigator.clipboard.writeText(report);
      setCopied(true);
      setTimeout(() => setCopied(false), 2200);
    } catch {
      console.log(report);
      setNotice({ tone: 'info', text: 'Clipboard blocked; diagnostics were printed to the console.' });
    }
  };

  const tabs: { id: Tab; label: string; icon: React.ComponentType<{ size?: number }> }[] = [
    { id: 'connection', label: 'Connection', icon: KeyRound },
    { id: 'profile', label: 'Identity', icon: UserIcon },
    { id: 'appearance', label: 'Appearance', icon: Palette },
    { id: 'diagnostics', label: 'Diagnostics', icon: Info },
  ];

  return (
    <div className="settings">
      <PageHeader
        title="Settings"
        subtitle="Connection, identity, appearance, and diagnostics for this instance."
      />

      <div className="settings-layout">
        <nav className="settings-nav" aria-label="Settings sections">
          {tabs.map((entry) => {
            const Icon = entry.icon;
            return (
              <button
                key={entry.id}
                type="button"
                className={`settings-nav-item${tab === entry.id ? ' active' : ''}`}
                onClick={() => setTab(entry.id)}
                aria-current={tab === entry.id ? 'page' : undefined}
              >
                <Icon size={15} />
                {entry.label}
              </button>
            );
          })}
        </nav>

        <div className="settings-panel">
          {notice && (
            <Notice tone={notice.tone} onDismiss={() => setNotice(null)}>
              {notice.text}
            </Notice>
          )}

          {tab === 'connection' && (
            <section aria-labelledby="connection-heading">
              <h2 id="connection-heading">Connection</h2>
              <p className="settings-hint">
                NEXUS has no login directory: the API key <em>is</em> the identity. Every request
                sends it as <code>Authorization: Bearer …</code>. Keys are configured server-side in{' '}
                <code>NEXUS_API_KEYS</code>.
              </p>

              <div className="settings-status" role="status">
                <span
                  className={`settings-status-dot${authError ? ' bad' : ' ok'}`}
                  aria-hidden="true"
                />
                <div>
                  <strong>{authError ? 'Not connected' : 'Connected'}</strong>
                  <p>{authError ?? `Using key ${maskKey(storedKey)}`}</p>
                </div>
                <button
                  type="button"
                  className="nx-btn"
                  onClick={() => void handleRefresh()}
                  disabled={refreshing}
                >
                  {refreshing ? <Spinner label="Checking" /> : <RefreshCw size={14} aria-hidden="true" />}
                  {refreshing ? 'Checking…' : 'Re-check'}
                </button>
              </div>

              <form className="nx-form settings-form" onSubmit={handleConnect}>
                <label className="nx-field">
                  <span className="nx-field-label">Replace API key</span>
                  <input
                    className="nx-input"
                    type="password"
                    value={keyDraft}
                    onChange={(event) => setKeyDraft(event.target.value)}
                    placeholder="sk-…"
                    autoComplete="off"
                    spellCheck={false}
                  />
                  <span className="settings-field-hint">
                    Stored in this browser's localStorage only. Nothing is sent anywhere except the
                    backend.
                  </span>
                </label>

                <div className="settings-actions">
                  <button
                    type="submit"
                    className="nx-btn nx-btn--primary"
                    disabled={connecting || !keyDraft.trim()}
                  >
                    {connecting ? <Spinner label="Connecting" /> : <KeyRound size={14} aria-hidden="true" />}
                    {connecting ? 'Connecting…' : 'Save and verify'}
                  </button>
                  <button
                    type="button"
                    className="nx-btn"
                    onClick={() => void logout()}
                  >
                    <LogOut size={14} aria-hidden="true" />
                    Forget key and sign out
                  </button>
                </div>
              </form>
            </section>
          )}

          {tab === 'profile' && (
            <section aria-labelledby="profile-heading">
              <h2 id="profile-heading">Identity</h2>
              <p className="settings-hint">
                Read-only. This identity is derived from the API key's tenant; there is no user
                record to edit, no password, and no MFA in this deployment.
              </p>

              <dl className="settings-facts">
                <div>
                  <dt>Operator</dt>
                  <dd>{user?.full_name || user?.username || 'Local operator'}</dd>
                </div>
                <div>
                  <dt>Email</dt>
                  <dd>{user?.email ?? '—'}</dd>
                </div>
                <div>
                  <dt>Workspace</dt>
                  <dd>{organization?.name ?? '—'}</dd>
                </div>
                <div>
                  <dt>Plan</dt>
                  <dd>{organization?.plan ?? '—'}</dd>
                </div>
                <div>
                  <dt>Role</dt>
                  <dd>
                    {user?.is_admin ? (
                      <span className="settings-role">
                        <Shield size={12} aria-hidden="true" /> Administrator
                      </span>
                    ) : (
                      'Operator'
                    )}
                  </dd>
                </div>
                <div>
                  <dt>Key</dt>
                  <dd className="settings-mono">{maskKey(storedKey)}</dd>
                </div>
              </dl>
            </section>
          )}

          {tab === 'appearance' && (
            <section aria-labelledby="appearance-heading">
              <h2 id="appearance-heading">Appearance</h2>
              <p className="settings-hint">
                A single warm-light theme is the default across the shell and the chat workspace.
                Dark mode is opt-in and never follows the OS automatically.
              </p>

              <div className="theme-options" role="radiogroup" aria-label="Theme">
                <button
                  type="button"
                  role="radio"
                  aria-checked={theme === 'light'}
                  className={`theme-option${theme === 'light' ? ' selected' : ''}`}
                  onClick={() => applyTheme('light')}
                >
                  <span className="theme-swatch theme-swatch--light" aria-hidden="true" />
                  <span className="theme-option-body">
                    <strong>
                      <Sun size={14} aria-hidden="true" /> Warm light
                    </strong>
                    <span>Paper background, ink text, clay accent. Default.</span>
                  </span>
                  {theme === 'light' && <Check size={16} aria-hidden="true" />}
                </button>

                <button
                  type="button"
                  role="radio"
                  aria-checked={theme === 'dark'}
                  className={`theme-option${theme === 'dark' ? ' selected' : ''}`}
                  onClick={() => applyTheme('dark')}
                >
                  <span className="theme-swatch theme-swatch--dark" aria-hidden="true" />
                  <span className="theme-option-body">
                    <strong>
                      <Moon size={14} aria-hidden="true" /> Deep ink
                    </strong>
                    <span>Low-light variant of the same palette.</span>
                  </span>
                  {theme === 'dark' && <Check size={16} aria-hidden="true" />}
                </button>
              </div>
            </section>
          )}

          {tab === 'diagnostics' && (
            <section aria-labelledby="diagnostics-heading">
              <h2 id="diagnostics-heading">Diagnostics</h2>
              <p className="settings-hint">
                Values below come from live endpoints, not local guesses.
              </p>

              {healthError ? (
                <ErrorState message={healthError} onRetry={() => void loadHealth()} />
              ) : healthLoading && !health ? (
                <LoadingState label="Reading health" rows={2} />
              ) : (
                <dl className="settings-facts">
                  <div>
                    <dt>Backend</dt>
                    <dd>{API_ORIGIN}</dd>
                  </div>
                  <div>
                    <dt>Status</dt>
                    <dd>
                      <span className={`settings-pill settings-pill--${health?.status === 'healthy' ? 'ok' : 'warn'}`}>
                        {health?.status ?? 'unknown'}
                      </span>
                    </dd>
                  </div>
                  <div>
                    <dt>Tools loaded</dt>
                    <dd>{formatNumber(health?.tools_loaded ?? 0)}</dd>
                  </div>
                  <div>
                    <dt>Theme</dt>
                    <dd>{theme}</dd>
                  </div>
                  <div>
                    <dt>Storage</dt>
                    <dd className="settings-mono">localStorage · nexus_api_key, nexus_theme</dd>
                  </div>
                </dl>
              )}

              <div className="settings-actions">
                <button type="button" className="nx-btn" onClick={() => void copyDiagnostics()}>
                  {copied ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
                  {copied ? 'Copied' : 'Copy diagnostics'}
                </button>
                <button
                  type="button"
                  className="nx-btn"
                  onClick={() => void loadHealth()}
                  disabled={healthLoading}
                >
                  <RefreshCw
                    size={14}
                    className={healthLoading ? 'nx-spin' : undefined}
                    aria-hidden="true"
                  />
                  Refresh
                </button>
              </div>
            </section>
          )}
        </div>
      </div>
    </div>
  );
};

export default Settings;
