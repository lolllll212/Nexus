import React, { useState } from 'react';
import { getApiKey } from '../services/api';

type InspectorTab = 'permission' | 'context' | 'patch';

interface PermissionResponse {
  effect: string;
  risk: string;
  reason: string;
  audit_trace: string[];
}

interface ContextResponse {
  total_tokens: number;
  free_tokens: number;
  utilization_pct: number;
  urgency: string;
  recommended_tier: string;
  buckets: Record<string, number>;
}

interface PatchResponse {
  file_count: number;
  total_additions: number;
  total_deletions: number;
  risk_warnings: string[];
}

async function postJson<T>(url: string, body: unknown): Promise<T> {
  const key = typeof getApiKey === 'function' ? getApiKey() : '';
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  if (key) {
    headers.Authorization = `Bearer ${key}`;
    headers['X-API-Key'] = key;
  }
  const resp = await fetch(url, {
    method: 'POST',
    headers,
    body: JSON.stringify(body),
  });
  if (!resp.ok) {
    throw new Error(`HTTP ${resp.status}`);
  }
  return (await resp.json()) as T;
}

export const OpenCodeInspector: React.FC = () => {
  const [subTab, setSubTab] = useState<InspectorTab>('permission');
  const [error, setError] = useState<string | null>(null);

  // Permission state
  const [permAction, setPermAction] = useState('edit');
  const [permResource, setPermResource] = useState('src/nexus/app.py');
  const [permResult, setPermResult] = useState<PermissionResponse | null>(null);

  // Context state
  const [ctxSample, setCtxSample] = useState('Read src/nexus/main.py and summarize architecture.');
  const [ctxWindow, setCtxWindow] = useState(131072);
  const [ctxResult, setCtxResult] = useState<ContextResponse | null>(null);

  // Patch state
  const [patchPath, setPatchPath] = useState('src/nexus/app.py');
  const [patchBefore, setPatchBefore] = useState('x = 1\n');
  const [patchAfter, setPatchAfter] = useState('x = 2\ny = 3\n');
  const [patchResult, setPatchResult] = useState<PatchResponse | null>(null);

  const runPermissionCheck = async () => {
    setError(null);
    try {
      const res = await postJson<PermissionResponse>('/api/kernel/opencode/permission/evaluate', {
        action: permAction,
        resource: permResource,
      });
      setPermResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Permission check failed');
    }
  };

  const runContextCheck = async () => {
    setError(null);
    try {
      const res = await postJson<ContextResponse>('/api/kernel/opencode/context/classify', {
        context_window: ctxWindow,
        messages: [{ role: 'user', content: ctxSample }],
      });
      setCtxResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Context classification failed');
    }
  };

  const runPatchCheck = async () => {
    setError(null);
    try {
      const res = await postJson<PatchResponse>('/api/kernel/opencode/patch/analyze', {
        file_path: patchPath,
        before: patchBefore,
        after: patchAfter,
      });
      setPatchResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Patch analysis failed');
    }
  };

  return (
    <section className="aw-card aw-artex-card" aria-label="OpenCode+ inspector">
      <div style={{ display: 'flex', gap: 6, marginBottom: 12, flexWrap: 'wrap' }}>
        {(['permission', 'context', 'patch'] as InspectorTab[]).map((id) => (
          <button
            key={id}
            type="button"
            aria-pressed={subTab === id}
            onClick={() => setSubTab(id)}
            style={{ fontSize: 12, padding: '4px 10px', borderRadius: 6 }}
          >
            {id === 'permission' ? 'Permission Policy' : id === 'context' ? 'Context Budget' : 'Patch Risk'}
          </button>
        ))}
      </div>

      {error ? (
        <p role="alert" style={{ color: '#f87171', fontSize: 12 }}>
          {error}
        </p>
      ) : null}

      {subTab === 'permission' ? (
        <div style={{ display: 'grid', gap: 8 }}>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <input
              aria-label="Permission action"
              value={permAction}
              onChange={(e) => setPermAction(e.target.value)}
              placeholder="action (e.g. edit, shell, read)"
            />
            <input
              aria-label="Permission resource"
              value={permResource}
              onChange={(e) => setPermResource(e.target.value)}
              placeholder="resource path or command"
              style={{ flex: 1, minWidth: 180 }}
            />
            <button type="button" onClick={() => void runPermissionCheck()}>
              Evaluate
            </button>
          </div>
          {permResult ? (
            <div data-testid="perm-result" style={{ fontSize: 12 }}>
              <strong>
                {permResult.effect.toUpperCase()} · risk={permResult.risk}
              </strong>
              <div>{permResult.reason}</div>
              {permResult.audit_trace.length > 0 ? (
                <ul>
                  {permResult.audit_trace.map((line, i) => (
                    <li key={i}>{line}</li>
                  ))}
                </ul>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}

      {subTab === 'context' ? (
        <div style={{ display: 'grid', gap: 8 }}>
          <textarea
            aria-label="Context sample text"
            rows={3}
            value={ctxSample}
            onChange={(e) => setCtxSample(e.target.value)}
          />
          <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <input
              aria-label="Context window tokens"
              type="number"
              value={ctxWindow}
              onChange={(e) => setCtxWindow(Number(e.target.value) || 131072)}
            />
            <button type="button" onClick={() => void runContextCheck()}>
              Classify
            </button>
          </div>
          {ctxResult ? (
            <div data-testid="ctx-result" style={{ fontSize: 12 }}>
              <strong>
                {ctxResult.total_tokens} tok ({ctxResult.utilization_pct}%) · urgency={ctxResult.urgency} ·{' '}
                {ctxResult.recommended_tier}
              </strong>
              <div>
                {Object.entries(ctxResult.buckets)
                  .map(([k, v]) => `${k}: ${v}`)
                  .join(' · ')}
              </div>
            </div>
          ) : null}
        </div>
      ) : null}

      {subTab === 'patch' ? (
        <div style={{ display: 'grid', gap: 8 }}>
          <input
            aria-label="Patch file path"
            value={patchPath}
            onChange={(e) => setPatchPath(e.target.value)}
            placeholder="src/nexus/app.py"
          />
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
            <textarea
              aria-label="Patch before"
              rows={3}
              value={patchBefore}
              onChange={(e) => setPatchBefore(e.target.value)}
            />
            <textarea
              aria-label="Patch after"
              rows={3}
              value={patchAfter}
              onChange={(e) => setPatchAfter(e.target.value)}
            />
          </div>
          <div>
            <button type="button" onClick={() => void runPatchCheck()}>
              Analyze patch
            </button>
          </div>
          {patchResult ? (
            <div data-testid="patch-result" style={{ fontSize: 12 }}>
              <strong>
                {patchResult.file_count} file(s) · +{patchResult.total_additions} / -{patchResult.total_deletions}
              </strong>
              {patchResult.risk_warnings.length > 0 ? (
                <ul>
                  {patchResult.risk_warnings.map((w, i) => (
                    <li key={i}>{w}</li>
                  ))}
                </ul>
              ) : (
                <div>No risk flags detected.</div>
              )}
            </div>
          ) : null}
        </div>
      ) : null}
    </section>
  );
};

export default OpenCodeInspector;
