/**
 * Dream & Self-Heal workspace view.
 *
 * Reads `GET /api/dashboard/autonomy` for the nightly dream schedule, durable
 * dream run history, self-heal policy, and a live tool-health snapshot. The
 * run buttons call the admin-guarded `POST /v1/system/dream` and
 * `POST /v1/system/self-heal` endpoints and refresh the snapshot afterwards.
 *
 * Every API method is feature-detected so older clients and test mocks that
 * only expose a subset of `api.*` keep rendering the offline guidance state.
 */

import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Loader2,
  Moon,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  Wrench,
} from 'lucide-react';
import {
  api,
  type DashboardAutonomy,
  type DreamRunEntry,
  type DreamTriggerResponse,
  type SelfHealRunReport,
} from '../../services/api';
import { formatFullDateTime, formatListTime, formatNumber, titleCase } from './workspaceData';
import {
  Badge,
  Button,
  EmptyBlock,
  StatCard,
  ViewHeader,
  useToast,
  type BadgeTone,
} from './ViewPrimitives';

interface AutonomyApiSurface {
  getDashboardAutonomy?: () => Promise<DashboardAutonomy>;
  triggerDream?: () => Promise<DreamTriggerResponse>;
  triggerSelfHeal?: () => Promise<SelfHealRunReport>;
}

function autonomyApi(): AutonomyApiSurface {
  return api as unknown as AutonomyApiSurface;
}

function errorMessage(err: unknown, fallback: string): string {
  if (err && typeof err === 'object' && 'detail' in err) {
    const detail = (err as { detail?: unknown }).detail;
    if (typeof detail === 'string' && detail.trim()) return detail;
  }
  if (err instanceof Error && err.message) return err.message;
  return fallback;
}

function formatDelta(delta: number | null | undefined): string {
  if (delta === null || delta === undefined || Number.isNaN(delta)) return '-';
  const pct = delta * 100;
  return `${pct >= 0 ? '+' : ''}${pct.toFixed(1)}%`;
}

function formatBitsDelta(delta: number | null | undefined): string {
  if (delta === null || delta === undefined || Number.isNaN(delta)) return '-';
  return `${delta >= 0 ? '+' : ''}${delta.toFixed(2)} b`;
}

function healTone(status?: string): BadgeTone {
  if (status === 'ok' || status === 'healthy') return 'success';
  if (status === 'blocked') return 'warning';
  if (status === 'degraded' || status === 'error') return 'danger';
  return 'neutral';
}

function dreamSummaryLine(run: DreamRunEntry): string {
  if (run.summary) return run.summary;
  const parts: string[] = [];
  if (run.compression?.semantic_fragments_created !== undefined) {
    parts.push(`${run.compression.semantic_fragments_created} semantic facts`);
  }
  if (run.pruning?.vectors_pruned !== undefined || run.pruning?.synapses_pruned !== undefined) {
    parts.push(
      `${run.pruning?.vectors_pruned ?? 0} vectors / ${run.pruning?.synapses_pruned ?? 0} synapses pruned`,
    );
  }
  const simulation = run.simulation;
  if (simulation) {
    const verified = Array.isArray(simulation.solutions_verified)
      ? simulation.solutions_verified.length
      : simulation.verified_solutions ?? 0;
    parts.push(`${verified} verified solutions`);
  }
  const consolidation = run.consolidation;
  if (consolidation) {
    const clusters = Array.isArray(consolidation.clusters_identified)
      ? consolidation.clusters_identified.length
      : consolidation.clusters ?? 0;
    parts.push(`${clusters} core clusters`);
  }
  return parts.join(', ') || 'No dream changes recorded';
}

export const AutonomyView: React.FC = () => {
  const toast = useToast();
  const [data, setData] = useState<DashboardAutonomy | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [liveAvailable, setLiveAvailable] = useState(true);
  const [lastChecked, setLastChecked] = useState<string | null>(null);
  const [dreaming, setDreaming] = useState(false);
  const [healing, setHealing] = useState(false);
  const requestRef = useRef(0);
  const aliveRef = useRef(true);

  const load = useCallback(async () => {
    const requestId = requestRef.current + 1;
    requestRef.current = requestId;
    setLoading(true);
    setError(null);
    const surface = autonomyApi();
    if (typeof surface.getDashboardAutonomy !== 'function') {
      if (aliveRef.current && requestRef.current === requestId) {
        setLiveAvailable(false);
        setData(null);
        setLastChecked(new Date().toISOString());
        setLoading(false);
      }
      return;
    }
    try {
      const snapshot = await surface.getDashboardAutonomy();
      if (!aliveRef.current || requestRef.current !== requestId) return;
      setLiveAvailable(true);
      setData(snapshot ?? null);
    } catch (err) {
      if (!aliveRef.current || requestRef.current !== requestId) return;
      setLiveAvailable(true);
      setData(null);
      setError(errorMessage(err, 'Could not read autonomy status from the backend.'));
    } finally {
      if (aliveRef.current && requestRef.current === requestId) {
        setLastChecked(new Date().toISOString());
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    aliveRef.current = true;
    void load();
    return () => {
      aliveRef.current = false;
    };
  }, [load]);

  const runDream = useCallback(async () => {
    const surface = autonomyApi();
    if (typeof surface.triggerDream !== 'function') {
      toast('Dream trigger is unavailable - the API client does not expose it.', 'error');
      return;
    }
    setDreaming(true);
    try {
      const result = await surface.triggerDream();
      toast(`Dream cycle ${result.session_id} finished.`, 'success');
      await load();
    } catch (err) {
      toast(errorMessage(err, 'The dream cycle could not be started.'), 'error');
    } finally {
      if (aliveRef.current) setDreaming(false);
    }
  }, [load, toast]);

  const runSelfHeal = useCallback(async () => {
    const surface = autonomyApi();
    if (typeof surface.triggerSelfHeal !== 'function') {
      toast('Self-heal trigger is unavailable - the API client does not expose it.', 'error');
      return;
    }
    setHealing(true);
    try {
      const report = await surface.triggerSelfHeal();
      toast(
        report.message || 'Self-heal pass finished.',
        report.status === 'degraded' ? 'error' : 'success',
      );
      await load();
    } catch (err) {
      toast(errorMessage(err, 'The self-heal pass failed.'), 'error');
    } finally {
      if (aliveRef.current) setHealing(false);
    }
  }, [load, toast]);

  const dream = data?.dream ?? null;
  const heal = data?.self_heal ?? null;
  const dreamHistory = dream?.history ?? [];
  const healHistory = heal?.history ?? [];
  const tools = heal?.tools ?? [];
  const lastDream = dream?.last_run ?? dreamHistory[0] ?? null;
  const lastHeal = heal?.last_run ?? healHistory[0] ?? null;
  const degraded = heal?.degraded_tools ?? tools.filter((tool) => !tool.healthy).length;
  const nextDreamAt = dream?.schedule?.next_dream_at ?? null;
  const thresholdPct = Math.round((heal?.failure_threshold ?? 0.4) * 100);
  const checkedLabel = lastChecked ? formatListTime(lastChecked) : '-';

  return (
    <div className="aw-view">
      <ViewHeader
        eyebrow="Autonomy"
        title="Dream & Self-Heal"
        description="Overnight memory consolidation (compress, prune, simulate, consolidate) and the budget-gated tool self-healing loop, with durable run history from the live backend."
        actions={
          <>
            <Button
              variant="secondary"
              icon={loading ? Loader2 : RefreshCw}
              disabled={loading}
              onClick={() => void load()}
            >
              Refresh
            </Button>
            <Button
              variant="secondary"
              icon={Moon}
              disabled={dreaming}
              onClick={() => void runDream()}
            >
              {dreaming ? 'Dreaming...' : 'Run dream now'}
            </Button>
            <Button
              variant="primary"
              icon={Wrench}
              disabled={healing}
              onClick={() => void runSelfHeal()}
            >
              {healing ? 'Healing...' : 'Run self-heal'}
            </Button>
          </>
        }
      />

      {error ? (
        <div className="aw-banner is-error" role="alert">
          <AlertTriangle size={16} aria-hidden="true" />
          <div>
            <strong>Live autonomy status unavailable</strong>
            <span>
              {error} - showing offline guidance until the backend responds. Checked {checkedLabel}.
            </span>
          </div>
          <Button variant="secondary" size="sm" onClick={() => void load()} disabled={loading}>
            Retry
          </Button>
        </div>
      ) : null}

      {!liveAvailable ? (
        <div className="aw-banner is-warning" role="status">
          <AlertTriangle size={16} aria-hidden="true" />
          <div>
            <strong>Autonomy API not connected</strong>
            <span>
              This client does not expose GET /api/dashboard/autonomy. The scheduled 03:00 UTC dream
              cycle and the {thresholdPct}% self-heal threshold still apply; connect to a live
              backend to inspect run history and tool health.
            </span>
          </div>
        </div>
      ) : null}

      <div className="aw-stats-grid">
        <StatCard
          label="Dream runs"
          value={dream ? formatNumber(dream.total_runs) : loading ? '...' : '-'}
          icon={Moon}
          hint={nextDreamAt ? `Next ${formatFullDateTime(nextDreamAt)}` : 'Daily at 03:00 UTC'}
        />
        <StatCard
          label="Recall delta"
          value={formatDelta(dream?.latest_recall_delta)}
          icon={Sparkles}
          hint="Hit-rate change across the latest dream"
        />
        <StatCard
          label="Tools checked"
          value={heal ? formatNumber(heal.tools_checked) : loading ? '...' : '-'}
          icon={Wrench}
          hint={
            heal ? `Threshold ${thresholdPct}% success rate` : `Failure threshold ${thresholdPct}%`
          }
        />
        <StatCard
          label="Degraded tools"
          value={heal ? formatNumber(degraded) : loading ? '...' : '-'}
          icon={ShieldAlert}
          hint={lastHeal ? `Last pass ${titleCase(lastHeal.status)}` : 'No self-heal pass recorded'}
        />
      </div>

      <div className="aw-grid-2">
        <section className="aw-card">
          <div className="aw-card-head">
            <div>
              <h2 className="aw-card-title">Dream schedule</h2>
              <p className="aw-card-desc">
                Nightly at 03:00 UTC. Each cycle compresses episodes into semantic facts, prunes
                unused vectors and synapses, simulates fixes, and consolidates core clusters.
              </p>
            </div>
            <Badge tone={dream?.schedule?.enabled === false ? 'warning' : 'info'} dot>
              {dream?.schedule?.enabled === false ? 'Paused' : 'Daily'}
            </Badge>
          </div>
          <div className="aw-kv">
            <div className="aw-kv-row">
              <span className="aw-kv-key">Next dream</span>
              <span className="aw-kv-val">
                {nextDreamAt ? formatFullDateTime(nextDreamAt) : 'Daily at 03:00 UTC'}
              </span>
            </div>
            <div className="aw-kv-row">
              <span className="aw-kv-key">Last run</span>
              <span className="aw-kv-val">
                {lastDream
                  ? `${lastDream.session_id} · ${titleCase(lastDream.status ?? 'completed')} · ${
                      formatFullDateTime(lastDream.started_at ?? '') || 'unknown time'
                    }`
                  : 'No dream cycles recorded yet'}
              </span>
            </div>
            <div className="aw-kv-row">
              <span className="aw-kv-key">Latest summary</span>
              <span className="aw-kv-val">
                {lastDream
                  ? dreamSummaryLine(lastDream)
                  : 'Run a dream cycle to populate the report'}
              </span>
            </div>
            <div className="aw-kv-row">
              <span className="aw-kv-key">Recall probes</span>
              <span className="aw-kv-val">
                {lastDream
                  ? `${formatNumber(lastDream.recall_probes)} probes · delta ${formatDelta(
                      lastDream.recall_delta,
                    )}`
                  : 'Waiting for the first cycle'}
              </span>
            </div>
            <div className="aw-kv-row">
              <span className="aw-kv-key">Memory entropy Δ</span>
              <span className="aw-kv-val">
                {lastDream
                  ? formatBitsDelta(lastDream.entropy_delta)
                  : 'Measured per dream cycle'}
              </span>
            </div>
            {lastDream?.errors && lastDream.errors.length > 0 ? (
              <div className="aw-kv-row">
                <span className="aw-kv-key">Warnings</span>
                <span className="aw-kv-val">{lastDream.errors.slice(0, 2).join(' · ')}</span>
              </div>
            ) : null}
          </div>
        </section>

        <section className="aw-card">
          <div className="aw-card-head">
            <div>
              <h2 className="aw-card-title">Self-heal policy</h2>
              <p className="aw-card-desc">
                Self-generated tools below the success-rate threshold are regenerated through the
                autonomy policy guardrail ({heal?.action ?? 'tool_selfheal'}).
              </p>
            </div>
            <Badge tone={degraded > 0 ? 'warning' : 'success'} dot>
              {degraded > 0 ? `${degraded} degraded` : 'Healthy'}
            </Badge>
          </div>
          <div className="aw-kv">
            <div className="aw-kv-row">
              <span className="aw-kv-key">Policy action</span>
              <span className="aw-kv-val">{heal?.action ?? 'tool_selfheal'}</span>
            </div>
            <div className="aw-kv-row">
              <span className="aw-kv-key">Failure threshold</span>
              <span className="aw-kv-val">{thresholdPct}% success rate</span>
            </div>
            <div className="aw-kv-row">
              <span className="aw-kv-key">Last pass</span>
              <span className="aw-kv-val">
                {lastHeal
                  ? `${titleCase(lastHeal.status)} · ${lastHeal.message}`
                  : 'No self-heal pass recorded yet'}
              </span>
            </div>
            <div className="aw-kv-row">
              <span className="aw-kv-key">Tenant</span>
              <span className="aw-kv-val">{heal?.tenant_id ?? 'default'}</span>
            </div>
            {lastHeal?.degraded_builtins && lastHeal.degraded_builtins.length > 0 ? (
              <div className="aw-kv-row">
                <span className="aw-kv-key">Degraded built-ins</span>
                <span className="aw-kv-val aw-mono">
                  {lastHeal.degraded_builtins.join(', ')}
                </span>
              </div>
            ) : null}
            {lastHeal?.diagnostics?.some((d) => (d.recent_errors?.length ?? 0) > 0) ? (
              <div className="aw-kv-row">
                <span className="aw-kv-key">Latest failure</span>
                <span className="aw-kv-val">
                  {
                    lastHeal.diagnostics.find((d) => (d.recent_errors?.length ?? 0) > 0)
                      ?.recent_errors?.[0]
                  }
                </span>
              </div>
            ) : null}
          </div>
        </section>
      </div>

      <section className="aw-card">
        <div className="aw-card-head">
          <div>
            <h2 className="aw-card-title">Tool health</h2>
            <p className="aw-card-desc">
              Current registry snapshot scored against the {thresholdPct}% self-heal threshold.
            </p>
          </div>
          <Badge tone="info" dot>
            {tools.length} tool{tools.length === 1 ? '' : 's'}
          </Badge>
        </div>
        {tools.length > 0 ? (
          <div className="aw-table-wrap">
            <table className="aw-table">
              <thead>
                <tr>
                  <th>Tool</th>
                  <th>Status</th>
                  <th>Source</th>
                  <th className="aw-num">Uses</th>
                  <th className="aw-num">Success</th>
                  <th>Health</th>
                </tr>
              </thead>
              <tbody>
                {tools.map((tool) => (
                  <tr key={tool.id || tool.name}>
                    <td>
                      <strong>{tool.name}</strong>
                      {tool.description ? (
                        <div className="aw-card-desc">{tool.description}</div>
                      ) : null}
                    </td>
                    <td>{titleCase(tool.status)}</td>
                    <td>{tool.is_self_generated ? 'Self-generated' : 'Built-in'}</td>
                    <td className="aw-num">{formatNumber(tool.use_count)}</td>
                    <td className="aw-num">{Math.round((tool.success_rate ?? 0) * 100)}%</td>
                    <td>
                      <Badge tone={tool.healthy ? 'success' : 'danger'}>
                        {tool.healthy ? 'Healthy' : 'Needs heal'}
                      </Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyBlock
            icon={Wrench}
            title="No tools reported yet"
            body="Connect to the live backend to inspect registered tools and their health."
            action={
              <Button variant="secondary" size="sm" icon={RefreshCw} onClick={() => void load()}>
                Refresh
              </Button>
            }
          />
        )}
      </section>

      <div className="aw-grid-2">
        <section className="aw-card">
          <div className="aw-card-head">
            <div>
              <h2 className="aw-card-title">Dream history</h2>
              <p className="aw-card-desc">
                Durable run reports recorded by the dream session and event listener.
              </p>
            </div>
            <Badge tone="neutral">{dreamHistory.length} recent</Badge>
          </div>
          {dreamHistory.length > 0 ? (
            <div className="aw-table-wrap">
              <table className="aw-table">
                <thead>
                  <tr>
                    <th>Session</th>
                    <th>Started</th>
                    <th>Status</th>
                    <th className="aw-num">Recall Δ</th>
                    <th className="aw-num">Entropy Δ</th>
                    <th>Summary</th>
                  </tr>
                </thead>
                <tbody>
                  {dreamHistory.map((run, index) => (
                    <tr key={`${run.session_id}-${run.started_at ?? index}`}>
                      <td className="aw-mono">{run.session_id}</td>
                      <td>
                        {run.started_at ? formatFullDateTime(run.started_at) : '-'}
                      </td>
                      <td>
                        <Badge tone={run.status === 'completed' ? 'success' : 'info'}>
                          {titleCase(run.status ?? 'completed')}
                        </Badge>
                      </td>
                      <td className="aw-num">{formatDelta(run.recall_delta)}</td>
                      <td className="aw-num">{formatBitsDelta(run.entropy_delta)}</td>
                      <td>
                        {dreamSummaryLine(run)}
                        {run.errors && run.errors.length > 0 ? (
                          <div className="aw-card-desc">⚠ {run.errors[0]}</div>
                        ) : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <EmptyBlock
              icon={Moon}
              title="No dream cycles yet"
              body="Run a dream cycle now or wait for the nightly 03:00 UTC schedule to produce a report."
              action={
                <Button
                  variant="secondary"
                  size="sm"
                  icon={Moon}
                  disabled={dreaming}
                  onClick={() => void runDream()}
                >
                  Run dream now
                </Button>
              }
            />
          )}
        </section>

        <section className="aw-card">
          <div className="aw-card-head">
            <div>
              <h2 className="aw-card-title">Self-heal history</h2>
              <p className="aw-card-desc">
                Diagnostics from each tool self-healing pass, including policy blocks and failures.
              </p>
            </div>
            <Badge tone="neutral">{healHistory.length} recent</Badge>
          </div>
          {healHistory.length > 0 ? (
            <div className="aw-table-wrap">
              <table className="aw-table">
                <thead>
                  <tr>
                    <th>Run</th>
                    <th>Started</th>
                    <th>Status</th>
                    <th className="aw-num">Checked</th>
                    <th className="aw-num">Regenerated</th>
                    <th className="aw-num">Blocked</th>
                    <th className="aw-num">Failed</th>
                  </tr>
                </thead>
                <tbody>
                  {healHistory.map((run, index) => (
                    <tr key={run.run_id ?? `${run.started_at ?? 'run'}-${index}`}>
                      <td className="aw-mono">{run.run_id || '-'}</td>
                      <td>{run.started_at ? formatFullDateTime(run.started_at) : '-'}</td>
                      <td>
                        <Badge tone={healTone(run.status)}>{titleCase(run.status ?? 'ok')}</Badge>
                      </td>
                      <td className="aw-num">{formatNumber(run.checked ?? 0)}</td>
                      <td className="aw-num">{formatNumber(run.regenerated?.length ?? 0)}</td>
                      <td className="aw-num">{formatNumber(run.blocked?.length ?? 0)}</td>
                      <td className="aw-num">{formatNumber(run.failed?.length ?? 0)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <EmptyBlock
              icon={ShieldAlert}
              title="No self-heal passes yet"
              body="Run a self-heal pass now to inspect tool diagnostics, regenerated tools, and policy blocks."
              action={
                <Button
                  variant="secondary"
                  size="sm"
                  icon={Wrench}
                  disabled={healing}
                  onClick={() => void runSelfHeal()}
                >
                  Run self-heal
                </Button>
              }
            />
          )}
        </section>
      </div>
    </div>
  );
};
