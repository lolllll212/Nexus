/**
 * Projects — file-backed workspaces.
 *
 * Fixes:
 *   - `if (!organization) return;` sat before the try/finally, so a null
 *     organization left `loading` true forever (permanent skeleton).
 *   - Delete was a client-side lie that removed the row but kept the project on
 *     the server; it now calls `DELETE /api/projects/{id}`.
 *   - Stats showed "conversations / members", neither of which the backend
 *     tracks. The card now reports real file counts.
 *   - The create modal used raw divs with no dialog semantics; it uses the
 *     shared accessible Modal.
 */

import React, { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { FileText, FolderKanban, Plus, Trash2 } from 'lucide-react';
import { api, ApiError, type Project } from '@services/api';
import { EmptyState, ErrorState, LoadingState, Modal, Notice, PageHeader } from '@components/ui';
import { formatDate } from '@utils/format';
import './Projects.css';

const Projects: React.FC = () => {
  const navigate = useNavigate();

  const [projects, setProjects] = useState<Project[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [showCreate, setShowCreate] = useState(false);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [creating, setCreating] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const [deletingId, setDeletingId] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.getProjects();
      setProjects(data.projects);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Could not load projects.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const openCreate = () => {
    setFormError(null);
    setName('');
    setDescription('');
    setShowCreate(true);
  };

  const handleCreate = async (event: React.FormEvent) => {
    event.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) {
      setFormError('Give the project a name.');
      return;
    }

    setCreating(true);
    setFormError(null);
    try {
      const project = await api.createProject(undefined, {
        name: trimmed,
        description: description.trim() || undefined,
      });
      setProjects((prev) => [project, ...prev]);
      setShowCreate(false);
      navigate(`/projects/${project.id}`);
    } catch (err) {
      setFormError(err instanceof ApiError ? err.detail : 'Could not create the project.');
    } finally {
      setCreating(false);
    }
  };

  const handleDelete = async (project: Project) => {
    const confirmed = window.confirm(
      `Delete "${project.name}"? Its stored files are removed from this workspace.`
    );
    if (!confirmed) return;

    setDeletingId(project.id);
    setError(null);
    try {
      await api.deleteProject(project.id);
      setProjects((prev) => prev.filter((item) => item.id !== project.id));
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Could not delete the project.');
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <div className="projects">
      <PageHeader
        title="Projects"
        subtitle="Reusable workspaces of files and context, scoped to your API key."
        actions={
          <button type="button" className="nx-btn nx-btn--primary" onClick={openCreate}>
            <Plus size={15} aria-hidden="true" />
            New project
          </button>
        }
      />

      {error && <ErrorState message={error} onRetry={() => void load()} />}

      {loading ? (
        <LoadingState label="Loading projects" rows={3} />
      ) : projects.length === 0 ? (
        <EmptyState
          title="No projects yet"
          description="Projects keep files and context together so the assistant can reuse them across chats."
          icon={<FolderKanban size={18} />}
          action={
            <button type="button" className="nx-btn nx-btn--primary" onClick={openCreate}>
              Create your first project
            </button>
          }
        />
      ) : (
        <div className="projects-grid">
          {projects.map((project) => (
            <article key={project.id} className="project-card">
              <div className="project-header">
                <div className="project-info">
                  <h3>{project.name}</h3>
                  {project.description && <p>{project.description}</p>}
                </div>
                <span className="visibility-badge">private</span>
              </div>

              <div className="project-meta">
                <div className="meta-item">
                  <FileText size={14} aria-hidden="true" />
                  <span className="meta-value">
                    {project.file_count} file{project.file_count === 1 ? '' : 's'}
                  </span>
                </div>
                <div className="meta-item">
                  <span className="meta-label">Updated</span>
                  <span className="meta-value">{formatDate(project.updated_at)}</span>
                </div>
              </div>

              <div className="project-actions">
                <Link to={`/projects/${project.id}`} className="nx-btn">
                  Open
                </Link>
                <button
                  type="button"
                  className="nx-btn nx-btn--danger"
                  onClick={() => void handleDelete(project)}
                  disabled={deletingId === project.id}
                >
                  <Trash2 size={14} aria-hidden="true" />
                  {deletingId === project.id ? 'Deleting…' : 'Delete'}
                </button>
              </div>
            </article>
          ))}
        </div>
      )}

      <Modal
        open={showCreate}
        title="Create project"
        description="Projects are tenant-scoped and stored server-side."
        onClose={() => setShowCreate(false)}
        size="md"
        footer={
          <>
            <button type="button" className="nx-btn" onClick={() => setShowCreate(false)}>
              Cancel
            </button>
            <button
              type="submit"
              form="create-project-form"
              className="nx-btn nx-btn--primary"
              disabled={creating}
            >
              {creating ? 'Creating…' : 'Create project'}
            </button>
          </>
        }
      >
        <form id="create-project-form" className="nx-form" onSubmit={handleCreate}>
          {formError && <Notice tone="danger">{formError}</Notice>}

          <label className="nx-field">
            <span className="nx-field-label">
              Name <span aria-hidden="true">*</span>
            </span>
            <input
              className="nx-input"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="Nexus redesign"
              autoFocus
              required
              maxLength={200}
            />
          </label>

          <label className="nx-field">
            <span className="nx-field-label">Description</span>
            <textarea
              className="nx-input"
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              placeholder="What belongs in this project?"
              rows={3}
            />
          </label>
        </form>
      </Modal>
    </div>
  );
};

export default Projects;
