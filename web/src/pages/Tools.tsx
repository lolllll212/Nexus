/**
 * Tools Page
 * Browse, install, and manage tools and skills
 */

import React, { useEffect, useState } from 'react';
import { api } from '@services/api';
import { useAuth } from '@components/enterprise/Layout';
import './Tools.css';

// Types
interface Tool {
  id: string;
  name: string;
  description: string;
  category: string;
  tags: string[];
  version: string;
  author: string;
  downloads: number;
  rating: number;
  installed: boolean;
  approved: boolean;
  requires_approval: boolean;
  icon?: string;
}

interface Skill {
  id: string;
  name: string;
  description: string;
  version: string;
  author: string;
  tools: string[];
  installed: boolean;
  rating: number;
}

interface Category {
  id: string;
  name: string;
  icon: string;
  tool_count: number;
}

const Tools: React.FC = () => {
  const { organization } = useAuth();
  const [tools, setTools] = useState<Tool[]>([]);
  const [skills, setSkills] = useState<Skill[]>([]);
  const [categories, setCategories] = useState<Category[]>([]);
  const [activeTab, setActiveTab] = useState<'tools' | 'skills' | 'marketplace'>('tools');
  const [selectedCategory, setSelectedCategory] = useState<string | null>(null);
  const [searchQuery, setSearchQuery] = useState('');
  const [loading, setLoading] = useState(true);
  const [installing, setInstalling] = useState<string | null>(null);

  useEffect(() => {
    const loadData = async () => {
      try {
        const [toolsData] = await Promise.all([
          api.getTools(),
        ]);
        setTools(toolsData.tools || []);
        // Mock skills for now
        setSkills([
          {
            id: 'skill_1',
            name: 'Code Review Assistant',
            description: 'Automated code review with best practices',
            version: '1.2.0',
            author: 'Nexus Team',
            tools: ['code_diagnostics', 'git_diff', 'file_outline'],
            installed: true,
            rating: 4.8,
          },
          {
            id: 'skill_2',
            name: 'Project Analyzer',
            description: 'Deep project analysis and insights',
            version: '2.0.1',
            author: 'Community',
            tools: ['project_scan', 'find_files', 'code_search_semantic'],
            installed: false,
            rating: 4.5,
          },
          {
            id: 'skill_3',
            name: 'Security Auditor',
            description: 'Vulnerability scanning and compliance',
            version: '1.0.0',
            author: 'Security Team',
            tools: ['secret_scan', 'dependency_audit', 'grep'],
            installed: false,
            rating: 4.9,
          },
        ]);
      } catch (error) {
        console.error('Failed to load tools:', error);
      } finally {
        setLoading(false);
      }
    };

    loadData();
  }, []);

  const handleInstall = async (toolId: string) => {
    setInstalling(toolId);
    try {
      await api.executeTool(toolId, { action: 'install' });
      setTools((prev) => prev.map((t) => (t.id === toolId ? { ...t, installed: true } : t)));
    } catch (error) {
      console.error('Failed to install tool:', error);
      alert('Failed to install tool');
    } finally {
      setInstalling(null);
    }
  };

  const handleUninstall = async (toolId: string) => {
    if (!confirm('Are you sure you want to uninstall this tool?')) return;
    try {
      // Would call uninstall API
      setTools((prev) => prev.map((t) => (t.id === toolId ? { ...t, installed: false } : t)));
    } catch (error) {
      console.error('Failed to uninstall tool:', error);
    }
  };

  const filteredTools = tools
    .filter((tool) => {
      if (selectedCategory && tool.category !== selectedCategory) return false;
      if (searchQuery && !tool.name.toLowerCase().includes(searchQuery.toLowerCase()) &&
          !tool.description.toLowerCase().includes(searchQuery.toLowerCase())) {
        return false;
      }
      return true;
    })
    .sort((a, b) => {
      // Installed first, then by rating
      if (a.installed !== b.installed) return a.installed ? -1 : 1;
      return b.rating - a.rating;
    });

  const allCategories = Array.from(new Set(tools.map((t) => t.category)));

  return (
    <div className="tools">
      <header className="tools-header">
        <div>
          <h1>Tools & Skills</h1>
          <p className="subtitle">Discover, install, and manage capabilities for your workspace</p>
        </div>
        <div className="header-actions">
          <span className="tool-count">{tools.length} tools available</span>
        </div>
      </header>

      <div className="tools-layout">
        {/* Sidebar */}
        <aside className="tools-sidebar">
          <div className="sidebar-section">
            <h3>Categories</h3>
            <button
              className={`category-btn ${!selectedCategory ? 'active' : ''}`}
              onClick={() => setSelectedCategory(null)}
            >
              All Tools
              <span className="category-count">{tools.length}</span>
            </button>
            {allCategories.map((cat) => (
              <button
                key={cat}
                className={`category-btn ${selectedCategory === cat ? 'active' : ''}`}
                onClick={() => setSelectedCategory(cat)}
              >
                {cat}
                <span className="category-count">
                  {tools.filter((t) => t.category === cat).length}
                </span>
              </button>
            ))}
          </div>

          <div className="sidebar-section">
            <h3>Quick Filters</h3>
            <label className="filter-checkbox">
              <input type="checkbox" />
              <span>Installed only</span>
            </label>
            <label className="filter-checkbox">
              <input type="checkbox" />
              <span>Requires approval</span>
            </label>
            <label className="filter-checkbox">
              <input type="checkbox" />
              <span>Verified publishers</span>
            </label>
          </div>
        </aside>

        {/* Main Content */}
        <main className="tools-main">
          {/* Tabs */}
          <div className="tools-tabs">
            <button className={`tab ${activeTab === 'tools' ? 'active' : ''}`} onClick={() => setActiveTab('tools')}>
              🔧 Tools
            </button>
            <button className={`tab ${activeTab === 'skills' ? 'active' : ''}`} onClick={() => setActiveTab('skills')}>
              🧩 Skills
            </button>
            <button className={`tab ${activeTab === 'marketplace' ? 'active' : ''}`} onClick={() => setActiveTab('marketplace')}>
              🏪 Marketplace
            </button>
          </div>

          {/* Search */}
          <div className="tools-search">
            <input
              type="search"
              placeholder="Search tools..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="tools-search-input"
            />
          </div>

          {/* Content */}
          <div className="tools-content">
            {activeTab === 'tools' && (
              <ToolsGrid tools={filteredTools} installing={installing} onInstall={handleInstall} onUninstall={handleUninstall} />
            )}

            {activeTab === 'skills' && (
              <SkillsGrid skills={skills} />
            )}

            {activeTab === 'marketplace' && (
              <MarketplaceView />
            )}
          </div>
        </main>
      </div>
    </div>
  );
};

// Tools Grid Component
const ToolsGrid: React.FC<{
  tools: Tool[];
  installing: string | null;
  onInstall: (id: string) => void;
  onUninstall: (id: string) => void;
}> = ({ tools, installing, onInstall, onUninstall }) => {
  if (tools.length === 0) {
    return (
      <div className="empty-tools">
        <div className="empty-icon">🔧</div>
        <h2>No tools found</h2>
        <p>Try adjusting your filters or search query</p>
      </div>
    );
  }

  return (
    <div className="tools-grid">
      {tools.map((tool) => (
        <article key={tool.id} className={`tool-card ${tool.installed ? 'installed' : ''}`}>
          <div className="tool-header">
            <div className="tool-icon">{tool.icon || '🔧'}</div>
            <div className="tool-info">
              <h3>{tool.name}</h3>
              <div className="tool-meta">
                <span className="tool-category">{tool.category}</span>
                <span className="tool-version">v{tool.version}</span>
              </div>
            </div>
            <div className="tool-badges">
              {tool.installed && <span className="badge installed">Installed</span>}
              {tool.approved && <span className="badge approved">Verified</span>}
              {tool.requires_approval && <span className="badge approval">Needs Approval</span>}
            </div>
          </div>

          <p className="tool-description">{tool.description}</p>

          <div className="tool-tags">
            {tool.tags.slice(0, 4).map((tag) => (
              <span key={tag} className="tag">{tag}</span>
            ))}
          </div>

          <div className="tool-footer">
            <div className="tool-stats">
              <span className="stat">⭐ {tool.rating}</span>
              <span className="stat">📥 {tool.downloads.toLocaleString()}</span>
            </div>
            <div className="tool-actions">
              {tool.installed ? (
                <button className="btn-secondary" onClick={() => onUninstall(tool.id)}>Uninstall</button>
              ) : (
                <button
                  className="btn-primary"
                  onClick={() => onInstall(tool.id)}
                  disabled={installing === tool.id}
                >
                  {installing === tool.id ? 'Installing...' : 'Install'}
                </button>
              )}
            </div>
          </div>
        </article>
      ))}
    </div>
  );
};

// Skills Grid Component
const SkillsGrid: React.FC<{ skills: Skill[] }> = ({ skills }) => {
  return (
    <div className="skills-grid">
      {skills.map((skill) => (
        <article key={skill.id} className={`skill-card ${skill.installed ? 'installed' : ''}`}>
          <div className="skill-header">
            <div className="skill-icon">🧩</div>
            <div className="skill-info">
              <h3>{skill.name}</h3>
              <div className="skill-meta">
                <span className="skill-version">v{skill.version}</span>
                <span className="skill-author">by {skill.author}</span>
              </div>
            </div>
            {skill.installed && <span className="badge installed">Installed</span>}
          </div>

          <p className="skill-description">{skill.description}</p>

          <div className="skill-tools">
            <span className="tools-label">Includes:</span>
            {skill.tools.map((tool) => (
              <span key={tool} className="included-tool">{tool}</span>
            ))}
          </div>

          <div className="skill-footer">
            <div className="skill-rating">⭐ {skill.rating}</div>
            <button className={skill.installed ? 'btn-secondary' : 'btn-primary'}>
              {skill.installed ? 'Manage' : 'Install Skill'}
            </button>
          </div>
        </article>
      ))}
    </div>
  );
};

// Marketplace View
const MarketplaceView: React.FC = () => {
  return (
    <div className="marketplace">
      <div className="marketplace-header">
        <h2>Tool & Skill Marketplace</h2>
        <p>Discover community-contributed tools and skills</p>
      </div>

      <div className="marketplace-categories">
        <div className="marketplace-category">
          <div className="category-icon">🔍</div>
          <h3>Discovery</h3>
          <p>Search, analyze, and explore</p>
        </div>
        <div className="marketplace-category">
          <div className="category-icon">💻</div>
          <h3>Development</h3>
          <p>Code, build, and deploy</p>
        </div>
        <div className="marketplace-category">
          <div className="category-icon">🔒</div>
          <h3>Security</h3>
          <p>Scan, audit, and protect</p>
        </div>
        <div className="marketplace-category">
          <div className="category-icon">📊</div>
          <h3>Analytics</h3>
          <p>Insights and reporting</p>
        </div>
        <div className="marketplace-category">
          <div className="category-icon">☁️</div>
          <h3>Cloud & DevOps</h3>
          <p>Infrastructure and deployment</p>
        </div>
        <div className="marketplace-category">
          <div className="category-icon">🤖</div>
          <h3>AI & ML</h3>
          <p>Models, prompts, and agents</p>
        </div>
      </div>

      <div className="marketplace-cta">
        <h3>Want to publish your own tool?</h3>
        <p>Join our contributor program and share your capabilities with the community</p>
        <button className="btn-primary">Become a Publisher</button>
      </div>
    </div>
  );
};

export default Tools;