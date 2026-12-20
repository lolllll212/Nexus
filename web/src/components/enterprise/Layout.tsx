/**
 * Enterprise shell: sidebar + top bar + content outlet.
 *
 * `Layout` was defined but never mounted, so every route rendered its own
 * header with no gutter and the app had no navigation at all. It is now the
 * layout route for every authenticated page (see App.tsx).
 *
 * Auth lives in `AuthContext.tsx` and is re-exported here so existing imports
 * of `useAuth` from this module keep working.
 */

import React, { useEffect, useRef, useState } from 'react';
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import {
  Bell,
  Brain,
  ChevronDown,
  FolderKanban,
  LayoutDashboard,
  LogOut,
  Menu,
  MessageSquare,
  Search,
  Settings as SettingsIcon,
  Shield,
  Sparkles,
  Wrench,
  X,
} from 'lucide-react';
import { api } from '../../services/api';
import { useAuth, type Organization } from './AuthContext';
import './Layout.css';

export { AuthProvider, useAuth } from './AuthContext';
export type { Organization, User } from './AuthContext';

interface NavItem {
  path: string;
  label: string;
  icon: React.ComponentType<{ size?: number | string; className?: string }>;
}

const PRIMARY_NAV: NavItem[] = [
  { path: '/', label: 'Dashboard', icon: LayoutDashboard },
  { path: '/projects', label: 'Projects', icon: FolderKanban },
  { path: '/conversations', label: 'Conversations', icon: MessageSquare },
  { path: '/memory', label: 'Memory', icon: Brain },
  { path: '/tools', label: 'Tools', icon: Wrench },
  { path: '/settings', label: 'Settings', icon: SettingsIcon },
];

const ADMIN_NAV: NavItem[] = [{ path: '/admin', label: 'Administration', icon: Shield }];

function initials(name?: string | null): string {
  if (!name) return 'NX';
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? '')
    .join('');
}

const Layout: React.FC = () => {
  const { user, organization, error, logout, switchOrganization } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();

  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [orgMenuOpen, setOrgMenuOpen] = useState(false);
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const [organizations, setOrganizations] = useState<Organization[]>([]);
  const [search, setSearch] = useState('');

  const orgMenuRef = useRef<HTMLDivElement | null>(null);
  const userMenuRef = useRef<HTMLDivElement | null>(null);

  const isAdmin = user?.is_admin === true;
  const displayName = user?.full_name || user?.username || 'Operator';

  // Close the drawer when the route changes.
  useEffect(() => {
    setSidebarOpen(false);
    setOrgMenuOpen(false);
    setUserMenuOpen(false);
  }, [location.pathname]);

  useEffect(() => {
    const loadOrganizations = async () => {
      if (!user) return;
      try {
        setOrganizations(await api.getOrganizations());
      } catch {
        // The workspace list is decorative when the backend has one tenant.
        setOrganizations([]);
      }
    };
    void loadOrganizations();
  }, [user]);

  // Click-outside + Escape for both dropdowns.
  useEffect(() => {
    if (!orgMenuOpen && !userMenuOpen) return;

    const onPointerDown = (event: MouseEvent) => {
      const target = event.target as Node;
      if (orgMenuRef.current && !orgMenuRef.current.contains(target)) setOrgMenuOpen(false);
      if (userMenuRef.current && !userMenuRef.current.contains(target)) setUserMenuOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setOrgMenuOpen(false);
        setUserMenuOpen(false);
      }
    };

    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [orgMenuOpen, userMenuOpen]);

  const handleSearchSubmit = (event: React.FormEvent) => {
    event.preventDefault();
    const query = search.trim();
    navigate(query ? `/conversations?q=${encodeURIComponent(query)}` : '/conversations');
  };

  const handleSwitchOrganization = async (orgId: string) => {
    setOrgMenuOpen(false);
    if (orgId === organization?.id) return;
    try {
      await switchOrganization(orgId);
    } catch {
      // Switching is a no-op in a single-tenant deployment.
    }
  };

  const renderNavItem = (item: NavItem) => {
    const Icon = item.icon;
    const isRoot = item.path === '/';
    return (
      <li key={item.path}>
        <NavLink
          to={item.path}
          end={isRoot}
          className={({ isActive }) => `nav-link${isActive ? ' active' : ''}`}
        >
          <Icon size={17} className="nav-icon" aria-hidden="true" />
          <span className="nav-label">{item.label}</span>
        </NavLink>
      </li>
    );
  };

  return (
    <div className="enterprise-layout">
      <a className="skip-link" href="#page-content">
        Skip to content
      </a>

      <aside id="sidebar" className={`sidebar${sidebarOpen ? ' open' : ''}`}>
        <div className="sidebar-header">
          <NavLink to="/" className="logo" aria-label="Nexus home">
            <span className="logo-icon" aria-hidden="true">
              ◈
            </span>
            <span className="logo-text">Nexus</span>
          </NavLink>
          <button
            type="button"
            className="sidebar-toggle"
            onClick={() => setSidebarOpen((open) => !open)}
            aria-label={sidebarOpen ? 'Close navigation' : 'Open navigation'}
            aria-expanded={sidebarOpen}
            aria-controls="sidebar"
          >
            {sidebarOpen ? <X size={18} /> : <Menu size={18} />}
          </button>
        </div>

        <nav className="sidebar-nav" aria-label="Primary">
          <ul>{PRIMARY_NAV.map(renderNavItem)}</ul>

          {isAdmin && (
            <ul className="nav-group">
              <li className="nav-divider">
                <span>Admin</span>
              </li>
              {ADMIN_NAV.map(renderNavItem)}
            </ul>
          )}
        </nav>

        <div className="sidebar-footer">
          <a className="sidebar-chat-link" href="/chat.html">
            <Sparkles size={16} aria-hidden="true" />
            <span>Open chat workspace</span>
          </a>

          {user && (
            <div className="user-info">
              <div className="user-avatar" aria-hidden="true">
                {user.avatar_url ? (
                  <img src={user.avatar_url} alt="" />
                ) : (
                  initials(user.full_name || user.username)
                )}
              </div>
              <div className="user-details">
                <span className="user-name">{displayName}</span>
                <span className="user-email">{user.email}</span>
              </div>
            </div>
          )}
        </div>
      </aside>

      {sidebarOpen && (
        <button
          type="button"
          className="sidebar-overlay"
          aria-label="Close navigation"
          onClick={() => setSidebarOpen(false)}
        />
      )}

      <main className="main-content">
        <header className="top-bar">
          <button
            type="button"
            className="mobile-menu-btn"
            onClick={() => setSidebarOpen(true)}
            aria-label="Open navigation"
          >
            <Menu size={20} />
          </button>

          <div className="top-bar-center">
            {organization && (
              <div className="org-selector" ref={orgMenuRef}>
                <button
                  type="button"
                  className="org-selector-button"
                  onClick={() => setOrgMenuOpen((open) => !open)}
                  aria-haspopup="menu"
                  aria-expanded={orgMenuOpen}
                >
                  <span className="org-name">{organization.name}</span>
                  <ChevronDown size={14} aria-hidden="true" />
                </button>

                {orgMenuOpen && (
                  <div className="dropdown org-dropdown" role="menu">
                    <ul>
                      {organizations.map((org) => (
                        <li key={org.id}>
                          <button
                            type="button"
                            role="menuitem"
                            className={`org-item${organization.id === org.id ? ' active' : ''}`}
                            onClick={() => handleSwitchOrganization(org.id)}
                          >
                            <span>{org.name}</span>
                            <span className="org-plan">{org.plan}</span>
                          </button>
                        </li>
                      ))}
                      <li className="divider" role="separator" />
                      <li>
                        <span className="org-hint">
                          Workspace is derived from the API key (
                          <code>NEXUS_API_KEYS</code>).
                        </span>
                      </li>
                    </ul>
                  </div>
                )}
              </div>
            )}

            <form className="search-bar" role="search" onSubmit={handleSearchSubmit}>
              <Search size={15} className="search-icon" aria-hidden="true" />
              <input
                type="search"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Search conversations"
                className="search-input"
                aria-label="Search conversations"
              />
            </form>
          </div>

          <div className="top-bar-right">
            <span
              className={`connection-pill${error ? ' offline' : ''}`}
              title={error ?? 'Backend reachable'}
            >
              <span className="connection-dot" aria-hidden="true" />
              {error ? 'Offline' : 'Connected'}
            </span>

            <div className="user-menu" ref={userMenuRef}>
              <button
                type="button"
                className="user-menu-button"
                onClick={() => setUserMenuOpen((open) => !open)}
                aria-haspopup="menu"
                aria-expanded={userMenuOpen}
              >
                <span className="user-avatar-small" aria-hidden="true">
                  {user?.avatar_url ? (
                    <img src={user.avatar_url} alt="" />
                  ) : (
                    initials(user?.full_name || user?.username)
                  )}
                </span>
                <span className="user-name-hidden">{displayName}</span>
                <ChevronDown size={14} aria-hidden="true" />
              </button>

              {userMenuOpen && (
                <div className="dropdown user-dropdown" role="menu">
                  <ul>
                    <li className="dropdown-header">
                      <strong>{displayName}</strong>
                      <span>{user?.email}</span>
                    </li>
                    <li>
                      <NavLink to="/settings" role="menuitem">
                        <SettingsIcon size={15} aria-hidden="true" /> Settings
                      </NavLink>
                    </li>
                    <li>
                      <a href="/chat.html" role="menuitem">
                        <MessageSquare size={15} aria-hidden="true" /> Chat workspace
                      </a>
                    </li>
                    <li className="divider" role="separator" />
                    <li>
                      <button type="button" role="menuitem" onClick={() => void logout()} className="danger">
                        <LogOut size={15} aria-hidden="true" /> Sign out
                      </button>
                    </li>
                  </ul>
                </div>
              )}
            </div>
          </div>
        </header>

        <div id="page-content" className="page-content">
          <Outlet />
        </div>
      </main>
    </div>
  );
};

export default Layout;
