/**
 * Administration — what an operator can actually inspect on this instance.
 *
 * The previous page was `@ts-nocheck`'d out of the typecheck and rendered three
 * fabricated tables (users, organizations, audit log) sourced from endpoints
 * that do not exist. It also crashed on an empty organization name
 * (`org.name[0].toUpperCase()`) and logged `undefined` from a broken
 * `console.error`.
 *
 * This deployment authenticates with static API keys, so there is no user
 * directory and no audit trail to show. Those panels now say so explicitly
 * instead of inventing rows. What *is* real — health, token usage, inventory,
 * dream cycles, self-heal — is wired to its endpoint.
 */

import React, { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  Brain,
  CheckCircle2,
  Database,
  FolderKanban,
  MessageSquare,
  Moon,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  Users,
  Wrench,
  Zap,
} from 'lucide-react';
import { api, ApiError } from '@services/api';
import { ErrorState, LoadingState, Notice, PageHeader, Spinner } from '@components/ui';
import { formatCompactNumber, formatNumber, formatRelativeTime } from '@utils/format';
import './Admin.css';

interface Inventory {
  projects: number;
  conversations: number;
  tools: number;
  memories: number;
  concepts: number;
}

interface DreamEntry {
  session_id: string;
  duration_seconds: number;
  tenant_id: string;
  recall_probes: number;
  recall_delta: number | null;
}

const Admin: React.FC = () => {
  const [health, setHealth] = useState<{ status: string; tools_loaded?: number } | null>(null);
  const [inventory, setInventory] = useState<Inventory | null>(null);
  const [costs, setCosts] = useState<{
    requests: number;
    prompt_tokens: number;
    completion_tokens: number;
    total_tokens: number;
    cost_usd: number;
    by_model: Record<string, { requests: number; total_tokens: number; cost_usd: number }>;
  } | null>(null);
  const [dreams, setDreams] = useState<DreamEntry[]>([]);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [dreaming, setDreaming] = useState(false);
  const [healing, setHealing] = useState(false);
  const [notice, setNotice] = useState<{ tone: 'success' | 'danger'; text: string } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [healthData, projects, conversations, tools, memory, costData, dreamData] =
        await Promise.all([
          api.getHealth(),
          api.getProjects().catch(() => ({ projects: [] })),
          api.getConversations().catch(() => ({ conversations: [] })),
          api.getTools().catch(() => ({ tools: [] })),
          api.getMemoryStats().catch(() => null),
          api.getCosts().catch(() => null),
          api.getDreams(10).catch(() => []),
        ]);

      setHealth(healthData);
      setInventory({
        projects: projects.projects.length,
        conversations: conversations.conversations.length,
        tools: tools.tools.length,
        memories: memory?.total_items ?? 0,
        concepts: memory?.total_concepts ?? 0,
      });
      setCosts(costData);
      setDreams(dreamData);
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : 'Could not read instance state.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleDream = async () => {
    setDreaming(true);
    setNotice(null);
    try {
      const result = await api.triggerDream();
      setNotice({
        tone: 'success',
        text: `Dream cycle ${result.session_id} finished. Next run ${formatRelativeTime(result.next_dream_at)}.`,
      });
      void load();
    } catch (err) {
      setNotice({
        tone: 'danger',
        text: err instanceof ApiError ? err.detail : 'The dream cycle could not be started.',
      });
    } finally {
      setDreaming(false);
    }
  };

  const handleSelfHeal = async () => {
    setHealing(true);
    setNotice(null);
    try {
      const result = await api.triggerSelfHeal();
      setNotice({ tone: 'success', text: result.message });
    } catch (err) {
      setNotice({
        tone: 'danger',
        text: err instanceof ApiError ? err.detail : 'The self-heal pass failed.',
      });
    } finally {
      setHealing(false);
    }
  };

  return (
    <div className="admin">
      <PageHeader
        title="Administration"
        subtitle="Instance health, usage, and inventory. This is a single-tenant, API-key deployment."
        actions={
          <button type="button" className="nx-btn" onClick={() => void load()} disabled={loading}>
            <RefreshCw size={15} className={loading ? 'nx-spin' : undefined} aria-hidden="true" />
            Refresh
          </button>
        }
      />

      {notice && (
        <Notice tone={notice.tone} onDismiss={() => setNotice(null)}>
          {notice.text}
        </Notice>
      )}

      {error && <ErrorState message={error} onRetry={() => void load()} />}

      {loading && !inventory ? (
        <LoadingState label="Reading instance state" rows={4} />
      ) : (
        <>
          <section className="admin-grid" aria-label="Instance overview">
            <article className="admin-card">
              <header className="admin-card-head">
                <Activity size={16} aria-hidden="true" />
                <h2>Health</h2>
              </header>
              <div className="admin-health">
                <span
                  className={`admin-health-dot${health?.status === 'healthy' ? ' ok' : ' warn'}`}
                  aria-hidden="true"
                />
                <div>
                  <strong>{health?.status ?? 'unknown'}</strong>
                  <p>
                    {health?.tools_loaded ?? inventory?.tools ?? 0} tools loaded · GET
                    /v1/system/health
                  </p>
                </div>
              </div>
            </article>

            <article className="admin-card">
              <header className="admin-card-head">
                <Database size={16} aria-hidden="true" />
                <h2>Inventory</h2>
              </header>
              <dl className="admin-facts">
                <div>
                  <dt>
                    <FolderKanban size={13} aria-hidden="true" /> Projects
                  </dt>
                  <dd>{formatNumber(inventory?.projects ?? 0)}</dd>
                </div>
                <div>
                  <dt>
                    <MessageSquare size={13} aria-hidden="true" /> Sessions
                  </dt>
                  <dd>{formatNumber(inventory?.conversations ?? 0)}</dd>
                </div>
                <div>
                  <dt>
                    <Wrench size={13} aria-hidden="true" /> Tools
                  </dt>
                  <dd>{formatNumber(inventory?.tools ?? 0)}</dd>
                </div>
                <div>
                  <dt>
                    <Brain size={13} aria-hidden="true" /> Memories
                  </dt>
                  <dd>{formatNumber(inventory?.memories ?? 0)}</dd>
                </div>
                <div>
                  <dt>
                    <Sparkles size={13} aria-hidden="true" /> Concepts
                  </dt>
                  <dd>{formatNumber(inventory?.concepts ?? 0)}</dd>
                </div>
              </dl>
            </article>

            <article className="admin-card">
              <header className="admin-card-head">
                <Zap size={16} aria-hidden="true" />
                <h2>Token usage</h2>
              </header>
              <dl className="admin-facts">
                <div>
                  <dt>Requests</dt>
                  <dd>{formatCompactNumber(costs?.requests ?? 0)}</dd>
                </div>
                <div>
                  <dt>Total tokens</dt>
                  <dd>{formatCompactNumber(costs?.total_tokens ?? 0)}</dd>
                </div>
                <div>
                  <dt>Prompt</dt>
                  <dd>{formatCompactNumber(costs?.prompt_tokens ?? 0)}</dd>
                </div>
                <div>
                  <dt>Completion</dt>
                  <dd>{formatCompactNumber(costs?.completion_tokens ?? 0)}</dd>
                </div>
                <div>
                  <dt>Spend</dt>
                  <dd>${(costs?.cost_usd ?? 0).toFixed(4)}</dd>
                </div>
              </dl>
            </article>
          </section>

          {costs && Object.keys(costs.by_model).length > 0 && (
            <section className="admin-panel" aria-label="Usage by model">
              <h2>Usage by model</h2>
              <table className="admin-table">
                <thead>
                  <tr>
                    <th scope="col">Model</th>
                    <th scope="col">Requests</th>
                    <th scope="col">Tokens</th>
                    <th scope="col">Cost</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(costs.by_model)
                    .sort((a, b) => b[1].total_tokens - a[1].total_tokens)
                    .map(([model, stats]) => (
                      <tr key={model}>
                        <td className="admin-model">{model}</td>
                        <td>{formatNumber(stats.requests)}</td>
                        <td>{formatCompactNumber(stats.total_tokens)}</td>
                        <td>${stats.cost_usd.toFixed(4)}</td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </section>
          )}

          <section className="admin-panel" aria-label="Autonomy operations">
            <h2>Autonomy</h2>
            <p className="admin-panel-hint">
              Both actions are admin-guarded on the backend and run against this instance only.
            </p>

            <div className="admin-actions">
              <div className="admin-action">
                <div>
                  <strong>
                    <Moon size={14} aria-hidden="true" /> Dream cycle
                  </strong>
                  <p>
                    Consolidates recent memories and reports the recall delta. {dreams.length} recent
                    cycle{dreams.length === 1 ? '' : 's'} recorded.
                  </p>
                </div>
                <button
                  type="button"
                  className="nx-btn nx-btn--primary"
                  onClick={() => void handleDream()}
                  disabled={dreaming}
                >
                  {dreaming ? <Spinner label="Dreaming" /> : <Moon size={14} aria-hidden="true" />}
                  {dreaming ? 'Running…' : 'Run now'}
                </button>
              </div>

              <div className="admin-action">
                <div>
                  <strong>
                    <Wrench size={14} aria-hidden="true" /> Tool self-heal
                  </strong>
                  <p>Re-validates generated tools and repairs ones that stopped matching their tests.</p>
                </div>
                <button
                  type="button"
                  className="nx-btn"
                  onClick={() => void handleSelfHeal()}
                  disabled={healing}
                >
                  {healing ? <Spinner label="Healing" /> : <RefreshCw size={14} aria-hidden="true" />}
                  {healing ? 'Running…' : 'Run check'}
                </button>
              </div>
            </div>

            {dreams.length > 0 && (
              <ul className="admin-dreams">
                {dreams.map((dream) => (
                  <li key={dream.session_id}>
                    <CheckCircle2 size={13} aria-hidden="true" />
                    <span className="admin-dream-id">{dream.session_id.slice(0, 12)}</span>
                    <span>{dream.duration_seconds.toFixed(1)}s</span>
                    <span>{dream.recall_probes} recall probes</span>
                    {dream.recall_delta !== null && (
                      <span
                        className={`admin-delta${dream.recall_delta >= 0 ? ' up' : ' down'}`}
                      >
                        Δ {dream.recall_delta >= 0 ? '+' : ''}
                        {(dream.recall_delta * 100).toFixed(1)}%
                      </span>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="admin-panel admin-panel--unsupported" aria-label="Unavailable features">
            <h2>
              <ShieldAlert size={15} aria-hidden="true" /> Not available in this deployment
            </h2>
            <p className="admin-panel-hint">
              NEXUS authenticates with static API keys (<code>NEXUS_API_KEYS</code>), not a user
              directory. These screens were built for a JWT auth server that is not running here, so
              they are listed as unavailable rather than filled with placeholder rows.
            </p>
            <ul className="admin-unsupported">
              <li>
                <Users size={14} aria-hidden="true" />
                <div>
                  <strong>User directory</strong>
                  <span>Every request is the same operator identity derived from the API key.</span>
                </div>
              </li>
              <li>
                <AlertTriangle size={14} aria-hidden="true" />
                <div>
                  <strong>Audit log</strong>
                  <span>No audit events are persisted by this instance.</span>
                </div>
              </li>
              <li>
                <ShieldAlert size={14} aria-hidden="true" />
                <div>
                  <strong>Organization management</strong>
                  <span>
                    Tenancy is fixed by the key's tenant; there is nothing to create or delete.
                  </span>
                </div>
              </li>
            </ul>
          </section>
        </>
      )}
    </div>
  );
};

/** Inline so the page does not need another icon import name clash. */
export default Admin;
