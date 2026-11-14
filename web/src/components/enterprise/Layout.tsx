/**
 * Enterprise Layout Component
 * Main layout with sidebar navigation, header, and responsive design
 */

import React, { useState, useEffect, createContext, useContext, ReactNode } from 'react';
import { Outlet, NavLink, useNavigate, useLocation } from 'react-router-dom';
import { api } from '../../services/api';
import './Layout.css';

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
}

interface AuthContextType {
  user: User | null;
  organization: Organization | null;
  setAuth: (user: User | null, org?: Organization | null) => void;
  logout: () => Promise<void>;
  switchOrganization: (orgId: string) => Promise<void>;
}

const AuthContext = createContext<AuthContextType | null>(null);

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used within AuthProvider');
  return context;
};

// Auth Provider
export const AuthProvider: React.FC<{ children: ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<User | null>(null);
  const [organization, setOrganization] = useState<Organization | null>(null);
  const [loading, setLoading] = useState(true);
  const navigate = useNavigate();

  useEffect(() => {
    const initAuth = async () => {
      const storedUser = localStorage.getItem('user');
      const storedOrg = localStorage.getItem('organization');

      if (storedUser) {
        setUser(JSON.parse(storedUser));
      }
      if (storedOrg) {
        setOrganization(JSON.parse(storedOrg));
      }

      // Verify token and fetch fresh user data
      const token = localStorage.getItem('access_token');
      if (token) {
        try {
          const userData = await api.getCurrentUser();
          setUser(userData);
          localStorage.setItem('user', JSON.stringify(userData));
        } catch {
          // Token invalid, will be cleared by interceptor
        }
      }

      setLoading(false);
    };

    initAuth();
  }, []);

  const setAuth = (newUser: User | null, newOrg?: Organization | null) => {
    setUser(newUser);
    if (newUser) {
      localStorage.setItem('user', JSON.stringify(newUser));
    } else {
      localStorage.removeItem('user');
    }
    if (newOrg) {
      setOrganization(newOrg);
      localStorage.setItem('organization', JSON.stringify(newOrg));
    }
  };

  const logout = async () => {
    await api.logout();
    setUser(null);
    setOrganization(null);
    navigate('/login');
  };

  const switchOrganization = async (orgId: string) => {
    const orgs = await api.getOrganizations();
    const org = orgs.find((o: Organization) => o.id === orgId);
    if (org) {
      setOrganization(org);
      // Refresh page to update context
      window.location.reload();
    }
  };

  if (loading) {
    return (
      <div className="enterprise-layout loading">
        <div className="loading-spinner" />
      </div>
    );
  }

  return (
    <AuthContext.Provider value={{ user, organization, setAuth, logout, switchOrganization }}>
      {children}
    </AuthContext.Provider>
  );
};

// Main Layout
const Layout: React.FC = () => {
  const { user, organization, logout } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [orgMenuOpen, setOrgMenuOpen] = useState(false);
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const [organizations, setOrganizations] = useState<Organization[]>([]);

  useEffect(() => {
    const loadOrgs = async () => {
      try {
        const orgs = await api.getOrganizations();
        setOrganizations(orgs);
      } catch {
        // Ignore
      }
    };
    if (user) loadOrgs();
  }, [user]);

  const navigation = [
    { path: '/dashboard', label: 'Dashboard', icon: '🏠' },
    { path: '/projects', label: 'Projects', icon: '📁' },
    { path: '/conversations', label: 'Conversations', icon: '💬' },
    { path: '/memory', label: 'Memory', icon: '🧠' },
    { path: '/tools', label: 'Tools', icon: '🔧' },
    { path: '/settings', label: 'Settings', icon: '⚙️' },
  ];

  const adminNavigation = [
    { path: '/admin/users', label: 'Users', icon: '👥' },
    { path: '/admin/organizations', label: 'Organizations', icon: '🏢' },
    { path: '/admin/analytics', label: 'Analytics', icon: '📊' },
    { path: '/admin/audit', label: 'Audit Logs', icon: '📋' },
  ];

  const isAdmin = user?.email?.includes('admin') || false; // Simplified

  const handleSidebarToggle = () => setSidebarOpen(!sidebarOpen);

  const handleLogout = async () => {
    await logout();
  };

  return (
    <div className="enterprise-layout">
      {/* Sidebar */}
      <aside className={`sidebar ${sidebarOpen ? 'open' : ''}`}>
        <div className="sidebar-header">
          <div className="logo">
            <span className="logo-icon">◈</span>
            <span className="logo-text">Nexus</span>
          </div>
          <button className="sidebar-toggle" onClick={handleSidebarToggle} aria-label="Toggle sidebar">
            ☰
          </button>
        </div>

        <nav className="sidebar-nav">
          <ul>
            {navigation.map((item) => (
              <li key={item.path}>
                <NavLink
                  to={item.path}
                  className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}
                  onClick={() => setSidebarOpen(false)}
                >
                  <span className="nav-icon">{item.icon}</span>
                  <span className="nav-label">{item.label}</span>
                </NavLink>
              </li>
            ))}

            {isAdmin && (
              <>
                <li className="nav-divider">
                  <span>ADMIN</span>
                </li>
                {adminNavigation.map((item) => (
                  <li key={item.path}>
                    <NavLink
                      to={item.path}
                      className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}
                      onClick={() => setSidebarOpen(false)}
                    >
                      <span className="nav-icon">{item.icon}</span>
                      <span className="nav-label">{item.label}</span>
                    </NavLink>
                  </li>
                ))}
              </>
            )}
          </ul>
        </nav>

        {user && (
          <div className="sidebar-footer">
            <div className="user-info">
              <div className="user-avatar">
                {user.avatar_url ? (
                  <img src={user.avatar_url} alt={user.username} />
                ) : (
                  user.full_name?.[0] || user.username[0]?.toUpperCase()
                )}
              </div>
              <div className="user-details">
                <span className="user-name">{user.full_name || user.username}</span>
                <span className="user-email">{user.email}</span>
              </div>
            </div>
          </div>
        )}
      </aside>

      {/* Sidebar Overlay */}
      {sidebarOpen && (
        <div className="sidebar-overlay" onClick={() => setSidebarOpen(false)} />
      )}

      {/* Main Content */}
      <main className="main-content">
        {/* Top Bar */}
        <header className="top-bar">
          <button className="mobile-menu-btn" onClick={handleSidebarToggle}>
            ☰
          </button>

          <div className="top-bar-center">
            {organization && (
              <div className="org-selector" onClick={() => setOrgMenuOpen(!orgMenuOpen)}>
                <span className="org-name">{organization.name}</span>
                <span className="org-chevron">▼</span>
              </div>
            )}

            <div className="search-bar">
              <input
                type="search"
                placeholder="Search conversations, projects, memory..."
                className="search-input"
                onClick={(e) => e.stopPropagation()}
              />
              <span className="search-icon">🔍</span>
            </div>
          </div>

          <div className="top-bar-right">
            <button className="icon-btn" title="Notifications">
              🔔
              <span className="notification-badge">3</span>
            </button>

            <div className="user-menu" onClick={() => setUserMenuOpen(!userMenuOpen)}>
              <div className="user-avatar-small">
                {user?.avatar_url ? (
                  <img src={user.avatar_url} alt={user?.username} />
                ) : (
                  user?.full_name?.[0] || user?.username[0]?.toUpperCase()
                )}
              </div>
              <span className="user-name-hidden">{user?.full_name || user?.username}</span>
              <span className="chevron">▼</span>
            </div>
          </div>
        </header>

        {/* Org Menu Dropdown */}
        {orgMenuOpen && organizations.length > 0 && (
          <div className="dropdown org-dropdown" onClick={() => setOrgMenuOpen(false)}>
            <ul>
              {organizations.map((org) => (
                <li key={org.id} onClick={(e) => {
                  e.stopPropagation();
                  // Switch organization logic here
                }}>
                  <span className={`org-item ${organization?.id === org.id ? 'active' : ''}`}>
                    {org.name}
                    <span className="org-plan">{org.plan}</span>
                  </span>
                </li>
              ))}
              <li className="divider" />
              <li>
                <button className="btn-link" onClick={() => navigate('/organizations/new')}>
                  + Create Organization
                </button>
              </li>
            </ul>
          </div>
        )}

        {/* User Menu Dropdown */}
        {userMenuOpen && (
          <div className="dropdown user-dropdown" onClick={() => setUserMenuOpen(false)}>
            <ul>
              <li>
                <NavLink to="/profile" onClick={() => setUserMenuOpen(false)}>
                  👤 Profile
                </NavLink>
              </li>
              <li>
                <NavLink to="/settings" onClick={() => setUserMenuOpen(false)}>
                  ⚙️ Settings
                </NavLink>
              </li>
              <li className="divider" />
              <li>
                <button onClick={handleLogout} className="btn-link danger">
                  🚪 Logout
                </button>
              </li>
            </ul>
          </div>
        )}

        {/* Page Content */}
        <div className="page-content">
          <Outlet />
        </div>
      </main>
    </div>
  );
};

export default Layout;