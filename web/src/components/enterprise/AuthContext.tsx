/**
 * Auth context.
 *
 * Split out of Layout.tsx so the chrome (sidebar/topbar) is not the thing that
 * owns identity. `Layout.tsx` re-exports these for backwards compatibility, so
 * every existing `import { useAuth } from '@components/enterprise/Layout'`
 * keeps working.
 *
 * Identity model
 * --------------
 * There is no user directory in this deployment: the API key *is* the
 * identity. On boot we:
 *   1. read any cached identity from localStorage (guarded — malformed JSON
 *      used to throw inside the effect and leave the app on a spinner forever),
 *   2. probe the backend with the configured key,
 *   3. publish a local-mode user + the tenant-backed workspace,
 *   4. surface a connection error instead of failing silently.
 *
 * The previous version parsed both localStorage blobs unguarded and never
 * updated context after login, so a fresh sign-in left `organization` null and
 * every page that guarded on it sat on a skeleton indefinitely.
 */

import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import { useNavigate } from 'react-router-dom';
import { api, ApiError, clearApiKey, setApiKey } from '../../services/api';

export interface User {
  id: string;
  email: string;
  username: string;
  full_name?: string;
  avatar_url?: string;
  is_active: boolean;
  is_verified: boolean;
  mfa_enabled: boolean;
  created_at: string;
  is_admin?: boolean;
}

export interface Organization {
  id: string;
  name: string;
  slug: string;
  plan: string;
}

interface AuthContextType {
  user: User | null;
  organization: Organization | null;
  /** True until the first identity resolution completes. */
  initializing: boolean;
  /** Human-readable reason the backend could not be reached / key rejected. */
  error: string | null;
  setAuth: (user: User | null, org?: Organization | null) => void;
  logout: () => Promise<void>;
  switchOrganization: (orgId: string) => Promise<void>;
  /** Save a new API key and re-resolve identity. */
  connect: (apiKey: string) => Promise<void>;
  /** Retry identity resolution with the current key. */
  refresh: () => Promise<void>;
}

const AuthContext = createContext<AuthContextType | null>(null);

export const useAuth = (): AuthContextType => {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used within AuthProvider');
  return context;
};

const USER_KEY = 'user';
const ORG_KEY = 'organization';

function readJson<T>(key: string): T | null {
  try {
    const raw = localStorage.getItem(key);
    if (!raw) return null;
    return JSON.parse(raw) as T;
  } catch {
    // A corrupt cache must never take the app down; drop it and continue.
    try {
      localStorage.removeItem(key);
    } catch {
      /* storage unavailable */
    }
    return null;
  }
}

function writeJson(key: string, value: unknown): void {
  try {
    if (value === null || value === undefined) localStorage.removeItem(key);
    else localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* storage unavailable */
  }
}

export const AuthProvider: React.FC<{ children: ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<User | null>(null);
  const [organization, setOrganization] = useState<Organization | null>(null);
  const [initializing, setInitializing] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const navigate = useNavigate();

  const applyIdentity = useCallback(async () => {
    const nextUser = await api.getCurrentUser();
    const organizations = await api.getOrganizations();
    const nextOrg = organizations[0] ?? null;

    setUser(nextUser);
    setOrganization(nextOrg);
    writeJson(USER_KEY, nextUser);
    writeJson(ORG_KEY, nextOrg);
    setError(null);
  }, []);

  useEffect(() => {
    let cancelled = false;

    const bootstrap = async () => {
      // Optimistic paint from cache, then verify against the backend.
      const cachedUser = readJson<User>(USER_KEY);
      const cachedOrg = readJson<Organization>(ORG_KEY);
      if (cachedUser) setUser(cachedUser);
      if (cachedOrg) setOrganization(cachedOrg);

      try {
        await applyIdentity();
      } catch (err) {
        if (cancelled) return;
        const message =
          err instanceof ApiError
            ? err.detail
            : err instanceof Error
              ? err.message
              : 'Unable to reach the NEXUS backend.';
        setError(message);
        // Keep a cached identity only if it is still usable; otherwise the
        // route guard will send the operator to /login.
        if (!cachedUser) setUser(null);
      } finally {
        if (!cancelled) setInitializing(false);
      }
    };

    void bootstrap();
    return () => {
      cancelled = true;
    };
  }, [applyIdentity]);

  const setAuth = useCallback((newUser: User | null, newOrg?: Organization | null) => {
    setUser(newUser);
    writeJson(USER_KEY, newUser);

    if (newOrg !== undefined) {
      setOrganization(newOrg);
      writeJson(ORG_KEY, newOrg);
    }
  }, []);

  const logout = useCallback(async () => {
    await api.logout();
    clearApiKey();
    setUser(null);
    setOrganization(null);
    writeJson(USER_KEY, null);
    writeJson(ORG_KEY, null);
    navigate('/login');
  }, [navigate]);

  const switchOrganization = useCallback(async (orgId: string) => {
    const organizations = await api.getOrganizations();
    const next = organizations.find((org) => org.id === orgId) ?? null;
    setOrganization(next);
    writeJson(ORG_KEY, next);
  }, []);

  const connect = useCallback(
    async (apiKey: string) => {
      setApiKey(apiKey);
      setInitializing(true);
      try {
        await applyIdentity();
        navigate('/');
      } finally {
        setInitializing(false);
      }
    },
    [applyIdentity, navigate]
  );

  const refresh = useCallback(async () => {
    setInitializing(true);
    try {
      await applyIdentity();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to reach the NEXUS backend.');
    } finally {
      setInitializing(false);
    }
  }, [applyIdentity]);

  const value = useMemo(
    () => ({
      user,
      organization,
      initializing,
      error,
      setAuth,
      logout,
      switchOrganization,
      connect,
      refresh,
    }),
    [user, organization, initializing, error, setAuth, logout, switchOrganization, connect, refresh]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
};
