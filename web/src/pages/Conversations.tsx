/**
 * Conversations — session list and transcript view.
 *
 * Fixes:
 *   - The router never defined `/conversations/:id`, so clicking a conversation
 *     fell through the catch-all and bounced back to the dashboard.
 *   - `filteredProjects` was computed and never used; the list showed every
 *     project regardless of the active filter.
 *   - Filter checkboxes were uncontrolled no-ops; Pin/Share did nothing. They
 *     are gone rather than pretending to work.
 *   - Project scoping is not a backend concept for chat sessions, so the
 *     sidebar now says so instead of silently showing unrelated sessions.
 *   - Create-modal used raw divs; delete had no confirmation; the transcript
 *     did not exist at all.
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { ArrowLeft, MessageSquare, Plus, Search, Trash2 } from 'lucide-react';
import {
  api,
  ApiError,
  type Conversation,
  type Message as ChatMessage,
} from '@services/api';
import {
  EmptyState,
  ErrorState,
  LoadingState,
  Modal,
  Notice,
  PageHeader,
} from '@components/ui';
import { formatRelativeTime, truncate } from '@utils/format';
import './Conversations.css';

const Conversations: React.FC = () => {
  const { conversationId } = useParams<{ conversationId?: string }>();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();

  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [messages, setMessages] = useState<ChatMessage[] | null>(null);
  const [detail, setDetail] = useState<Conversation | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [showCreate, setShowCreate] = useState(searchParams.get('new') === '1');
  const [title, setTitle] = useState('');
  const [creating, setCreating] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState('');

  const query = (searchParams.get('q') ?? '').trim().toLowerCase();

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.getConversations();
      setConversations(data.conversations);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Could not load conversations.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  // Transcript for the detail route.
  useEffect(() => {
    if (!conversationId) {
      setDetail(null);
      setMessages(null);
      return;
    }

    let cancelled = false;
    const loadDetail = async () => {
      setError(null);
      try {
        const data = await api.getConversation(conversationId);
        if (cancelled) return;
        setDetail(data.conversation);
        setMessages(data.messages);
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof ApiError ? err.detail : 'Could not open that conversation.');
        }
      }
    };

    void loadDetail();
    return () => {
      cancelled = true;
    };
  }, [conversationId]);

  const filtered = useMemo(() => {
    if (!query) return conversations;
    return conversations.filter(
      (item) =>
        item.title.toLowerCase().includes(query) ||
        (item.last_message ?? '').toLowerCase().includes(query)
    );
  }, [conversations, query]);

  const openCreate = () => {
    setFormError(null);
    setTitle('');
    setShowCreate(true);
  };

  const handleCreate = async (event: React.FormEvent) => {
    event.preventDefault();
    const trimmed = title.trim();
    if (!trimmed) {
      setFormError('Give the conversation a title.');
      return;
    }

    setCreating(true);
    setFormError(null);
    try {
      const conversation = await api.createConversation({ title: trimmed });
      setConversations((prev) => [conversation, ...prev]);
      setShowCreate(false);
      navigate(`/conversations/${conversation.id}`);
    } catch (err) {
      setFormError(err instanceof ApiError ? err.detail : 'Could not create the conversation.');
    } finally {
      setCreating(false);
    }
  };

  const handleDelete = async (conversation: Conversation) => {
    if (!window.confirm(`Delete "${conversation.title}"? This cannot be undone.`)) return;
    setError(null);
    try {
      await api.deleteConversation(conversation.id);
      setConversations((prev) => prev.filter((item) => item.id !== conversation.id));
      if (detail?.id === conversation.id) navigate('/conversations');
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Could not delete the conversation.');
    }
  };

  const handleRename = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!renamingId) return;
    const trimmed = renameValue.trim();
    if (!trimmed) return;

    try {
      const updated = await api.updateConversation(renamingId, { title: trimmed });
      setConversations((prev) =>
        prev.map((item) => (item.id === updated.id ? updated : item))
      );
      if (detail?.id === updated.id) setDetail(updated);
      setRenamingId(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Could not rename the conversation.');
    }
  };

  const isDetail = Boolean(conversationId);

  return (
    <div className="conversations">
      {isDetail ? (
        <div className="conversation-detail">
          <Link className="detail-back" to="/conversations">
            <ArrowLeft size={15} aria-hidden="true" />
            All conversations
          </Link>

          {error ? (
            <ErrorState title="Could not open conversation" message={error} onRetry={() => void load()} />
          ) : !detail || messages === null ? (
            <LoadingState label="Loading transcript" rows={3} />
          ) : (
            <article className="transcript">
              <header className="transcript-header">
                <div>
                  <h1>{detail.title || 'Untitled conversation'}</h1>
                  <p>
                    {detail.message_count} messages · updated{' '}
                    {formatRelativeTime(detail.updated_at)}
                    {detail.model ? ` · ${detail.model}` : ''}
                  </p>
                </div>
                <div className="transcript-actions">
                  <a
                    className="nx-btn"
                    href={`/chat.html?session=${encodeURIComponent(detail.id)}`}
                  >
                    Continue in chat
                  </a>
                  <button
                    type="button"
                    className="nx-btn nx-btn--danger"
                    onClick={() => void handleDelete(detail)}
                  >
                    <Trash2 size={14} aria-hidden="true" />
                    Delete
                  </button>
                </div>
              </header>

              {messages.length === 0 ? (
                <EmptyState
                  title="No messages yet"
                  description="This session is empty; open it in the chat workspace to start talking."
                  icon={<MessageSquare size={18} />}
                  action={
                    <a className="nx-btn nx-btn--primary" href="/chat.html">
                      Open chat
                    </a>
                  }
                />
              ) : (
                <ol className="message-list">
                  {messages.map((message) => (
                    <li key={message.id} className={`message message--${message.role}`}>
                      <span className="message-role" aria-hidden="true">
                        {message.role === 'user' ? 'You' : message.role === 'assistant' ? 'Nexus' : 'System'}
                      </span>
                      <div className="message-body">
                        <p>{message.content}</p>
                        <span className="message-time">
                          {formatRelativeTime(message.created_at)}
                        </span>
                      </div>
                    </li>
                  ))}
                </ol>
              )}
            </article>
          )}
        </div>
      ) : (
        <>
          <PageHeader
            title="Conversations"
            subtitle={`${conversations.length} session${conversations.length === 1 ? '' : 's'} stored on this instance.`}
            actions={
              <button type="button" className="nx-btn nx-btn--primary" onClick={openCreate}>
                <Plus size={15} aria-hidden="true" />
                New conversation
              </button>
            }
          />

          <div className="conversations-search">
            <Search size={15} aria-hidden="true" />
            <input
              type="search"
              value={searchParams.get('q') ?? ''}
              onChange={(event) => {
                const value = event.target.value;
                navigate(value ? `/conversations?q=${encodeURIComponent(value)}` : '/conversations', {
                  replace: true,
                });
              }}
              placeholder="Search by title or content"
              aria-label="Search conversations"
            />
            {query && (
              <button
                type="button"
                className="search-clear"
                onClick={() => navigate('/conversations', { replace: true })}
              >
                Clear
              </button>
            )}
          </div>

          {error && <ErrorState message={error} onRetry={() => void load()} />}

          {loading ? (
            <LoadingState label="Loading conversations" rows={4} />
          ) : filtered.length === 0 ? (
            <EmptyState
              title={query ? 'No matching conversations' : 'No conversations yet'}
              description={
                query
                  ? 'Try a different search, or start a new conversation.'
                  : 'Start a conversation in the chat workspace; it is saved here automatically.'
              }
              icon={<MessageSquare size={18} />}
              action={
                query ? (
                  <button
                    type="button"
                    className="nx-btn"
                    onClick={() => navigate('/conversations', { replace: true })}
                  >
                    Clear search
                  </button>
                ) : (
                  <button type="button" className="nx-btn nx-btn--primary" onClick={openCreate}>
                    New conversation
                  </button>
                )
              }
            />
          ) : (
            <ul className="conversations-list">
              {filtered.map((conversation) => (
                <li key={conversation.id} className="conversation-item">
                  <Link to={`/conversations/${conversation.id}`} className="conversation-link">
                    <span className="conv-icon" aria-hidden="true">
                      <MessageSquare size={15} />
                    </span>
                    <span className="conv-content">
                      <span className="conv-header">
                        <h4>{conversation.title || 'Untitled conversation'}</h4>
                        <span className="conv-date">
                          {formatRelativeTime(conversation.updated_at)}
                        </span>
                      </span>
                      <span className="conv-preview">
                        {conversation.last_message
                          ? truncate(conversation.last_message, 120)
                          : 'No messages yet'}
                      </span>
                      <span className="conv-meta">
                        <span className="message-count">
                          {conversation.message_count} message
                          {conversation.message_count === 1 ? '' : 's'}
                        </span>
                        {conversation.model && <span className="project-tag">{conversation.model}</span>}
                      </span>
                    </span>
                  </Link>
                  <div className="conv-actions">
                    <button
                      type="button"
                      className="nx-btn nx-btn--quiet"
                      onClick={() => {
                        setRenamingId(conversation.id);
                        setRenameValue(conversation.title);
                      }}
                    >
                      Rename
                    </button>
                    <button
                      type="button"
                      className="nx-btn nx-btn--quiet"
                      aria-label={`Delete ${conversation.title}`}
                      onClick={() => void handleDelete(conversation)}
                    >
                      <Trash2 size={15} />
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </>
      )}

      <Modal
        open={showCreate}
        title="New conversation"
        description="Sessions are scoped to this API key and listed in the chat workspace."
        onClose={() => setShowCreate(false)}
        size="sm"
        footer={
          <>
            <button type="button" className="nx-btn" onClick={() => setShowCreate(false)}>
              Cancel
            </button>
            <button
              type="submit"
              form="create-conversation-form"
              className="nx-btn nx-btn--primary"
              disabled={creating}
            >
              {creating ? 'Creating…' : 'Create'}
            </button>
          </>
        }
      >
        <form id="create-conversation-form" className="nx-form" onSubmit={handleCreate}>
          {formError && <Notice tone="danger">{formError}</Notice>}
          <label className="nx-field">
            <span className="nx-field-label">
              Title <span aria-hidden="true">*</span>
            </span>
            <input
              className="nx-input"
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              placeholder="Prove e = mc²"
              autoFocus
              required
            />
          </label>
        </form>
      </Modal>

      <Modal
        open={Boolean(renamingId)}
        title="Rename conversation"
        onClose={() => setRenamingId(null)}
        size="sm"
        footer={
          <>
            <button type="button" className="nx-btn" onClick={() => setRenamingId(null)}>
              Cancel
            </button>
            <button
              type="submit"
              form="rename-conversation-form"
              className="nx-btn nx-btn--primary"
            >
              Save
            </button>
          </>
        }
      >
        <form id="rename-conversation-form" className="nx-form" onSubmit={handleRename}>
          <label className="nx-field">
            <span className="nx-field-label">Title</span>
            <input
              className="nx-input"
              value={renameValue}
              onChange={(event) => setRenameValue(event.target.value)}
              autoFocus
            />
          </label>
        </form>
      </Modal>
    </div>
  );
};

export default Conversations;
