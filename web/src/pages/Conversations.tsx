/**
 * Conversations Page
 * Chat interface with conversation history and project filtering
 */

import React, { useState, useEffect, useRef } from 'react';
import { useParams, useNavigate, Link } from 'react-router-dom';
import { api } from '@services/api';
import { useAuth } from '@components/enterprise/Layout';
import './Conversations.css';

// Types
interface Conversation {
  id: string;
  project_id?: string;
  title: string;
  visibility: string;
  owner_id: string;
  message_count: number;
  created_at: string;
  updated_at: string;
  last_message?: string;
}

interface Message {
  id: string;
  conversation_id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  metadata?: Record<string, any>;
  created_at: string;
}

interface Project {
  id: string;
  name: string;
}

const Conversations: React.FC = () => {
  const { organization } = useAuth();
  const { projectId } = useParams<{ projectId?: string }>();
  const navigate = useNavigate();

  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProject, setSelectedProject] = useState<string | null>(projectId || null);
  const [searchQuery, setSearchQuery] = useState('');
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [newConvTitle, setNewConvTitle] = useState('');

  useEffect(() => {
    const loadData = async () => {
      if (!organization) return;
      try {
        const [convs, projs] = await Promise.all([
          api.getConversations(selectedProject || undefined),
          api.getProjects(organization.id),
        ]);
        setConversations(convs.conversations || []);
        setProjects(projs.projects || []);
      } catch (error) {
        console.error('Failed to load conversations:', error);
      } finally {
        setLoading(false);
      }
    };

    loadData();
  }, [organization, selectedProject]);

  const filteredConversations = conversations
    .filter((c) => c.title.toLowerCase().includes(searchQuery.toLowerCase()))
    .sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime());

  const handleCreateConversation = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newConvTitle.trim()) return;

    setCreating(true);
    try {
      const conversation = await api.createConversation({
        project_id: selectedProject || undefined,
        title: newConvTitle.trim(),
      });
      setConversations((prev) => [conversation, ...prev]);
      setShowCreateModal(false);
      setNewConvTitle('');
      navigate(`/conversations/${conversation.id}`);
    } catch (error) {
      console.error('Failed to create conversation:', error);
    } finally {
      setCreating(false);
    }
  };

  const handleDeleteConversation = async (convId: string) => {
    if (!confirm('Delete this conversation? This cannot be undone.')) return;
    try {
      await api.deleteConversation(convId);
      setConversations((prev) => prev.filter((c) => c.id !== convId));
    } catch (error) {
      console.error('Failed to delete conversation:', error);
    }
  };

  const formatDate = (dateString: string) => {
    const date = new Date(dateString);
    const now = new Date();
    const diff = now.getTime() - date.getTime();
    const days = Math.floor(diff / (1000 * 60 * 60 * 24));

    if (days === 0) return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    if (days === 1) return 'Yesterday';
    if (days < 7) return date.toLocaleDateString([], { weekday: 'short' });
    return date.toLocaleDateString([], { month: 'short', day: 'numeric' });
  };

  const filteredProjects = projects.filter((p) => p.id === selectedProject || !selectedProject);

  return (
    <div className="conversations">
      <header className="conversations-header">
        <div>
          <h1>Conversations</h1>
          <p className="subtitle">Manage and continue your AI conversations</p>
        </div>
        <div className="header-actions">
          <button className="btn-primary" onClick={() => setShowCreateModal(true)}>
            + New Conversation
          </button>
        </div>
      </header>

      <div className="conversations-layout">
        {/* Sidebar */}
        <aside className="conversations-sidebar">
          <div className="sidebar-section">
            <div className="section-header">
              <h3>Projects</h3>
              <button className="btn-link" onClick={() => setShowCreateModal(true)}>
                + New
              </button>
            </div>

            <button
              className={`project-filter ${!selectedProject ? 'active' : ''}`}
              onClick={() => {
                setSelectedProject(null);
                navigate('/conversations');
              }}
            >
              <span className="filter-icon">📁</span>
              <span className="filter-label">All Conversations</span>
              <span className="filter-count">{conversations.length}</span>
            </button>

            {projects.map((project) => (
                <button
                  key={project.id}
                  className={`project-filter ${selectedProject === project.id ? 'active' : ''}`}
                  onClick={() => {
                    setSelectedProject(project.id);
                    navigate(`/conversations?project=${project.id}`);
                  }}
                >
                  <span className="filter-icon">📁</span>
                  <span className="filter-label">{project.name}</span>
                </button>
              ))}

            {projects.length === 0 && (
              <div className="empty-projects">
                <p>No projects yet</p>
                <button className="btn-link" onClick={() => setShowCreateModal(true)}>
                  Create your first project
                </button>
              </div>
            )}
          </div>

          <div className="sidebar-section">
            <div className="section-header">
              <h3>Filters</h3>
            </div>
            <div className="filter-options">
              <label className="filter-checkbox">
                <input type="checkbox" />
                <span>Only mine</span>
              </label>
              <label className="filter-checkbox">
                <input type="checkbox" />
                <span>With unread</span>
              </label>
              <label className="filter-checkbox">
                <input type="checkbox" />
                <span>Pinned</span>
              </label>
            </div>
          </div>
        </aside>

        {/* Main Content */}
        <main className="conversations-main">
          {/* Search */}
          <div className="conversations-search">
            <input
              type="search"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="search-input"
              placeholder="Search conversations..."
            />
          </div>

          {/* Conversations List */}
          <div className="conversations-content">
            {loading ? (
              <div className="loading-state">
                <div className="skeleton-conv" />
                <div className="skeleton-conv" />
                <div className="skeleton-conv" />
              </div>
            ) : filteredConversations.length === 0 ? (
              <div className="empty-conversations">
                <div className="empty-icon">💬</div>
                <h2>{searchQuery ? 'No matching conversations' : 'No conversations yet'}</h2>
                <p>{searchQuery ? 'Try adjusting your search' : 'Start a new conversation to get started'}</p>
                <button className="btn-primary" onClick={() => setShowCreateModal(true)}>
                  + New Conversation
                </button>
              </div>
            ) : (
              <ul className="conversations-list">
                {filteredConversations.map((conv) => (
                  <li key={conv.id} className="conversation-item">
                    <Link to={`/conversations/${conv.id}`} className="conversation-link">
                      <div className="conv-icon">
                        {conv.project_id && <span className="project-badge">{conv.project_id.slice(0, 4)}</span>}
                        <span className="conv-type">💬</span>
                      </div>
                      <div className="conv-content">
                        <div className="conv-header">
                          <h4>{conv.title || 'Untitled Conversation'}</h4>
                          <span className="conv-date">{formatDate(conv.updated_at)}</span>
                        </div>
                        <p className="conv-preview">{conv.last_message || 'No messages yet'}</p>
                        <div className="conv-meta">
                          <span className="message-count">{conv.message_count} messages</span>
                          {conv.project_id && (
                            <span className="project-tag">Project</span>
                          )}
                        </div>
                      </div>
                    </Link>
                    <div className="conv-actions">
                      <button className="icon-btn" title="Pin" onClick={(e) => { e.preventDefault(); e.stopPropagation(); }}>📌</button>
                      <button className="icon-btn" title="Share" onClick={(e) => { e.preventDefault(); e.stopPropagation(); }}>🔗</button>
                      <button className="icon-btn danger" title="Delete" onClick={(e) => { e.preventDefault(); e.stopPropagation(); handleDeleteConversation(conv.id); }}>🗑️</button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>

          {/* Create Conversation Modal */}
          {showCreateModal && (
            <div className="modal-overlay" onClick={() => setShowCreateModal(false)}>
              <div className="modal" onClick={(e) => e.stopPropagation()}>
                <header className="modal-header">
                  <h2>New Conversation</h2>
                  <button className="modal-close" onClick={() => setShowCreateModal(false)}>✕</button>
                </header>
                <form onSubmit={handleCreateConversation}>
                  <div className="form-group">
                    <label htmlFor="conv-title">Title</label>
                    <input
                      id="conv-title"
                      type="text"
                      value={newConvTitle}
                      onChange={(e) => setNewConvTitle(e.target.value)}
                      placeholder="What do you want to discuss?"
                      autoFocus
                      required
                    />
                  </div>
                  {organization && projects.length > 0 && (
                    <div className="form-group">
                      <label>Project (optional)</label>
                      <select
                        value={selectedProject || ''}
                        onChange={(e) => setSelectedProject(e.target.value || null)}
                      >
                        <option value="">No project</option>
                        {projects.map((p) => (
                          <option key={p.id} value={p.id}>{p.name}</option>
                        ))}
                      </select>
                    </div>
                  )}
                  <div className="modal-actions">
                    <button type="button" className="btn-secondary" onClick={() => setShowCreateModal(false)}>
                      Cancel
                    </button>
                    <button type="submit" className="btn-primary" disabled={creating}>
                      {creating ? 'Creating...' : 'Create Conversation'}
                    </button>
                  </div>
                </form>
              </div>
            </div>
          )}
        </main>
      </div>
    </div>
  );
};

export default Conversations;