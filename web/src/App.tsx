/**
 * Workplace OS router.
 *
 * Fixes over the previous version:
 *   - `Layout` (sidebar + top bar) is actually mounted as a layout route, so
 *     every page has shared chrome and a content gutter.
 *   - `ProtectedRoute` is real: it waits for identity resolution, redirects
 *     unauthenticated visitors with a return path, and honours `adminOnly`
 *     (it used to render children unconditionally, leaving `/admin` open).
 *   - An error boundary wraps the routed tree, so one bad render no longer
 *     blanks the app.
 *   - Routes that JSX already linked to but the router did not define
 *     (`/dashboard`, `/conversations/:id`, `/projects/:id`, `/conversations/new`,
 *     `/projects/new`) now resolve instead of being swallowed by the catch-all.
 */

import React, { Suspense, lazy } from 'react';
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { AuthProvider, useAuth } from './components/enterprise/Layout';
import Layout from './components/enterprise/Layout';
import { ErrorBoundary } from './components/ui';

const WorkspaceDashboard = lazy(() => import('./pages/WorkspaceDashboard'));
const Projects = lazy(() => import('./pages/Projects'));
const Conversations = lazy(() => import('./pages/Conversations'));
const Memory = lazy(() => import('./pages/Memory'));
const Tools = lazy(() => import('./pages/Tools'));
const Admin = lazy(() => import('./pages/Admin'));
const Settings = lazy(() => import('./pages/Settings'));
const Login = lazy(() => import('./pages/Login'));

/** Suspense fallback sized for the content column, not the whole viewport. */
const RouteFallback: React.FC = () => (
  <div className="nx-state" role="status" aria-live="polite">
    <div className="nx-skeleton-rows">
      <div className="nx-skeleton nx-skeleton-row" style={{ height: 56 }} />
      <div className="nx-skeleton nx-skeleton-row" />
      <div className="nx-skeleton nx-skeleton-row" />
    </div>
    <span className="nx-state-caption">Loading…</span>
  </div>
);

interface ProtectedRouteProps {
  children: React.ReactNode;
  adminOnly?: boolean;
}

const ProtectedRoute: React.FC<ProtectedRouteProps> = ({ children, adminOnly = false }) => {
  const { user, initializing, error } = useAuth();
  const location = useLocation();

  if (initializing) {
    return (
      <div className="nx-app-boot" role="status" aria-live="polite">
        <div className="nx-boot-spinner" aria-hidden="true" />
        <p>Connecting to NEXUS…</p>
      </div>
    );
  }

  if (!user) {
    return (
      <Navigate
        to="/login"
        replace
        state={{ from: `${location.pathname}${location.search}`, reason: error }}
      />
    );
  }

  if (adminOnly && user.is_admin !== true) {
    return <Navigate to="/" replace />;
  }

  return <>{children}</>;
};

/** `/login` should bounce straight through when a session is already live. */
const PublicOnly: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { user, initializing } = useAuth();
  if (initializing) return <RouteFallback />;
  if (user) return <Navigate to="/" replace />;
  return <>{children}</>;
};

export const App: React.FC = () => (
  <BrowserRouter>
    <AuthProvider>
      <ErrorBoundary label="Nexus">
        <Suspense fallback={<RouteFallback />}>
          <Routes>
            <Route
              path="/login"
              element={
                <PublicOnly>
                  <Login />
                </PublicOnly>
              }
            />
            {/* The old JWT-era screens are consolidated into /login. */}
            <Route path="/register" element={<Navigate to="/login" replace />} />
            <Route path="/mfa/verify" element={<Navigate to="/login" replace />} />

            <Route
              path="/"
              element={
                <ProtectedRoute>
                  <WorkspaceDashboard />
                </ProtectedRoute>
              }
            />
            <Route
              path="/chat"
              element={
                <ProtectedRoute>
                  <WorkspaceDashboard />
                </ProtectedRoute>
              }
            />
            <Route
              path="/chat/:sessionId"
              element={
                <ProtectedRoute>
                  <WorkspaceDashboard />
                </ProtectedRoute>
              }
            />

            <Route
              element={
                <ProtectedRoute>
                  <Layout />
                </ProtectedRoute>
              }
            >
              <Route path="dashboard" element={<Navigate to="/" replace />} />
              <Route path="projects" element={<Projects />} />
              <Route path="projects/new" element={<Projects />} />
              <Route path="projects/:projectId" element={<Conversations />} />
              <Route path="conversations" element={<Conversations />} />
              <Route path="conversations/new" element={<Conversations />} />
              <Route path="conversations/:conversationId" element={<Conversations />} />
              <Route path="memory" element={<Memory />} />
              <Route path="tools" element={<Tools />} />
              <Route path="settings" element={<Settings />} />
              <Route
                path="admin"
                element={
                  <ProtectedRoute adminOnly>
                    <Admin />
                  </ProtectedRoute>
                }
              />
            </Route>

            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Suspense>
      </ErrorBoundary>
    </AuthProvider>
  </BrowserRouter>
);

export default App;
