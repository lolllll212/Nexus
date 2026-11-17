/**
 * Connect screen — not a login form.
 *
 * This deployment has no `/auth/login`: NEXUS authenticates every request with
 * a static API key listed in `NEXUS_API_KEYS`. The old screen collected an
 * email and password, POSTed them to a route that does not exist, and its error
 * path could never run because the axios interceptor hard-reloaded the page on
 * the 401 first. It also offered GitHub/Google buttons and a "Create one" link
 * to `/register`, none of which had a backend.
 *
 * The screen now asks for the one thing that works, verifies it against
 * `/v1/system/health` + `/v1/identity/me`, and sends the operator back where
 * they were headed.
 */

import React, { useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { AlertTriangle, ArrowRight, KeyRound, Loader2, ShieldCheck } from 'lucide-react';
import { ApiError } from '@services/api';
import { useAuth } from '@components/enterprise/Layout';
import './Auth.css';

interface LocationState {
  from?: string;
  reason?: string | null;
}

const Login: React.FC = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const state = (location.state ?? {}) as LocationState;
  const redirectTo = state.from || '/';

  const { connect, error: authError } = useAuth();

  const [apiKey, setApiKeyValue] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reveal, setReveal] = useState(false);

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    const trimmed = apiKey.trim();
    if (!trimmed) {
      setError('Enter the API key this instance was configured with.');
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      await connect(trimmed);
      navigate(redirectTo, { replace: true });
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.detail
          : 'Could not verify that key. Check the backend is running and try again.'
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="auth-page">
      <div className="auth-shell">
        <aside className="auth-aside">
          <div className="auth-brand">
            <span className="auth-brand-mark" aria-hidden="true">
              ◈
            </span>
            <span className="auth-brand-name">Nexus</span>
          </div>

          <div className="auth-aside-body">
            <h1>Self-hosted intelligence, one key away.</h1>
            <p>
              NEXUS runs entirely on your infrastructure. There is no account directory — the API
              key configured on the server is the identity.
            </p>

            <ul className="auth-points">
              <li>
                <ShieldCheck size={15} aria-hidden="true" />
                <div>
                  <strong>Fail-closed auth</strong>
                  <span>
                    With no keys configured, every route except health returns 401 by design.
                  </span>
                </div>
              </li>
              <li>
                <KeyRound size={15} aria-hidden="true" />
                <div>
                  <strong>Keys live in <code>NEXUS_API_KEYS</code></strong>
                  <span>Add or revoke operators by editing the server environment.</span>
                </div>
              </li>
            </ul>
          </div>

          <p className="auth-aside-foot">
            The key is stored in this browser only and sent as{' '}
            <code>Authorization: Bearer …</code>.
          </p>
        </aside>

        <main className="auth-main">
          <div className="auth-card">
            <header className="auth-header">
              <h2>Connect to this instance</h2>
              <p>
                Paste a key from <code>NEXUS_API_KEYS</code>. The local development default is{' '}
                <code>sk-local-dev</code>.
              </p>
            </header>

            {(error ?? authError) && (
              <div className="auth-error" role="alert">
                <AlertTriangle size={15} aria-hidden="true" />
                <span>{error ?? authError}</span>
              </div>
            )}

            {state.reason && !error && !authError && (
              <div className="auth-warning" role="status">
                <AlertTriangle size={15} aria-hidden="true" />
                <span>Your previous session ended: {state.reason}</span>
              </div>
            )}

            <form onSubmit={handleSubmit} className="auth-form">
              <div className="form-group">
                <label htmlFor="api-key">API key</label>
                <div className="password-input">
                  <input
                    id="api-key"
                    type={reveal ? 'text' : 'password'}
                    name="apiKey"
                    value={apiKey}
                    onChange={(event) => setApiKeyValue(event.target.value)}
                    placeholder="sk-…"
                    required
                    autoFocus
                    autoComplete="off"
                    spellCheck={false}
                  />
                  <button
                    type="button"
                    className="password-toggle"
                    onClick={() => setReveal((value) => !value)}
                    aria-label={reveal ? 'Hide API key' : 'Show API key'}
                  >
                    {reveal ? 'Hide' : 'Show'}
                  </button>
                </div>
              </div>

              <button type="submit" className="btn-primary btn-block" disabled={submitting}>
                {submitting ? (
                  <>
                    <Loader2 size={15} className="nx-spin" aria-hidden="true" />
                    Verifying…
                  </>
                ) : (
                  <>
                    Connect
                    <ArrowRight size={15} aria-hidden="true" />
                  </>
                )}
              </button>
            </form>

            <p className="auth-footer">
              No key yet? Start the backend with <code>NEXUS_API_KEYS</code> set — see{' '}
              <code>.env.example</code>. Registration and password recovery do not exist in an
              API-key deployment.
            </p>
          </div>
        </main>
      </div>
    </div>
  );
};

export default Login;
