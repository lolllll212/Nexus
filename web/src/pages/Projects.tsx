/**
 * Projects Page
 * Project management with CRUD, members, and settings
 */

import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '@services/api';
import { useAuth } from '@components/enterprise/Layout';
import './Projects.css';

// Types
interface Project {
  id: string;
  name: string;
  description?: string;
  visibility: string;
  owner_id: string;
  created_at: string;
  updated_at: string;
  conversation_count: number;
  member_count: number;
}

interface Organization {
  id: string;
  name: string;
  slug: string;
}

const Projects: React.FC = () => {
  const { organization } = useAuth();
  const navigate = useNavigate();
  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [newProjectName, setNewProjectName] = useState('');
  const [newProjectDescription, setNewProjectDescription] = useState('');

  useEffect(() => {
    const loadProjects = async () => {
      if (!organization) return;
      try {
        const data = await api.getProjects(organization.id);
        setProjects(data.projects || []);
      } catch (error) {
        console.error('Failed to load projects:', error);
      } finally {
        setLoading(false);
      }
    };

    loadProjects();
  }, [organization]);

  const handleCreateProject = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!organization || !newProjectName.trim()) return;

    try {
      const project = await api.createProject(organization.id, {
        name: newProjectName.trim(),
        description: newProjectDescription.trim(),
      });
      setProjects((prev) => [project, ...prev]);
      setShowCreateModal(false);
      setNewProjectName('');
      setNewProjectDescription('');
      navigate(`/projects/${project.id}`);
    } catch (error) {
      console.error('Failed to create project:', error);
      alert('Failed to create project');
    }
  };

  const handleDeleteProject = async (projectId: string) => {
    if (!confirm('Are you sure you want to delete this project? This cannot be undone.')) return;

    try {
      // Would call delete API
      setProjects((prev) => prev.filter((p) => p.id !== projectId));
    } catch (error) {
      console.error('Failed to delete project:', error);
    }
  };

  const formatDate = (dateString: string) => {
    return new Date(dateString).toLocaleDateString('en-US', {
      year: 'numeric',
      month: 'short',
      day: 'numeric',
    });
  };

  if (loading) {
    return (
      <div className="projects loading">
        <div className="skeleton-card" />
        <div className="skeleton-card" />
        <div className="skeleton-card" />
      </div>
    );
  }

  return (
    <div className="projects">
      <header className="page-header">
        <div>
          <h1>Projects</h1>
          <p className="subtitle">Organize your work and collaborate with your team</p>
        </div>
        <button className="btn-primary" onClick={() => setShowCreateModal(true)}>
          + New Project
        </button>
      </header>

      <div className="projects-grid">
        {projects.length === 0 ? (
          <div className="empty-state">
            <div className="empty-icon">📁</div>
            <h2>No projects yet</h2>
            <p>Create your first project to start organizing your work</p>
            <button className="btn-primary" onClick={() => setShowCreateModal(true)}>
              Create Project
            </button>
          </div>
        ) : (
          projects.map((project) => (
            <article key={project.id} className="project-card">
              <div className="project-header">
                <div className="project-info">
                  <h3>{project.name}</h3>
                  {project.description && <p>{project.description}</p>}
                </div>
                <div className="project-visibility">
                  <span className={`visibility-badge ${project.visibility}`}>
                    {project.visibility}
                  </span>
                </div>
              </div>

              <div className="project-meta">
                <div className="meta-item">
                  <span className="meta-label">Conversations</span>
                  <span className="meta-value">{project.conversation_count}</span>
                </div>
                <div className="meta-item">
                  <span className="meta-label">Members</span>
                  <span className="meta-value">{project.member_count}</span>
                </div>
                <div className="meta-item">
                  <span className="meta-label">Updated</span>
                  <span className="meta-value">{formatDate(project.updated_at)}</span>
                </div>
              </div>

              <div className="project-actions">
                <Link to={`/projects/${project.id}`} className="btn-secondary">
                  Open
                </Link>
                <Link to={`/projects/${project.id}/conversations/new`} className="btn-secondary">
                  New Chat
                </Link>
                <button
                  className="btn-danger"
                  onClick={() => handleDeleteProject(project.id)}
                >
                  Delete
                </button>
              </div>
            </article>
          ))
        )}
      </div>

      {/* Create Project Modal */}
      {showCreateModal && (
        <div className="modal-overlay" onClick={() => setShowCreateModal(false)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <header className="modal-header">
              <h2>Create Project</h2>
              <button className="modal-close" onClick={() => setShowCreateModal(false)}>✕</button>
            </header>
            <form onSubmit={handleCreateProject}>
              <div className="form-group">
                <label htmlFor="project-name">Project Name *</label>
                <input
                  id="project-name"
                  type="text"
                  value={newProjectName}
                  onChange={(e) => setNewProjectName(e.target.value)}
                  placeholder="My Awesome Project"
                  required
                  autoFocus
                />
              </div>
              <div className="form-group">
                <label htmlFor="project-description">Description</label>
                <textarea
                  id="project-description"
                  value={newProjectDescription}
                  onChange={(e) => setNewProjectDescription(e.target.value)}
                  placeholder="What's this project about?"
                  rows={3}
                />
              </div>
              <div className="modal-actions">
                <button type="button" className="btn-secondary" onClick={() => setShowCreateModal(false)}>
                  Cancel
                </button>
                <button type="submit" className="btn-primary">
                  Create Project
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};

export default Projects;