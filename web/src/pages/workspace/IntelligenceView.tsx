/**
 * Formal Verification, Entropy & Architecture view for localhost:3000.
 *
 * Connects to:
 * - `GET  /api/dashboard/intelligence` (Z3 version, spectral entropy/Rényi-2, hexagonal audit, active plans)
 * - `POST /api/dashboard/intelligence/smt-verify` (interactive Z3 proof verifier)
 * - `GET  /api/dashboard/intelligence/plan-check` (plan-first gate preflight checker)
 */

import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ClipboardCheck,
  Loader2,
  Network,
  Play,
  RefreshCw,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import {
  api,
  type DashboardIntelligence,
  type PlanGateDiagnostic,
  type SmtVerifyReport,
} from '../../services/api';
import { formatNumber } from './workspaceData';
import {
  Badge,
  Button,
  EmptyBlock,
  StatCard,
  ViewHeader,
  copyText,
  useToast,
  type BadgeTone,
} from './ViewPrimitives';

interface IntelligenceApiSurface {
  getDashboardIntelligence?: (refresh?: boolean) => Promise<DashboardIntelligence>;
  verifySourceSmt?: (payload: { code?: string; path?: string }) => Promise<SmtVerifyReport>;
  checkPlanCoverage?: (path: string) => Promise<PlanGateDiagnostic>;
}

function intelApi(): IntelligenceApiSurface {
  return api as unknown as IntelligenceApiSurface;
}

function errorMessage(err: unknown, fallback: string): string {
  if (err && typeof err === 'object' && 'detail' in err) {
    const detail = (err as { detail?: unknown }).detail;
    if (typeof detail === 'string' && detail.trim()) return detail;
  }
  if (err instanceof Error && err.message) return err.message;
  return fallback;
}

function verdictTone(status: string): BadgeTone {
  const lower = status.toLowerCase();
  if (lower === 'proved') return 'success';
  if (lower === 'refuted') return 'danger';
  return 'warning';
}

const DEFAULT_SNIPPET = `import math

def safe_ratio(total, xs, i):
    n = len(xs)
    if n == 0 or not (0 <= i < n):
        return 0.0
    return math.sqrt(n) + total / n + xs[i]
`;

export const IntelligenceView: React.FC = () => {
  const toast = useToast();
  const [data, setData] = useState<DashboardIntelligence | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [liveAvailable, setLiveAvailable] = useState(true);

  const [smtCode, setSmtCode] = useState(DEFAULT_SNIPPET);
  const [smtPath, setSmtPath] = useState('');
  const [verifying, setVerifying] = useState(false);
  const [smtReport, setSmtReport] = useState<SmtVerifyReport | null>(null);

  const [planPath, setPlanPath] = useState('src/nexus/application/analysis/smt.py');
  const [checkingPlan, setCheckingPlan] = useState(false);
  const [planDiag, setPlanDiag] = useState<PlanGateDiagnostic | null>(null);

  const aliveRef = useRef(true);

  const load = useCallback(async (refresh = false) => {
    setLoading(true);
    setError(null);
    const surface = intelApi();
    if (typeof surface.getDashboardIntelligence !== 'function') {
      if (aliveRef.current) {
        setLiveAvailable(false);
        setLoading(false);
      }
      return;
    }
    try {
      const snapshot = await surface.getDashboardIntelligence(refresh);
      if (!aliveRef.current) return;
      setLiveAvailable(true);
      setData(snapshot ?? null);
    } catch (err) {
      if (!aliveRef.current) return;
      setError(errorMessage(err, 'Could not load intelligence diagnostics from the backend.'));
    } finally {
      if (aliveRef.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    aliveRef.current = true;
    void load(false);
    return () => {
      aliveRef.current = false;
    };
  }, [load]);

  const runSmt = useCallback(async () => {
    const surface = intelApi();
    if (typeof surface.verifySourceSmt !== 'function') {
      toast('SMT verification API is unavailable in this client.', 'error');
      return;
    }
    setVerifying(true);
    try {
      const payload = smtPath.trim()
        ? { path: smtPath.trim() }
        : { code: smtCode, path: '<snippet>' };
      const report = await surface.verifySourceSmt(payload);
      if (aliveRef.current) setSmtReport(report);
      toast(
        `Z3 checked ${report.findings.length} obligation(s): ${report.proved} proved, ${report.unproved} unknown.`,
        report.unproved > 0 ? 'info' : 'success',
      );
    } catch (err) {
      toast(errorMessage(err, 'Z3 verification failed.'), 'error');
    } finally {
      if (aliveRef.current) setVerifying(false);
    }
  }, [smtCode, smtPath, toast]);

  const runPlanCheck = useCallback(async () => {
    const target = planPath.trim();
    if (!target) return;
    const surface = intelApi();
    if (typeof surface.checkPlanCoverage !== 'function') {
      toast('Plan-gate check API is unavailable in this client.', 'error');
      return;
    }
    setCheckingPlan(true);
    try {
      const diag = await surface.checkPlanCoverage(target);
      if (aliveRef.current) setPlanDiag(diag);
      toast(diag.allowed ? 'Path is covered by an active plan.' : `Blocked: ${diag.status}`, diag.allowed ? 'success' : 'info');
    } catch (err) {
      toast(errorMessage(err, 'Plan coverage check failed.'), 'error');
    } finally {
      if (aliveRef.current) setCheckingPlan(false);
    }
  }, [planPath, toast]);

  const spectral = data?.spectral ?? null;
  const entanglement = spectral?.entanglement ?? null;
  const hex = data?.hexagonal ?? null;
  const z3 = data?.z3 ?? null;
  const plans = data?.plans ?? null;

  return (
    <div className="aw-view">
      <ViewHeader
        eyebrow="Verification & Architecture"
        title="Z3 & Entropy"
        description="Live Z3 SMT prover workbench, Schmidt/Rényi-2 spectral coupling entropy, hexagonal dependency boundary health, and plan-first gate preflight checker."
        actions={
          <Button
            variant="secondary"
            icon={loading ? Loader2 : RefreshCw}
            disabled={loading}
            onClick={() => void load(true)}
          >
            Rescan repo
          </Button>
        }
      />

      {error ? (
        <div className="aw-banner is-error" role="alert">
          <AlertTriangle size={16} aria-hidden="true" />
          <div>
            <strong>Diagnostics unavailable</strong>
            <span>{error}</span>
          </div>
          <Button variant="secondary" size="sm" onClick={() => void load(false)} disabled={loading}>
            Retry
          </Button>
        </div>
      ) : null}

      {!liveAvailable ? (
        <div className="aw-banner is-warning" role="status">
          <AlertTriangle size={16} aria-hidden="true" />
          <div>
            <strong>Intelligence API not connected</strong>
            <span>Start the FastAPI backend to run live Z3 proofs, entropy scans, and hexagonal checks.</span>
          </div>
        </div>
      ) : null}

      <div className="aw-stats-grid">
        <StatCard
          label="Z3 SMT prover"
          value={z3 ? (z3.available ? `v${z3.version ?? 'live'}` : 'Offline') : loading ? '...' : '-'}
          icon={ShieldCheck}
          hint={z3 ? `${z3.obligations.length} obligation classes` : 'div_by_zero, sqrt, log, bounds'}
        />
        <StatCard
          label="Spectral entropy"
          value={entanglement ? `${entanglement.spectral_entropy_bits.toFixed(2)} b` : loading ? '...' : '-'}
          icon={Sparkles}
          hint={
            entanglement
              ? `${entanglement.is_volume_law ? 'VOLUME-LAW' : 'area-law'} · trunc ${entanglement.truncation_error.toFixed(2)}`
              : 'Schmidt spectrum complexity'
          }
        />
        <StatCard
          label="Hexagonal boundaries"
          value={
            hex
              ? hex.domain_pure && hex.application_independent
                ? 'Clean'
                : 'Violated'
              : loading
                ? '...'
                : '-'
          }
          icon={Network}
          hint={
            hex
              ? `${hex.route_adapter_import_count} route adapter import(s)`
              : 'Domain purity & app independence'
          }
        />
        <StatCard
          label="Active plans"
          value={plans ? formatNumber(plans.active.length) : loading ? '...' : '-'}
          icon={ClipboardCheck}
          hint={
            plans
              ? `${plans.draft.length} draft · ${plans.done_count} completed`
              : 'Plan-first write gate'
          }
        />
      </div>

      <div className="aw-grid-2">
        <section className="aw-card">
          <div className="aw-card-head">
            <div>
              <h2 className="aw-card-title">Z3 SMT Verifier</h2>
              <p className="aw-card-desc">
                Checks division-by-zero, sqrt/log domain constraints, chained comparisons, local bindings, and guarded index bounds.
              </p>
            </div>
            <Badge tone={z3?.available ? 'success' : 'warning'} dot>
              {z3?.available ? 'Z3 Live' : 'Checking'}
            </Badge>
          </div>
          <div className="aw-form-grid aw-form-pad">
            <input
              className="aw-input aw-mono"
              value={smtPath}
              onChange={(e) => setSmtPath(e.target.value)}
              placeholder="Optional repo path (e.g. src/nexus/application/analysis/spectral.py)"
              aria-label="Repository Python file path for SMT verification"
            />
            <textarea
              className="aw-textarea aw-mono"
              rows={7}
              value={smtCode}
              onChange={(e) => setSmtCode(e.target.value)}
              aria-label="Python source snippet for Z3 verification"
              disabled={smtPath.trim().length > 0}
            />
            <div className="aw-card-actions">
              <Button
                variant="primary"
                icon={verifying ? Loader2 : Play}
                disabled={verifying}
                onClick={() => void runSmt()}
              >
                {verifying ? 'Proving...' : 'Run Z3 Proof'}
              </Button>
              {smtReport ? (
                <Badge tone={smtReport.unproved === 0 ? 'success' : 'warning'}>
                  {smtReport.proved} proved · {smtReport.unproved} unknown ·{' '}
                  {(smtReport.obligation_entropy_bits ?? 0).toFixed(2)} b
                </Badge>
              ) : null}
            </div>
          </div>

          {smtReport ? (
            smtReport.findings.length > 0 ? (
              <div className="aw-table-wrap">
                <table className="aw-table">
                  <thead>
                    <tr>
                      <th>Kind</th>
                      <th>Verdict</th>
                      <th>Detail</th>
                      <th>Witness</th>
                    </tr>
                  </thead>
                  <tbody>
                    {smtReport.findings.map((f, idx) => (
                      <tr key={`${f.subject}-${f.kind}-${idx}`}>
                        <td className="aw-mono">{f.kind}</td>
                        <td>
                          <Badge tone={verdictTone(f.status)}>{f.status}</Badge>
                        </td>
                        <td>{f.detail}</td>
                        <td className="aw-mono">
                          {f.counterexample && Object.keys(f.counterexample).length > 0
                            ? Object.entries(f.counterexample)
                                .map(([k, v]) => `${k}=${v}`)
                                .join(', ')
                            : '-'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <EmptyBlock
                icon={CheckCircle2}
                title="No arithmetic/domain obligations found"
                body={`Scanned ${smtReport.functions.length} function(s) in ${smtReport.elapsed_ms.toFixed(1)} ms.`}
              />
            )
          ) : null}
        </section>

        <section className="aw-card">
          <div className="aw-card-head">
            <div>
              <h2 className="aw-card-title">Plan-First Gate Preflight</h2>
              <p className="aw-card-desc">
                Test whether a file path can be edited before invoking `write_file` or `edit_file`, preventing blocked-write failures.
              </p>
            </div>
            <Badge tone={planDiag ? (planDiag.allowed ? 'success' : 'warning') : 'neutral'}>
              {planDiag ? planDiag.status : 'Ready'}
            </Badge>
          </div>
          <div className="aw-form-grid aw-form-pad">
            <input
              className="aw-input aw-mono"
              value={planPath}
              onChange={(e) => setPlanPath(e.target.value)}
              placeholder="e.g. src/nexus/domain/entities/tool.py"
              aria-label="Target file path for plan-first gate check"
            />
            <div className="aw-card-actions">
              <Button
                variant="secondary"
                icon={checkingPlan ? Loader2 : ClipboardCheck}
                disabled={checkingPlan || !planPath.trim()}
                onClick={() => void runPlanCheck()}
              >
                {checkingPlan ? 'Checking...' : 'Check gate'}
              </Button>
              {planDiag?.suggested_command ? (
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={async () => {
                    const ok = await copyText(planDiag.suggested_command ?? '');
                    toast(ok ? 'Plan command copied' : 'Copy failed', ok ? 'success' : 'error');
                  }}
                >
                  Copy command
                </Button>
              ) : null}
            </div>
            {planDiag ? (
              <div className="aw-kv">
                <div className="aw-kv-row">
                  <span className="aw-kv-key">Result</span>
                  <span className="aw-kv-val">{planDiag.reason}</span>
                </div>
                {planDiag.suggested_fix ? (
                  <div className="aw-kv-row">
                    <span className="aw-kv-key">Fix</span>
                    <span className="aw-kv-val">{planDiag.suggested_fix}</span>
                  </div>
                ) : null}
                {planDiag.suggested_command ? (
                  <div className="aw-kv-row">
                    <span className="aw-kv-key">Command</span>
                    <code className="aw-endpoint">{planDiag.suggested_command}</code>
                  </div>
                ) : null}
              </div>
            ) : null}
          </div>
        </section>
      </div>

      <div className="aw-grid-2">
        <section className="aw-card">
          <div className="aw-card-head">
            <div>
              <h2 className="aw-card-title">Spectral Entropy &amp; Coupling</h2>
              <p className="aw-card-desc">
                {spectral?.summary ?? 'Measures Schmidt spectrum entropy, Rényi-2 collision entropy, and participation ratio across src/nexus.'}
              </p>
            </div>
            <Badge tone={entanglement?.is_volume_law ? 'warning' : 'success'} dot>
              {entanglement ? (entanglement.is_volume_law ? 'Volume-law' : 'Area-law') : 'Pending'}
            </Badge>
          </div>
          {entanglement ? (
            <>
              <div className="aw-kv">
                <div className="aw-kv-row">
                  <span className="aw-kv-key">S_SVD (Shannon)</span>
                  <span className="aw-kv-val">{entanglement.spectral_entropy_bits.toFixed(4)} bits</span>
                </div>
                <div className="aw-kv-row">
                  <span className="aw-kv-key">Rényi-2 entropy</span>
                  <span className="aw-kv-val">{(entanglement.renyi2_entropy_bits ?? 0).toFixed(4)} bits</span>
                </div>
                <div className="aw-kv-row">
                  <span className="aw-kv-key">Participation ratio</span>
                  <span className="aw-kv-val">{(entanglement.participation_ratio ?? 0).toFixed(3)}</span>
                </div>
                <div className="aw-kv-row">
                  <span className="aw-kv-key">Truncation error</span>
                  <span className="aw-kv-val">{entanglement.truncation_error.toFixed(4)}</span>
                </div>
                <div className="aw-kv-row">
                  <span className="aw-kv-key">Scanned</span>
                  <span className="aw-kv-val">
                    {spectral?.files_scanned ?? 0} files · {spectral?.dependencies ?? 0} edges
                  </span>
                </div>
              </div>
              {spectral && spectral.top_entities.length > 0 ? (
                <div className="aw-table-wrap">
                  <table className="aw-table">
                    <thead>
                      <tr>
                        <th>Top Coupled Entity</th>
                        <th className="aw-num">Weight</th>
                      </tr>
                    </thead>
                    <tbody>
                      {spectral.top_entities.map((row) => (
                        <tr key={row.entity}>
                          <td className="aw-mono">{row.entity}</td>
                          <td className="aw-num">{row.weight.toFixed(2)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : null}
            </>
          ) : null}
        </section>

        <section className="aw-card">
          <div className="aw-card-head">
            <div>
              <h2 className="aw-card-title">Hexagonal Architecture Audit</h2>
              <p className="aw-card-desc">
                Verifies pure-stdlib domain entities, infrastructure-free application layer, and tracks remaining route-to-adapter coupling.
              </p>
            </div>
            <Badge
              tone={hex && hex.domain_pure && hex.application_independent ? 'success' : 'danger'}
              dot
            >
              {hex ? (hex.domain_pure && hex.application_independent ? 'Compliant' : 'Needs fix') : 'Pending'}
            </Badge>
          </div>
          {hex ? (
            <div className="aw-kv">
              <div className="aw-kv-row">
                <span className="aw-kv-key">Domain purity</span>
                <span className="aw-kv-val">
                  {hex.domain_pure ? 'PASS (0 forbidden imports)' : `${hex.domain_violations.length} violation(s)`}
                </span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Application independence</span>
                <span className="aw-kv-val">
                  {hex.application_independent
                    ? 'PASS (0 forbidden imports)'
                    : `${hex.application_violations.length} violation(s)`}
                </span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Route adapter imports</span>
                <span className="aw-kv-val">{hex.route_adapter_import_count} tracked</span>
              </div>
            </div>
          ) : null}
          {hex && hex.route_adapter_imports.length > 0 ? (
            <div className="aw-table-wrap">
              <table className="aw-table">
                <thead>
                  <tr>
                    <th>Route</th>
                    <th className="aw-num">Line</th>
                    <th>Adapter Import</th>
                  </tr>
                </thead>
                <tbody>
                  {hex.route_adapter_imports.slice(0, 8).map((v, idx) => (
                    <tr key={`${v.file}-${v.line}-${idx}`}>
                      <td className="aw-mono">{v.file}</td>
                      <td className="aw-num">{v.line}</td>
                      <td className="aw-mono">{v.import}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </section>
      </div>
    </div>
  );
};
