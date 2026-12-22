/**
 * ARTEX Lab — live workbench for circuit-breaker LLM pool health, dual-graph
 * exploration lineage, evidence-gated RSI lessons, skill gaps, and Dreamer
 * verbatim-quote candidate facts.
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  BrainCircuit,
  Download,
  GitBranch,
  Lightbulb,
  Plus,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  Sparkles,
  Trash2,
  Upload,
  Wrench,
  Zap,
} from 'lucide-react';
import {
  api,
  type ArtexDiagnostics,
  type ArtexDreamerCandidate,
  type ArtexEdgeKind,
  type ArtexExplorationGraph,
  type ArtexKnowledgeBundle,
  type ArtexLlmHealthSnapshot,
  type ArtexNimProbeResult,
  type ArtexNodeKind,
  type ArtexOverview,
  type ArtexPulse,
  type ArtexRsiLesson,
  type ArtexSkillGap,
  type RawCosts,
} from '../../services/api';
import {
  Badge,
  Button,
  EmptyBlock,
  StatCard,
  ViewHeader,
  downloadTextFile,
  useToast,
  type BadgeTone,
} from './ViewPrimitives';
import { OpenCodeInspector } from '../../components/OpenCodeInspector';
import { SpatialArenaViewport } from '../../components/SpatialArenaViewport';

type ArtexTab = 'breakers' | 'graph' | 'lessons' | 'gaps' | 'dreamer' | 'spatial' | 'opencode';

const NODE_COLUMNS: ArtexNodeKind[] = ['goal', 'intent', 'fact', 'finding', 'hint'];
const NODE_COLOR: Record<ArtexNodeKind, string> = {
  goal: '#2563eb',
  intent: '#7c3aed',
  fact: '#0d9488',
  finding: '#d97706',
  hint: '#64748b',
};

const EMPTY_GRAPH: ArtexExplorationGraph = {
  nodes: [],
  edges: [],
  node_count: 0,
  edge_count: 0,
  counts_by_kind: {},
};

function breakerTone(status: string): BadgeTone {
  if (status === 'open') return 'danger';
  if (status === 'degraded') return 'warning';
  if (status === 'healthy') return 'success';
  return 'neutral';
}

function lessonTone(status: ArtexRsiLesson['status']): BadgeTone {
  if (status === 'adopted') return 'success';
  if (status === 'rejected') return 'danger';
  return 'warning';
}

function severityTone(severity: ArtexSkillGap['severity']): BadgeTone {
  if (severity === 'high') return 'danger';
  if (severity === 'medium') return 'warning';
  return 'info';
}

function formatCooldown(seconds: number): string {
  if (seconds <= 0) return '0s';
  if (seconds >= 60) {
    const mins = Math.floor(seconds / 60);
    const rem = Math.round(seconds % 60);
    return rem > 0 ? `${mins}m ${rem}s` : `${mins}m`;
  }
  return `${Math.round(seconds)}s`;
}

export const ArtexView: React.FC = () => {
  const toast = useToast();
  const [tab, setTab] = useState<ArtexTab>('breakers');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [overview, setOverview] = useState<ArtexOverview | null>(null);
  const [diagnostics, setDiagnostics] = useState<ArtexDiagnostics | null>(null);
  const [pulse, setPulse] = useState<ArtexPulse | null>(null);
  const [autoRefresh, setAutoRefresh] = useState(false);
  const [costs, setCosts] = useState<RawCosts | null>(null);
  const [probeResult, setProbeResult] = useState<ArtexNimProbeResult | null>(null);
  const [probing, setProbing] = useState(false);
  const importInputRef = useRef<HTMLInputElement | null>(null);
  const [llmHealth, setLlmHealth] = useState<ArtexLlmHealthSnapshot | null>(null);
  const [graph, setGraph] = useState<ArtexExplorationGraph>(EMPTY_GRAPH);
  const [lessons, setLessons] = useState<ArtexRsiLesson[]>([]);
  const [gaps, setGaps] = useState<ArtexSkillGap[]>([]);
  const [autoGapCount, setAutoGapCount] = useState(0);
  const [candidates, setCandidates] = useState<ArtexDreamerCandidate[]>([]);

  // Node & Edge form state
  const [nodeKind, setNodeKind] = useState<ArtexNodeKind>('goal');
  const [nodeTitle, setNodeTitle] = useState('');
  const [nodeDetail, setNodeDetail] = useState('');
  const [edgeFrom, setEdgeFrom] = useState('');
  const [edgeTo, setEdgeTo] = useState('');
  const [edgeKind, setEdgeKind] = useState<ArtexEdgeKind>('spawns');

  // Lesson form state
  const [lessonCue, setLessonCue] = useState('');
  const [lessonAction, setLessonAction] = useState('');
  const [lessonEvidence, setLessonEvidence] = useState('');

  // Skill gap form state
  const [gapTool, setGapTool] = useState('');
  const [gapSymptom, setGapSymptom] = useState('');
  const [gapSeverity, setGapSeverity] = useState<ArtexSkillGap['severity']>('medium');
  const [gapEvidence, setGapEvidence] = useState('');

  // Dreamer candidate form state
  const [candFact, setCandFact] = useState('');
  const [candQuote, setCandQuote] = useState('');
  const [candTopic, setCandTopic] = useState('runtime');

  const refresh = useCallback(async () => {
    if (typeof api.getArtexOverview !== 'function') {
      setError('ARTEX backend endpoints are unavailable in this session.');
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const [ov, health, exp, lsn, gp, dr] = await Promise.all([
        api.getArtexOverview(),
        api.getArtexLlmHealth(),
        api.getArtexExploration(),
        api.getArtexLessons(),
        api.getArtexSkillGaps(),
        api.getArtexDreamerCandidates(),
      ]);
      setOverview(ov);
      setLlmHealth(health);
      setGraph(exp);
      setLessons(lsn.lessons);
      setGaps(gp.skill_gaps);
      setAutoGapCount(gp.auto_surfaced_count);
      setCandidates(dr.candidates);
      if (typeof api.getArtexDiagnostics === 'function') {
        api
          .getArtexDiagnostics()
          .then((diag) => setDiagnostics(diag))
          .catch(() => setDiagnostics(null));
      }
      if (typeof api.getArtexPulse === 'function') {
        api
          .getArtexPulse()
          .then((snap) => setPulse(snap))
          .catch(() => setPulse(null));
      }
      if (typeof api.getCosts === 'function') {
        api
          .getCosts()
          .then((summary) => setCosts(summary))
          .catch(() => setCosts(null));
      }
      if (exp.nodes.length >= 2) {
        setEdgeFrom((prev) => prev || exp.nodes[0].id);
        setEdgeTo((prev) => prev || exp.nodes[1].id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load ARTEX Lab state');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    if (!autoRefresh) return undefined;
    const id = window.setInterval(() => {
      void refresh();
    }, 15000);
    return () => window.clearInterval(id);
  }, [autoRefresh, refresh]);

  const handleExportAllHistory = async () => {
    if (typeof api.exportHistoryBundle !== 'function') return;
    try {
      const bundle = await api.exportHistoryBundle();
      const stamp = new Date().toISOString().slice(0, 10);
      downloadTextFile(
        `nexus-history-bundle-${stamp}.json`,
        JSON.stringify(bundle, null, 2),
        'application/json',
      );
      toast(`Exported ${bundle.session_count} conversation(s)`, 'success');
    } catch (err) {
      toast(err instanceof Error ? err.message : 'History export failed', 'error');
    }
  };

  const handleResetBreaker = async (modelId: string) => {
    try {
      const res = await api.resetArtexLlmBreaker(modelId);
      setLlmHealth(res.snapshot);
      toast(`Reset breaker for ${modelId}`, 'success');
      void refresh();
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Failed to reset breaker', 'error');
    }
  };

  const handleResetAllBreakers = async () => {
    try {
      const res = await api.resetAllArtexLlmBreakers();
      setLlmHealth(res.snapshot);
      toast('All LLM circuit breakers reset', 'success');
      void refresh();
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Failed to reset breakers', 'error');
    }
  };

  const handleAddNode = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!nodeTitle.trim()) return;
    try {
      await api.createArtexExplorationNode({
        kind: nodeKind,
        title: nodeTitle.trim(),
        detail: nodeDetail.trim(),
      });
      setNodeTitle('');
      setNodeDetail('');
      toast('Exploration node added', 'success');
      await refresh();
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Could not add node', 'error');
    }
  };

  const handleAddEdge = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!edgeFrom || !edgeTo || edgeFrom === edgeTo) {
      toast('Select two distinct nodes to connect', 'error');
      return;
    }
    try {
      await api.createArtexExplorationEdge({
        from_id: edgeFrom,
        to_id: edgeTo,
        kind: edgeKind,
      });
      toast('Lineage edge added', 'success');
      await refresh();
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Could not add edge', 'error');
    }
  };

  const handleAddLesson = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!lessonCue.trim() || !lessonAction.trim() || !lessonEvidence.trim()) {
      toast('Cue, action, and evidence are all required', 'error');
      return;
    }
    try {
      await api.createArtexLesson({
        cue: lessonCue.trim(),
        action: lessonAction.trim(),
        evidence: lessonEvidence.trim(),
      });
      setLessonCue('');
      setLessonAction('');
      setLessonEvidence('');
      toast('Candidate RSI lesson submitted', 'success');
      await refresh();
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Could not create lesson', 'error');
    }
  };

  const handleLessonDecision = async (
    lessonId: string,
    status: 'adopted' | 'rejected',
  ) => {
    try {
      await api.updateArtexLessonStatus(lessonId, status, `Reviewed via ARTEX Lab (${status})`);
      toast(`Lesson ${status}`, 'success');
      await refresh();
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Failed to update lesson', 'error');
    }
  };

  const handleAddGap = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!gapTool.trim() || !gapSymptom.trim()) return;
    try {
      await api.createArtexSkillGap({
        tool_name: gapTool.trim(),
        symptom: gapSymptom.trim(),
        evidence: gapEvidence.trim(),
        severity: gapSeverity,
      });
      setGapTool('');
      setGapSymptom('');
      setGapEvidence('');
      toast('Skill gap recorded', 'success');
      await refresh();
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Failed to record skill gap', 'error');
    }
  };

  const handleGapStatus = async (gapId: string, status: ArtexSkillGap['status']) => {
    try {
      await api.updateArtexSkillGapStatus(gapId, status);
      toast(`Skill gap marked ${status}`, 'success');
      await refresh();
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Failed to update skill gap', 'error');
    }
  };

  const handleProbeNim = async () => {
    if (typeof api.probeArtexNim !== 'function') return;
    setProbing(true);
    try {
      const res = await api.probeArtexNim();
      setProbeResult(res);
      toast(
        res.connected
          ? `NIM connected (${Math.round(res.latency_ms)} ms)`
          : `NIM probe: ${res.status}`,
        res.connected ? 'success' : 'error',
      );
    } catch (err) {
      toast(err instanceof Error ? err.message : 'NIM probe failed', 'error');
    } finally {
      setProbing(false);
    }
  };

  const handleExportBundle = async () => {
    if (typeof api.exportArtexBundle !== 'function') return;
    try {
      const bundle = await api.exportArtexBundle();
      downloadTextFile(
        `artex-knowledge-bundle-${new Date().toISOString().slice(0, 10)}.json`,
        JSON.stringify(bundle, null, 2),
        'application/json;charset=utf-8',
      );
      toast('ARTEX knowledge bundle exported', 'success');
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Export failed', 'error');
    }
  };

  const handleImportFile = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file || typeof api.importArtexBundle !== 'function') return;
    try {
      const parsed = JSON.parse(await file.text()) as ArtexKnowledgeBundle;
      const res = await api.importArtexBundle(parsed);
      toast(`Imported ${res.total_imported} item(s)`, 'success');
      await refresh();
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Invalid bundle JSON', 'error');
    }
  };

  const handleDeleteLesson = async (lessonId: string) => {
    if (typeof api.deleteArtexLesson !== 'function') return;
    try {
      await api.deleteArtexLesson(lessonId);
      toast('Lesson deleted', 'info');
      await refresh();
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Could not delete lesson', 'error');
    }
  };

  const handleDeleteGap = async (gapId: string) => {
    if (typeof api.deleteArtexSkillGap !== 'function') return;
    try {
      await api.deleteArtexSkillGap(gapId);
      toast('Skill gap deleted', 'info');
      await refresh();
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Could not delete skill gap', 'error');
    }
  };

  const handleAddCandidate = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!candFact.trim() || !candQuote.trim()) {
      toast('Fact and at least one verbatim quote are required', 'error');
      return;
    }
    try {
      await api.createArtexDreamerCandidate({
        fact: candFact.trim(),
        verbatim_quotes: [candQuote.trim()],
        topic: candTopic.trim() || 'general',
      });
      setCandFact('');
      setCandQuote('');
      toast('Dreamer candidate saved', 'success');
      await refresh();
    } catch (err) {
      toast(err instanceof Error ? err.message : 'Could not save candidate', 'error');
    }
  };

  const graphLayout = useMemo(() => {
    const colW = 148;
    const positions = new Map<string, { x: number; y: number }>();
    const counts = new Map<ArtexNodeKind, number>();
    for (const node of graph.nodes) {
      const colIdx = Math.max(0, NODE_COLUMNS.indexOf(node.kind));
      const rowIdx = counts.get(node.kind) ?? 0;
      counts.set(node.kind, rowIdx + 1);
      positions.set(node.id, {
        x: 78 + colIdx * colW,
        y: 52 + rowIdx * 66,
      });
    }
    const maxRows = Math.max(1, ...Array.from(counts.values()));
    return { positions, height: Math.max(240, maxRows * 66 + 60) };
  }, [graph.nodes]);

  const maxCooldown = Math.max(
    ...(llmHealth?.backoff_ladder_s ?? [1800]),
    60,
  );

  return (
    <div className="aw-view">
      <ViewHeader
        eyebrow="ARTEX Port"
        title="ARTEX Lab"
        description="Circuit-breaker LLM rotation pool, dual-graph exploration lineage, evidence-gated RSI lessons, live skill gaps, and verbatim Dreamer facts."
        actions={
          <>
            <input
              ref={importInputRef}
              type="file"
              accept="application/json"
              className="aw-visually-hidden"
              tabIndex={-1}
              aria-hidden="true"
              onChange={(e) => void handleImportFile(e)}
            />
            {typeof api.probeArtexNim === 'function' ? (
              <Button variant="secondary" icon={Zap} onClick={() => void handleProbeNim()}>
                {probing ? 'Probing…' : 'Probe NIM'}
              </Button>
            ) : null}
            {typeof api.exportArtexBundle === 'function' ? (
              <Button variant="secondary" icon={Download} onClick={() => void handleExportBundle()}>
                Export bundle
              </Button>
            ) : null}
            {typeof api.importArtexBundle === 'function' ? (
              <Button
                variant="secondary"
                icon={Upload}
                onClick={() => importInputRef.current?.click()}
              >
                Import
              </Button>
            ) : null}
            {typeof api.exportHistoryBundle === 'function' ? (
              <Button
                variant="secondary"
                icon={Download}
                onClick={() => void handleExportAllHistory()}
              >
                Export history
              </Button>
            ) : null}
            <Button
              variant={autoRefresh ? 'primary' : 'secondary'}
              icon={Activity}
              aria-pressed={autoRefresh}
              onClick={() => setAutoRefresh((prev) => !prev)}
            >
              {autoRefresh ? 'Live 15s' : 'Auto-refresh'}
            </Button>
            <Button variant="secondary" icon={RefreshCw} onClick={() => void refresh()}>
              {loading ? 'Refreshing…' : 'Refresh'}
            </Button>
            {tab === 'breakers' ? (
              <Button variant="danger" icon={RotateCcw} onClick={() => void handleResetAllBreakers()}>
                Reset all breakers
              </Button>
            ) : null}
          </>
        }
      />

      {error ? (
        <div className="aw-card aw-artex-card" role="alert">
          <p className="aw-artex-evidence">{error}</p>
        </div>
      ) : null}

      <div className="aw-stats-row">
        <StatCard
          label="Open Breakers"
          value={overview?.llm_health.open_count ?? llmHealth?.open_count ?? 0}
          hint={`${overview?.llm_health.total_models ?? llmHealth?.total_models ?? 0} models tracked`}
          icon={ShieldAlert}
          deltaTone={(overview?.llm_health.open_count ?? 0) > 0 ? 'down' : 'up'}
        />
        <StatCard
          label="Graph Nodes"
          value={overview?.node_count ?? graph.node_count}
          hint={`${overview?.edge_count ?? graph.edge_count} lineage edges`}
          icon={GitBranch}
        />
        <StatCard
          label="RSI Lessons"
          value={overview?.lesson_counts.total ?? lessons.length}
          hint={`${overview?.lesson_counts.candidate ?? 0} awaiting review`}
          icon={Lightbulb}
        />
        <StatCard
          label="Skill Gaps"
          value={(overview?.skill_gap_counts.open ?? 0) + (overview?.auto_skill_gap_count ?? autoGapCount)}
          hint={`${autoGapCount} auto-surfaced`}
          icon={Wrench}
        />
        <StatCard
          label="Dreamer Facts"
          value={overview?.dreamer_candidate_count ?? candidates.length}
          hint="Verbatim evidence gated"
          icon={Sparkles}
        />
      </div>

      {diagnostics ? (
        <div className="aw-diag-grid" aria-label="Live backend diagnostics">
          <div className="aw-diag-card">
            <strong>NIM Resilience</strong>
            <span>{diagnostics.nim.model ?? 'not configured'}</span>
            <span>
              fallback={diagnostics.nim.auto_fallback ? 'on' : 'off'} · timeout=
              {diagnostics.nim.timeout_s}s · retries={diagnostics.nim.max_retries} +{' '}
              {diagnostics.nim.connection_retries} socket
            </span>
          </div>
          <div className="aw-diag-card">
            <strong>STT Pipeline</strong>
            <span>
              {diagnostics.stt.backend} ({diagnostics.stt.model})
            </span>
            <span>
              {diagnostics.stt.ready ? 'server-side ready' : 'browser Web Speech only'} · max{' '}
              {diagnostics.stt.max_upload_mb} MB
            </span>
          </div>
          <div className="aw-diag-card">
            <strong>Tool Execution</strong>
            <span>
              {Math.round(diagnostics.tools.success_rate * 100)}% success (
              {diagnostics.tools.total} calls)
            </span>
            <span>
              avg {Math.round(diagnostics.tools.avg_duration_ms)} ms ·{' '}
              {diagnostics.tools.failed} failed
            </span>
          </div>
          {probeResult ? (
            <div className="aw-diag-card">
              <strong>Live NIM Probe</strong>
              <span>
                {probeResult.connected ? 'connected' : probeResult.status} ·{' '}
                {Math.round(probeResult.latency_ms)} ms
              </span>
              <span>{probeResult.message || probeResult.base_url || 'ok'}</span>
            </div>
          ) : null}
          {costs ? (
            <div className="aw-diag-card">
              <strong>Token Usage & Cost</strong>
              <span>
                {costs.total_tokens.toLocaleString()} tokens ({costs.requests} req)
              </span>
              <span>
                ${costs.cost_usd.toFixed(4)} USD · {costs.unpriced_requests ?? 0} unpriced
              </span>
            </div>
          ) : null}
        </div>
      ) : null}

      {pulse ? (
        <section className="aw-pulse-panel" aria-label="System pulse">
          <div className="aw-pulse-head">
            <strong>System Pulse</strong>
            <span>
              uptime{' '}
              {pulse.uptime_s >= 3600
                ? `${Math.floor(pulse.uptime_s / 3600)}h ${Math.floor((pulse.uptime_s % 3600) / 60)}m`
                : pulse.uptime_s >= 60
                  ? `${Math.floor(pulse.uptime_s / 60)}m ${Math.round(pulse.uptime_s % 60)}s`
                  : `${Math.round(pulse.uptime_s)}s`}{' '}
              · Python {pulse.python_version}
            </span>
          </div>
          <div className="aw-pulse-grid">
            <div className="aw-pulse-metric">
              <div className="aw-pulse-metric-top">
                <span>Tool Success Rate</span>
                <strong>{Math.round(pulse.tools.success_rate * 100)}%</strong>
              </div>
              <div className="aw-pulse-bar" role="progressbar" aria-valuenow={Math.round(pulse.tools.success_rate * 100)} aria-valuemin={0} aria-valuemax={100}>
                <i style={{ width: `${Math.min(100, Math.max(0, Math.round(pulse.tools.success_rate * 100)))}%` }} />
              </div>
              <small>
                {pulse.tools.succeeded} ok · {pulse.tools.failed} failed · avg{' '}
                {Math.round(pulse.tools.avg_duration_ms)} ms
              </small>
            </div>
            <div className="aw-pulse-metric">
              <div className="aw-pulse-metric-top">
                <span>Durable History</span>
                <strong>
                  {pulse.history.session_count} chat{pulse.history.session_count === 1 ? '' : 's'}
                </strong>
              </div>
              <small>
                {pulse.history.message_count} messages ·{' '}
                {pulse.history.storage_bytes > 0
                  ? `${Math.max(1, Math.round(pulse.history.storage_bytes / 1024))} KB on disk`
                  : pulse.history.persistent
                    ? 'file-backed (empty)'
                    : 'in-memory'}
              </small>
            </div>
            <div className="aw-pulse-metric">
              <div className="aw-pulse-metric-top">
                <span>Breaker Pool</span>
                <strong>
                  {pulse.breakers.healthy_count}/{pulse.breakers.total_models} healthy
                </strong>
              </div>
              <small>
                {pulse.breakers.open_count} open · {pulse.breakers.degraded_count} degraded · STT{' '}
                {pulse.stt.backend}
              </small>
            </div>
          </div>
          {Object.keys(pulse.costs.by_model ?? {}).length > 0 ? (
            <div className="aw-pulse-models" aria-label="Token usage by model">
              {(() => {
                const entries = Object.entries(pulse.costs.by_model)
                  .sort((a, b) => b[1].total_tokens - a[1].total_tokens)
                  .slice(0, 5);
                const maxTok = Math.max(1, ...entries.map(([, val]) => val.total_tokens));
                return entries.map(([model, val]) => (
                  <div key={model} className="aw-pulse-model-row">
                    <span className="aw-pulse-model-name">{model}</span>
                    <div className="aw-pulse-bar is-model">
                      <i style={{ width: `${Math.max(4, Math.round((val.total_tokens / maxTok) * 100))}%` }} />
                    </div>
                    <span className="aw-pulse-model-val">
                      {val.total_tokens.toLocaleString()} tok
                    </span>
                  </div>
                ));
              })()}
            </div>
          ) : null}
        </section>
      ) : null}

      <div className="aw-artex-tabs" role="tablist" aria-label="ARTEX Lab sections">
        {(
          [
            { id: 'breakers', label: 'LLM Breakers', icon: BrainCircuit },
            { id: 'graph', label: 'Exploration Graph', icon: GitBranch },
            { id: 'lessons', label: 'RSI Lessons', icon: Lightbulb },
            { id: 'gaps', label: 'Skill Gaps', icon: Wrench },
            { id: 'dreamer', label: 'Dreamer Candidates', icon: Activity },
            { id: 'spatial', label: 'Spatial Arena', icon: Zap },
            { id: 'opencode', label: 'OpenCode+', icon: ShieldAlert },
          ] as Array<{ id: ArtexTab; label: string; icon: React.FC<{ size?: number }> }>
        ).map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            className={`aw-artex-tab${tab === id ? ' is-active' : ''}`}
            onClick={() => setTab(id)}
          >
            <Icon size={14} />
            <span>{label}</span>
          </button>
        ))}
      </div>

      {tab === 'breakers' ? (
        llmHealth && llmHealth.models.length > 0 ? (
          <div className="aw-artex-grid">
            {llmHealth.models.map((entry) => {
              const pct = entry.is_open
                ? Math.min(100, Math.round((entry.remaining_cooldown_s / maxCooldown) * 100))
                : entry.status === 'healthy'
                  ? 100
                  : 0;
              return (
                <article key={entry.model_id} className="aw-card aw-artex-card">
                  <div className="aw-artex-card-head">
                    <h3>{entry.model_id}</h3>
                    <Badge tone={breakerTone(entry.status)} dot>
                      {entry.status}
                    </Badge>
                  </div>
                  <div className="aw-artex-meta">
                    <span>Trips: {entry.trip_count}</span>
                    <span>Consecutive fails: {entry.consecutive_failures}</span>
                    <span>Cooldown: {formatCooldown(entry.remaining_cooldown_s)}</span>
                    {entry.hard_tripped ? <Badge tone="danger">hard trip</Badge> : null}
                  </div>
                  <div className={`aw-artex-bar${entry.is_open ? '' : ' is-healthy'}`}>
                    <span style={{ width: `${pct}%` }} />
                  </div>
                  {entry.last_error ? (
                    <p className="aw-artex-evidence">{entry.last_error}</p>
                  ) : null}
                  <div className="aw-artex-meta">
                    <span>
                      Req {entry.total_requests} · OK {entry.total_successes} · Fail{' '}
                      {entry.total_failures}
                    </span>
                  </div>
                  <Button
                    variant="secondary"
                    size="sm"
                    icon={RotateCcw}
                    onClick={() => void handleResetBreaker(entry.model_id)}
                  >
                    Reset breaker
                  </Button>
                </article>
              );
            })}
          </div>
        ) : (
          <EmptyBlock
            icon={BrainCircuit}
            title="No LLM breaker telemetry yet"
            body="Models appear here automatically as NVIDIA NIM requests execute."
          />
        )
      ) : null}

      {tab === 'graph' ? (
        <div className="aw-stack">
          <form className="aw-card aw-artex-card" onSubmit={(e) => void handleAddNode(e)}>
            <h3>Add Exploration Node</h3>
            <div className="aw-artex-form-grid">
              <label className="aw-field">
                <span className="aw-field-label">Kind</span>
                <select
                  value={nodeKind}
                  onChange={(e) => setNodeKind(e.target.value as ArtexNodeKind)}
                >
                  {NODE_COLUMNS.map((k) => (
                    <option key={k} value={k}>
                      {k}
                    </option>
                  ))}
                </select>
              </label>
              <label className="aw-field">
                <span className="aw-field-label">Title</span>
                <input
                  value={nodeTitle}
                  onChange={(e) => setNodeTitle(e.target.value)}
                  placeholder="Verify breaker recovery under 429"
                />
              </label>
              <label className="aw-field">
                <span className="aw-field-label">Detail</span>
                <input
                  value={nodeDetail}
                  onChange={(e) => setNodeDetail(e.target.value)}
                  placeholder="Optional evidence or context"
                />
              </label>
            </div>
            <div>
              <Button variant="primary" size="sm" icon={Plus} type="submit">
                Add node
              </Button>
            </div>
          </form>

          {graph.nodes.length >= 2 ? (
            <form className="aw-card aw-artex-card" onSubmit={(e) => void handleAddEdge(e)}>
              <h3>Connect Lineage Edge</h3>
              <div className="aw-artex-form-grid">
                <label className="aw-field">
                  <span className="aw-field-label">From</span>
                  <select value={edgeFrom} onChange={(e) => setEdgeFrom(e.target.value)}>
                    {graph.nodes.map((n) => (
                      <option key={n.id} value={n.id}>
                        [{n.kind}] {n.title}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="aw-field">
                  <span className="aw-field-label">Relation</span>
                  <select
                    value={edgeKind}
                    onChange={(e) => setEdgeKind(e.target.value as ArtexEdgeKind)}
                  >
                    <option value="spawns">spawns</option>
                    <option value="derived_from">derived_from</option>
                    <option value="yields">yields</option>
                    <option value="proves">proves</option>
                  </select>
                </label>
                <label className="aw-field">
                  <span className="aw-field-label">To</span>
                  <select value={edgeTo} onChange={(e) => setEdgeTo(e.target.value)}>
                    {graph.nodes.map((n) => (
                      <option key={n.id} value={n.id}>
                        [{n.kind}] {n.title}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <div>
                <Button variant="secondary" size="sm" icon={GitBranch} type="submit">
                  Connect edge
                </Button>
              </div>
            </form>
          ) : null}

          {graph.nodes.length > 0 ? (
            <div className="aw-artex-graph-wrap">
              <svg
                className="aw-artex-graph-svg"
                viewBox={`0 0 760 ${graphLayout.height}`}
                role="img"
                aria-label="Exploration lineage graph"
              >
                <defs>
                  <marker
                    id="artex-arrow"
                    markerWidth="8"
                    markerHeight="8"
                    refX="7"
                    refY="3"
                    orient="auto"
                  >
                    <path d="M0,0 L0,6 L7,3 z" fill="currentColor" opacity="0.55" />
                  </marker>
                </defs>
                {NODE_COLUMNS.map((kind, i) => (
                  <text
                    key={kind}
                    x={78 + i * 148}
                    y={20}
                    textAnchor="middle"
                    fontSize="11"
                    fontWeight="700"
                    fill={NODE_COLOR[kind]}
                  >
                    {kind.toUpperCase()}
                  </text>
                ))}
                {graph.edges.map((edge) => {
                  const a = graphLayout.positions.get(edge.from_id);
                  const b = graphLayout.positions.get(edge.to_id);
                  if (!a || !b) return null;
                  return (
                    <g key={edge.id}>
                      <line
                        x1={a.x + 56}
                        y1={a.y}
                        x2={b.x - 58}
                        y2={b.y}
                        stroke="currentColor"
                        strokeOpacity="0.4"
                        strokeWidth="1.5"
                        markerEnd="url(#artex-arrow)"
                      />
                    </g>
                  );
                })}
                {graph.nodes.map((node) => {
                  const pos = graphLayout.positions.get(node.id);
                  if (!pos) return null;
                  return (
                    <g key={node.id} transform={`translate(${pos.x - 58}, ${pos.y - 20})`}>
                      <rect
                        width="116"
                        height="40"
                        rx="8"
                        fill="var(--aw-surface)"
                        stroke={NODE_COLOR[node.kind]}
                        strokeWidth="1.8"
                      />
                      <text
                        x="58"
                        y="24"
                        textAnchor="middle"
                        fontSize="11"
                        fontWeight="600"
                        fill="var(--aw-ink)"
                      >
                        {node.title.length > 16 ? `${node.title.slice(0, 15)}…` : node.title}
                      </text>
                    </g>
                  );
                })}
              </svg>
            </div>
          ) : (
            <EmptyBlock
              icon={GitBranch}
              title="No exploration lineage recorded"
              body="Add goal, intent, fact, finding, or hint nodes to map verified discovery chains."
            />
          )}
        </div>
      ) : null}

      {tab === 'lessons' ? (
        <div className="aw-stack">
          <form className="aw-card aw-artex-card" onSubmit={(e) => void handleAddLesson(e)}>
            <h3>Submit Evidence-Gated RSI Lesson</h3>
            <div className="aw-artex-form-grid">
              <label className="aw-field">
                <span className="aw-field-label">Cue</span>
                <input
                  value={lessonCue}
                  onChange={(e) => setLessonCue(e.target.value)}
                  placeholder="When tool fails with plan_gate"
                />
              </label>
              <label className="aw-field">
                <span className="aw-field-label">Action</span>
                <input
                  value={lessonAction}
                  onChange={(e) => setLessonAction(e.target.value)}
                  placeholder="Begin bounded plan before writing"
                />
              </label>
              <label className="aw-field">
                <span className="aw-field-label">Evidence</span>
                <input
                  value={lessonEvidence}
                  onChange={(e) => setLessonEvidence(e.target.value)}
                  placeholder="Observed error trace or verified run ID"
                />
              </label>
            </div>
            <div>
              <Button variant="primary" size="sm" icon={Plus} type="submit">
                Submit as candidate
              </Button>
            </div>
          </form>

          {lessons.length > 0 ? (
            <div className="aw-artex-grid">
              {lessons.map((lesson) => (
                <article key={lesson.id} className="aw-card aw-artex-card">
                  <div className="aw-artex-card-head">
                    <h3>{lesson.cue}</h3>
                    <Badge tone={lessonTone(lesson.status)}>{lesson.status}</Badge>
                  </div>
                  <p className="aw-artex-meta">
                    <strong>Action:</strong> {lesson.action}
                  </p>
                  <blockquote className="aw-artex-evidence">{lesson.evidence}</blockquote>
                  {lesson.decided_by ? (
                    <div className="aw-artex-meta">
                      <span>Reviewed by {lesson.decided_by}</span>
                    </div>
                  ) : null}
                  <div className="aw-artex-meta">
                    {lesson.status === 'candidate' ? (
                      <>
                        <Button
                          variant="primary"
                          size="sm"
                          onClick={() => void handleLessonDecision(lesson.id, 'adopted')}
                        >
                          Adopt
                        </Button>
                        <Button
                          variant="danger"
                          size="sm"
                          onClick={() => void handleLessonDecision(lesson.id, 'rejected')}
                        >
                          Reject
                        </Button>
                      </>
                    ) : null}
                    {typeof api.deleteArtexLesson === 'function' ? (
                      <Button
                        variant="ghost"
                        size="sm"
                        icon={Trash2}
                        onClick={() => void handleDeleteLesson(lesson.id)}
                      >
                        Delete
                      </Button>
                    ) : null}
                  </div>
                </article>
              ))}
            </div>
          ) : (
            <EmptyBlock
              icon={Lightbulb}
              title="No RSI lessons yet"
              body="Lessons enter strictly as candidates with cue, action, and evidence — never self-adopted."
            />
          )}
        </div>
      ) : null}

      {tab === 'gaps' ? (
        <div className="aw-stack">
          <form className="aw-card aw-artex-card" onSubmit={(e) => void handleAddGap(e)}>
            <h3>Record Skill Gap</h3>
            <div className="aw-artex-form-grid">
              <label className="aw-field">
                <span className="aw-field-label">Tool Name</span>
                <input
                  value={gapTool}
                  onChange={(e) => setGapTool(e.target.value)}
                  placeholder="write_file"
                />
              </label>
              <label className="aw-field">
                <span className="aw-field-label">Symptom</span>
                <input
                  value={gapSymptom}
                  onChange={(e) => setGapSymptom(e.target.value)}
                  placeholder="Repeated schema mismatch on target param"
                />
              </label>
              <label className="aw-field">
                <span className="aw-field-label">Severity</span>
                <select
                  value={gapSeverity}
                  onChange={(e) =>
                    setGapSeverity(e.target.value as ArtexSkillGap['severity'])
                  }
                >
                  <option value="low">low</option>
                  <option value="medium">medium</option>
                  <option value="high">high</option>
                </select>
              </label>
              <label className="aw-field">
                <span className="aw-field-label">Evidence</span>
                <input
                  value={gapEvidence}
                  onChange={(e) => setGapEvidence(e.target.value)}
                  placeholder="Optional log snippet"
                />
              </label>
            </div>
            <div>
              <Button variant="primary" size="sm" icon={Plus} type="submit">
                Record gap
              </Button>
            </div>
          </form>

          {gaps.length > 0 ? (
            <div className="aw-artex-grid">
              {gaps.map((gap) => (
                <article key={gap.id} className="aw-card aw-artex-card">
                  <div className="aw-artex-card-head">
                    <h3>{gap.tool_name}</h3>
                    <div className="aw-artex-meta">
                      <Badge tone={severityTone(gap.severity)}>{gap.severity}</Badge>
                      {gap.source === 'tool_executor' ? (
                        <Badge tone="info">auto</Badge>
                      ) : (
                        <Badge tone="outline">{gap.status}</Badge>
                      )}
                    </div>
                  </div>
                  <p className="aw-artex-meta">
                    {gap.symptom} · {gap.occurrences}×
                  </p>
                  {gap.evidence ? (
                    <blockquote className="aw-artex-evidence">{gap.evidence}</blockquote>
                  ) : null}
                  {gap.source !== 'tool_executor' ? (
                    <div className="aw-artex-meta">
                      {gap.status !== 'resolved' ? (
                        <Button
                          variant="secondary"
                          size="sm"
                          onClick={() =>
                            void handleGapStatus(
                              gap.id,
                              gap.status === 'open' ? 'planned' : 'resolved',
                            )
                          }
                        >
                          {gap.status === 'open' ? 'Mark planned' : 'Mark resolved'}
                        </Button>
                      ) : null}
                      {typeof api.deleteArtexSkillGap === 'function' ? (
                        <Button
                          variant="ghost"
                          size="sm"
                          icon={Trash2}
                          onClick={() => void handleDeleteGap(gap.id)}
                        >
                          Delete
                        </Button>
                      ) : null}
                    </div>
                  ) : null}
                </article>
              ))}
            </div>
          ) : (
            <EmptyBlock
              icon={Wrench}
              title="No skill gaps surfaced"
              body="Repeated tool failures auto-surface here alongside manually logged capability gaps."
            />
          )}
        </div>
      ) : null}

      {tab === 'dreamer' ? (
        <div className="aw-stack">
          <form className="aw-card aw-artex-card" onSubmit={(e) => void handleAddCandidate(e)}>
            <h3>Add Dreamer Candidate Fact</h3>
            <div className="aw-artex-form-grid">
              <label className="aw-field">
                <span className="aw-field-label">Fact</span>
                <input
                  value={candFact}
                  onChange={(e) => setCandFact(e.target.value)}
                  placeholder="Consolidated runtime truth"
                />
              </label>
              <label className="aw-field">
                <span className="aw-field-label">Verbatim Quote</span>
                <input
                  value={candQuote}
                  onChange={(e) => setCandQuote(e.target.value)}
                  placeholder="Exact excerpt supporting this fact"
                />
              </label>
              <label className="aw-field">
                <span className="aw-field-label">Topic</span>
                <input
                  value={candTopic}
                  onChange={(e) => setCandTopic(e.target.value)}
                  placeholder="runtime"
                />
              </label>
            </div>
            <div>
              <Button variant="primary" size="sm" icon={Plus} type="submit">
                Save candidate
              </Button>
            </div>
          </form>

          {candidates.length > 0 ? (
            <div className="aw-artex-grid">
              {candidates.map((cand) => (
                <article key={cand.id} className="aw-card aw-artex-card">
                  <div className="aw-artex-card-head">
                    <h3>{cand.fact}</h3>
                    <Badge tone="info">{cand.topic}</Badge>
                  </div>
                  <div className="aw-artex-meta">
                    <span>Confidence: {Math.round(cand.confidence * 100)}%</span>
                  </div>
                  {cand.verbatim_quotes.map((quote, idx) => (
                    <blockquote key={idx} className="aw-artex-evidence">
                      “{quote}”
                    </blockquote>
                  ))}
                </article>
              ))}
            </div>
          ) : (
            <EmptyBlock
              icon={Sparkles}
              title="No Dreamer candidate facts yet"
              body="Every candidate requires at least one verbatim quote grounding the fact."
            />
          )}
        </div>
      ) : null}

      {tab === 'spatial' ? (
        <div className="aw-artex-panel" role="tabpanel">
          <div className="aw-card aw-artex-card">
            <SpatialArenaViewport width={560} height={360} fpsCap={30} />
          </div>
        </div>
      ) : null}

      {tab === 'opencode' ? (
        <div className="aw-artex-panel" role="tabpanel">
          <OpenCodeInspector />
        </div>
      ) : null}
    </div>
  );
};
