/**
 * MFA Verification Page
 * Two-factor authentication verification
 */

import React, { useState, useEffect } from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import { api } from '@services/api';
import './Auth.css';

const MFAVerify: React.FC = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const from = (location.state as any)?.from?.pathname || '/';

  const [code, setCode] = useState('');
  const [method, setMethod] = useState<'totp' | 'backup'>('totp');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [userId, setUserId] = useState<string | null>(null);

  useEffect(() => {
    // Get userId from session storage or location state
    const storedUserId = sessionStorage.getItem('mfa_user_id');
    if (storedUserId) {
      setUserId(storedUserId);
    } else {
      // Redirect to login if no user ID
      navigate('/login');
    }
  }, [navigate]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!code.trim() || code.length !== 6) {
      setError('Please enter a valid 6-digit code');
      return;
    }

    if (!userId) {
      setError('Session expired. Please sign in again.');
      return;
    }

    setError('');
    setLoading(true);

    try {
      const result = await api.verifyMfa(userId, code, method);
      if (result.access_token) {
        sessionStorage.removeItem('mfa_user_id');
        navigate(from, { replace: true });
      } else {
        setError('Verification failed');
      }
    } catch (err: any) {
      setError(err.response?.data?.error || 'Invalid code. Please try again.');
    } finally {
      setLoading(false);
    }
  };

  const handleSwitchMethod = () => {
    setMethod((prev) => (prev === 'totp' ? 'backup' : 'totp'));
    setCode('');
    setError('');
  };

  const handleCodeChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const value = e.target.value.replace(/\D/g, '').slice(0, 6);
    setCode(value);
    if (value.length === 6) {
      handleSubmit(new Event('submit') as any);
    }
  };

  return (
    <div className="auth-page">
      <div className="auth-container">
        <div className="auth-brand">
          <div className="brand-logo">
            <span className="logo-icon">◈</span>
            <span className="logo-text">Nexus</span>
          </div>
          <p className="brand-tagline">Two-Factor Authentication</p>
        </div>

        <div className="auth-card mfa-card">
          <header className="auth-header">
            <div className="mfa-icon">🔐</div>
            <h1>Two-Factor Authentication</h1>
            <p>Enter the 6-digit code from your authenticator app</p>
          </header>

          {error && <div className="auth-error">{error}</div>}

          <form onSubmit={handleSubmit}>
            <div className="mfa-method-tabs">
              <button
                type="button"
                className={`mfa-tab ${method === 'totp' ? 'active' : ''}`}
                onClick={() => setMethod('totp')}
              >
                📱 Authenticator App
              </button>
              <button
                type="button"
                className={`mfa-tab ${method === 'backup' ? 'active' : ''}`}
                onClick={() => setMethod('backup')}
              >
                🔑 Backup Code
              </button>
            </div>

            <div className="form-group">
              <label htmlFor="mfa-code">6-Digit Code</label>
              <input
                id="mfa-code"
                type="text"
                name="code"
                value={code}
                onChange={handleCodeChange}
                placeholder={method === 'totp' ? '123456' : 'ABC12345'}
                maxLength={6}
                autoComplete="one-time-code"
                inputMode="numeric"
                autoFocus
                required
              />
              <span className="form-hint">
                {method === 'totp'
                  ? 'Enter the code from your authenticator app (Google Authenticator, Authy, etc.)'
                  : 'Enter one of your backup codes'}
              </span>
            </div>

            {method === 'backup' && (
              <p className="backup-hint">
                Don't have backup codes? <a href="/settings/security">Generate them in Settings</a>
              </p>
            )}

            <button type="submit" className="btn-primary btn-block" disabled={loading}>
              {loading ? 'Verifying...' : 'Verify & Sign In'}
            </button>

            <div className="mfa-switch">
              <span>Having trouble?</span>
              <button type="button" className="link-btn" onClick={handleSwitchMethod}>
                {method === 'totp' ? 'Use backup code instead' : 'Use authenticator app instead'}
              </button>
            </div>
          </form>

          <div className="auth-divider">
            <span>Not you?</span>
          </div>

          <button className="btn-secondary btn-block" onClick={() => navigate('/login')}>
            Sign in as different user
          </button>
        </div>
      </div>
    </div>
  );
};

export default MFAVerify;