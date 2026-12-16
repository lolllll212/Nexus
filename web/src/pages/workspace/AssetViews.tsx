/**
 * Asset and workspace sidebar views: Assets, Asset Sync, and Workspace.
 *
 * Assets and sync targets are deterministic local records persisted under
 * `nexus_aw_*`. The Workspace view is the only place that reaches the real
 * backend (`api.getHealth` + `api.getProjects`) and degrades gracefully when
 * the backend is offline.
 */

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  Ban,
  Boxes,
  Check,
  CheckCircle2,
  CircleAlert,
  Clock,
  Cloud,
  Database,
  Eye,
  FolderKanban,
  HardDrive,
  Layers,
  Loader2,
  Package,
  Plus,
  RefreshCw,
  Server,
  ShieldAlert,
  Sparkles,
  Trash2,
  Wrench,
  type LucideIcon,
} from 'lucide-react';
import { api, type DashboardOverview, type Project } from '../../services/api';
import {
  DEFAULT_SYSTEM_SETTINGS,
  SEED_ASSETS,
  SEED_SYNC_JOBS,
  SEED_SYNC_TARGETS,
  STORAGE_KEYS,
  formatBytes,
  formatFullDateTime,
  formatListTime,
  formatNumber,
  nowIso,
  relativeTime,
  titleCase,
  uid,
  type AssetItem,
  type AssetStatus,
  type AssetType,
  type SyncJob,
  type SyncTarget,
  type SystemSettings,
} from './workspaceData';
import {
  Badge,
  Button,
  Drawer,
  EmptyBlock,
  FilterChips,
  FormField,
  IconButton,
  Modal,
  SearchField,
  StatCard,
  Toggle,
  ViewHeader,
  useStoredState,
  useToast,
  type BadgeTone,
} from './ViewPrimitives';

/* ── Shared mappings ──────────────────────────────────────────────────────── */

const ASSET_TYPE_ORDER: AssetType[] = ['model', 'dataset', 'prompt', 'skill', 'artifact'];
const ASSET_TYPE_LABEL: Record<AssetType, string> = {
  model: 'Model',
  dataset: 'Dataset',
  prompt: 'Prompt',
  skill: 'Skill',
  artifact: 'Artifact',
};
const ASSET_TYPE_TONE: Record<AssetType, BadgeTone> = {
  model: 'info',
  dataset: 'success',
  prompt: 'warning',
  skill: 'neutral',
  artifact: 'outline',
};
const ASSET_STATUS_LABEL: Record<AssetStatus, string> = {
  synced: 'Synced',
  out_of_sync: 'Out of sync',
  error: 'Error',
};
const ASSET_STATUS_TONE: Record<AssetStatus, BadgeTone> = {
  synced: 'success',
  out_of_sync: 'warning',
  error: 'danger',
};

const TARGET_ICONS: Record<SyncTarget['iconKey'], LucideIcon> = {
  cloud: Cloud,
  database: Database,
  server: Server,
  'hard-drive': HardDrive,
};
const TARGET_STATUS_LABEL: Record<SyncTarget['status'], string> = {
  connected: 'Connected',
  degraded: 'Degraded',
  offline: 'Offline',
};
const TARGET_STATUS_TONE: Record<SyncTarget['status'], BadgeTone> = {
  connected: 'success',
  degraded: 'warning',
  offline: 'danger',
};

type SyncJobStatus = SyncJob['status'];
type SyncIntervalValue = '5m' | '15m' | '30m' | '1h';

const SYNC_JOB_ORDER: SyncJobStatus[] = ['running', 'success', 'warning', 'failed'];
const SYNC_JOB_TONE: Record<SyncJobStatus, BadgeTone> = {
  running: 'info',
  success: 'success',
  warning: 'warning',
  failed: 'danger',
};
const SYNC_JOB_LABEL: Record<SyncJobStatus, string> = {
  running: 'Running',
  success: 'Success',
  warning: 'Warning',
  failed: 'Failed',
};

const SYNC_INTERVALS: Array<{ id: SyncIntervalValue; label: string }> = [
  { id: '5m', label: 'Every 5 minutes' },
  { id: '15m', label: 'Every 15 minutes' },
  { id: '30m', label: 'Every 30 minutes' },
  { id: '1h', label: 'Every hour' },
];

/* ═══════════════════════════════════════════════════════════════════════════
   ASSETS
   ═══════════════════════════════════════════════════════════════════════════ */

interface NewAssetDraft {
  name: string;
  type: AssetType;
  version: string;
  source: string;
  sizeMb: string;
  description: string;
  tags: string;
}

const EMPTY_ASSET_DRAFT: NewAssetDraft = {
  name: '',
  type: 'dataset',
  version: 'v1',
  source: 'Workspace',
  sizeMb: '12',
  description: '',
  tags: '',
};

export const AssetsView: React.FC = () => {
  const toast = useToast();
  const [assets, setAssets] = useStoredState<AssetItem[]>(STORAGE_KEYS.assets, SEED_ASSETS);
  const [typeFilter, setTypeFilter] = useState<'all' | AssetType>('all');
  const [statusFilter, setStatusFilter] = useState<'all' | AssetStatus>('all');
  const [query, setQuery] = useState('');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [newOpen, setNewOpen] = useState(false);
  const [draft, setDraft] = useState<NewAssetDraft>(EMPTY_ASSET_DRAFT);

  const safeAssets = Array.isArray(assets) ? assets : SEED_ASSETS;

  const stats = useMemo(() => {
    const totalSize = safeAssets.reduce((sum, asset) => sum + asset.size, 0);
    const outOfSync = safeAssets.filter((asset) => asset.status === 'out_of_sync').length;
    const errors = safeAssets.filter((asset) => asset.status === 'error').length;
    const synced = safeAssets.filter((asset) => asset.status === 'synced').length;
    return { totalSize, outOfSync, errors, synced };
  }, [safeAssets]);

  const typeCounts = useMemo(() => {
    const base: Record<string, number> = { all: safeAssets.length };
    for (const type of ASSET_TYPE_ORDER) base[type] = 0;
    for (const asset of safeAssets) base[asset.type] = (base[asset.type] ?? 0) + 1;
    return base;
  }, [safeAssets]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return safeAssets.filter((asset) => {
      if (typeFilter !== 'all' && asset.type !== typeFilter) return false;
      if (statusFilter !== 'all' && asset.status !== statusFilter) return false;
      if (q) {
        const haystack = `${asset.name} ${asset.description} ${asset.source} ${asset.version} ${asset.tags.join(' ')}`;
        if (!haystack.toLowerCase().includes(q)) return false;
      }
      return true;
    });
  }, [safeAssets, typeFilter, statusFilter, query]);

  const selected = selectedId
    ? safeAssets.find((asset) => asset.id === selectedId) ?? null
    : null;

  const typeChips = [
    { id: 'all', label: 'All', count: typeCounts.all },
    ...ASSET_TYPE_ORDER.map((type) => ({
      id: type,
      label: ASSET_TYPE_LABEL[type],
      count: typeCounts[type] ?? 0,
    })),
  ];

  const syncAsset = (asset: AssetItem) => {
    setAssets((prev) =>
      (Array.isArray(prev) ? prev : SEED_ASSETS).map((item) =>
        item.id === asset.id
          ? { ...item, status: 'synced' as const, updatedAt: nowIso() }
          : item,
      ),
    );
    toast(`${asset.name} marked synced`, 'success');
  };

  const deleteAsset = (asset: AssetItem) => {
    setAssets((prev) =>
      (Array.isArray(prev) ? prev : SEED_ASSETS).filter((item) => item.id !== asset.id),
    );
    setSelectedId(null);
    toast(`Removed ${asset.name}`, 'info');
  };

  const createAsset = () => {
    const name = draft.name.trim();
    if (!name) return;
    const sizeMb = Math.max(0.01, Number.parseFloat(draft.sizeMb) || 1);
    const asset: AssetItem = {
      id: uid('ast'),
      name,
      type: draft.type,
      version: draft.version.trim() || 'v1',
      size: Math.round(sizeMb * 1024 * 1024),
      status: 'out_of_sync',
      source: draft.source.trim() || 'Workspace',
      updatedAt: nowIso(),
      checksum: 'sha256:pending',
      tags: draft.tags
        .split(',')
        .map((tag) => tag.trim())
        .filter(Boolean),
      description: draft.description.trim() || 'Registered from the workspace asset panel.',
    };
    setAssets((prev) => [asset, ...(Array.isArray(prev) ? prev : SEED_ASSETS)]);
    setDraft(EMPTY_ASSET_DRAFT);
    setNewOpen(false);
    setTypeFilter('all');
    setStatusFilter('all');
    setQuery('');
    toast('Asset registered', 'success');
  };

  const clearFilters = () => {
    setTypeFilter('all');
    setStatusFilter('all');
    setQuery('');
  };

  const filtersActive =
    typeFilter !== 'all' || statusFilter !== 'all' || query.trim().length > 0;

  return (
    <div className="aw-view">
      <ViewHeader
        eyebrow="Operations"
        title="Assets"
        description="Models, datasets, prompts, skills, and artifacts that belong to this workspace, with version, checksum, and sync status."
        actions={
          <Button variant="primary" icon={Plus} onClick={() => setNewOpen(true)}>
            Register asset
          </Button>
        }
      />

      <div className="aw-stats-grid">
        <StatCard label="Total assets" value={formatNumber(safeAssets.length)} icon={Boxes} hint={`${stats.synced} synced`} />
        <StatCard label="Storage footprint" value={formatBytes(stats.totalSize)} icon={HardDrive} hint="Across all asset types" />
        <StatCard label="Out of sync" value={formatNumber(stats.outOfSync)} icon={RefreshCw} hint="Pending replication" deltaTone="up" />
        <StatCard label="Errors" value={formatNumber(stats.errors)} icon={CircleAlert} hint="Checksum or replication failures" />
      </div>

      <div className="aw-card aw-toolbar-card">
        <div className="aw-toolbar">
          <FilterChips
            options={typeChips}
            value={typeFilter}
            onChange={(id) => setTypeFilter(id as 'all' | AssetType)}
            label="Filter assets by type"
          />
          <div className="aw-toolbar-spacer" />
          <div className="aw-toolbar-group">
            <select
              className="aw-select"
              aria-label="Filter assets by status"
              value={statusFilter}
              onChange={(event) => setStatusFilter(event.target.value as 'all' | AssetStatus)}
            >
              <option value="all">All statuses</option>
              {(['synced', 'out_of_sync', 'error'] as AssetStatus[]).map((status) => (
                <option key={status} value={status}>
                  {ASSET_STATUS_LABEL[status]}
                </option>
              ))}
            </select>
            <SearchField
              value={query}
              onChange={setQuery}
              placeholder="Search assets…"
              label="Search assets"
              className="aw-search-compact"
            />
          </div>
        </div>
        {filtersActive ? (
          <div className="aw-filter-summary">
            <span>
              Showing <strong>{filtered.length}</strong> of {safeAssets.length} assets
            </span>
            <button type="button" className="aw-text-btn" onClick={clearFilters}>
              Clear filters
            </button>
          </div>
        ) : null}
      </div>

      {filtered.length === 0 ? (
        <EmptyBlock
          icon={Boxes}
          title={safeAssets.length === 0 ? 'No assets registered' : 'No assets match these filters'}
          body={
            safeAssets.length === 0
              ? 'Register a model, dataset, prompt, skill, or artifact to track it here.'
              : 'Try another type, status, or search term.'
          }
          action={
            safeAssets.length === 0 ? (
              <Button variant="primary" icon={Plus} onClick={() => setNewOpen(true)}>
                Register asset
              </Button>
            ) : (
              <Button variant="secondary" icon={RefreshCw} onClick={clearFilters}>
                Clear filters
              </Button>
            )
          }
        />
      ) : (
        <div className="aw-item-list">
          {filtered.map((asset) => (
            <article className="aw-item-card aw-asset-card" key={asset.id}>
              <button
                type="button"
                className="aw-item-main"
                onClick={() => setSelectedId(asset.id)}
                aria-label={`Open asset ${asset.name}`}
              >
                <span className="aw-item-topline">
                  <span className="aw-item-id">{asset.id}</span>
                  <Badge tone={ASSET_TYPE_TONE[asset.type]}>{ASSET_TYPE_LABEL[asset.type]}</Badge>
                  <Badge tone={ASSET_STATUS_TONE[asset.status]} dot>
                    {ASSET_STATUS_LABEL[asset.status]}
                  </Badge>
                  <span className="aw-tag aw-mono">{asset.version}</span>
                  {asset.tags.map((tag) => (
                    <span className="aw-tag" key={tag}>
                      {tag}
                    </span>
                  ))}
                </span>
                <span className="aw-item-title">{asset.name}</span>
                <span className="aw-item-desc">{asset.description}</span>
                <span className="aw-item-meta">
                  <span>{asset.source}</span>
                  <span className="aw-meta-dot" aria-hidden="true" />
                  <span>{formatBytes(asset.size)}</span>
                  <span className="aw-meta-dot" aria-hidden="true" />
                  <span className="aw-mono">{asset.checksum}</span>
                  <span className="aw-meta-dot" aria-hidden="true" />
                  <span>Updated {relativeTime(asset.updatedAt)}</span>
                </span>
              </button>
              <div className="aw-item-side">
                {asset.status === 'synced' ? (
                  <span className="aw-synced-note">
                    <Check size={13} aria-hidden="true" /> Synced
                  </span>
                ) : (
                  <Button
                    variant="primary"
                    size="sm"
                    icon={RefreshCw}
                    onClick={() => syncAsset(asset)}
                  >
                    Sync asset
                  </Button>
                )}
                <IconButton
                  label={`Inspect asset ${asset.name}`}
                  icon={Eye}
                  onClick={() => setSelectedId(asset.id)}
                />
              </div>
            </article>
          ))}
        </div>
      )}

      <Drawer
        open={Boolean(selected)}
        onClose={() => setSelectedId(null)}
        eyebrow={selected ? `${selected.id} · ${ASSET_TYPE_LABEL[selected.type]}` : 'Asset'}
        title={selected ? selected.name : 'Asset details'}
        subtitle={selected ? `Updated ${formatFullDateTime(selected.updatedAt)}` : undefined}
        footer={
          selected ? (
            <>
              <Button variant="danger" icon={Trash2} onClick={() => deleteAsset(selected)}>
                Delete
              </Button>
              {selected.status !== 'synced' ? (
                <Button variant="primary" icon={RefreshCw} onClick={() => syncAsset(selected)}>
                  Sync asset
                </Button>
              ) : (
                <Button variant="primary" onClick={() => setSelectedId(null)}>
                  Done
                </Button>
              )}
            </>
          ) : undefined
        }
      >
        {selected ? (
          <div className="aw-detail-stack">
            <div className="aw-chip-row">
              <Badge tone={ASSET_TYPE_TONE[selected.type]}>{ASSET_TYPE_LABEL[selected.type]}</Badge>
              <Badge tone={ASSET_STATUS_TONE[selected.status]} dot>
                {ASSET_STATUS_LABEL[selected.status]}
              </Badge>
              <span className="aw-tag aw-mono">{selected.version}</span>
            </div>
            <p className="aw-detail-text">{selected.description}</p>

            {selected.status === 'error' ? (
              <div className="aw-banner is-error">
                <AlertTriangle size={15} aria-hidden="true" />
                <div>
                  <strong>Last replication failed</strong>
                  <span>Checksum verification did not match. Sync again after fixing the source.</span>
                </div>
              </div>
            ) : null}

            <div className="aw-kv">
              <div className="aw-kv-row">
                <span className="aw-kv-key">Version</span>
                <span className="aw-kv-val aw-mono">{selected.version}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Size</span>
                <span className="aw-kv-val">{formatBytes(selected.size)}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Source</span>
                <span className="aw-kv-val">{selected.source}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Checksum</span>
                <span className="aw-kv-val aw-mono">{selected.checksum}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Updated</span>
                <span className="aw-kv-val">{formatFullDateTime(selected.updatedAt)}</span>
              </div>
            </div>

            {selected.tags.length > 0 ? (
              <div>
                <h3 className="aw-section-title">Tags</h3>
                <div className="aw-chip-row">
                  {selected.tags.map((tag) => (
                    <span className="aw-tag" key={tag}>
                      {tag}
                    </span>
                  ))}
                </div>
              </div>
            ) : null}
          </div>
        ) : null}
      </Drawer>

      <Modal
        open={newOpen}
        onClose={() => setNewOpen(false)}
        title="Register asset"
        description="Add a model, dataset, prompt, skill, or artifact to the workspace inventory."
        eyebrow="Assets"
        footer={
          <>
            <Button variant="secondary" onClick={() => setNewOpen(false)}>
              Cancel
            </Button>
            <Button variant="primary" icon={Plus} disabled={!draft.name.trim()} onClick={createAsset}>
              Register
            </Button>
          </>
        }
      >
        <div className="aw-form-grid">
          <FormField label="Name">
            <input
              className="aw-input"
              value={draft.name}
              onChange={(event) => setDraft((prev) => ({ ...prev, name: event.target.value }))}
              placeholder="e.g. Support triage dataset"
              autoFocus
            />
          </FormField>
          <div className="aw-detail-grid aw-detail-grid-3">
            <FormField label="Type">
              <select
                className="aw-select"
                value={draft.type}
                onChange={(event) =>
                  setDraft((prev) => ({ ...prev, type: event.target.value as AssetType }))
                }
              >
                {ASSET_TYPE_ORDER.map((type) => (
                  <option key={type} value={type}>
                    {ASSET_TYPE_LABEL[type]}
                  </option>
                ))}
              </select>
            </FormField>
            <FormField label="Version">
              <input
                className="aw-input"
                value={draft.version}
                onChange={(event) => setDraft((prev) => ({ ...prev, version: event.target.value }))}
                placeholder="v1"
              />
            </FormField>
            <FormField label="Size (MB)">
              <input
                className="aw-input"
                type="number"
                min={0.1}
                step={0.1}
                value={draft.sizeMb}
                onChange={(event) => setDraft((prev) => ({ ...prev, sizeMb: event.target.value }))}
              />
            </FormField>
          </div>
          <FormField label="Source">
            <input
              className="aw-input"
              value={draft.source}
              onChange={(event) => setDraft((prev) => ({ ...prev, source: event.target.value }))}
              placeholder="Workspace, LM Studio, Qdrant…"
            />
          </FormField>
          <FormField label="Description">
            <textarea
              className="aw-textarea"
              rows={3}
              value={draft.description}
              onChange={(event) =>
                setDraft((prev) => ({ ...prev, description: event.target.value }))
              }
              placeholder="What is inside this asset and how is it used?"
            />
          </FormField>
          <FormField label="Tags" hint="Comma separated">
            <input
              className="aw-input"
              value={draft.tags}
              onChange={(event) => setDraft((prev) => ({ ...prev, tags: event.target.value }))}
              placeholder="training, support"
            />
          </FormField>
        </div>
      </Modal>
    </div>
  );
};

/* ═══════════════════════════════════════════════════════════════════════════
   ASSET SYNC
   ═══════════════════════════════════════════════════════════════════════════ */

export const AssetSyncView: React.FC = () => {
  const toast = useToast();
  const [targets, setTargets] = useStoredState<SyncTarget[]>(
    STORAGE_KEYS.syncTargets,
    SEED_SYNC_TARGETS,
  );
  const [jobs, setJobs] = useStoredState<SyncJob[]>(STORAGE_KEYS.syncJobs, SEED_SYNC_JOBS);
  const [autoVerify, setAutoVerify] = useStoredState<boolean>(STORAGE_KEYS.syncAutoVerify, true);
  const [interval, setIntervalValue] = useStoredState<SyncIntervalValue>(
    STORAGE_KEYS.syncInterval,
    '15m',
  );
  const [jobFilter, setJobFilter] = useState<'all' | SyncJobStatus>('all');
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const timersRef = useRef<number[]>([]);

  const safeTargets = Array.isArray(targets) ? targets : SEED_SYNC_TARGETS;
  const safeJobs = Array.isArray(jobs) ? jobs : SEED_SYNC_JOBS;

  useEffect(
    () => () => {
      timersRef.current.forEach((timer) => window.clearTimeout(timer));
      timersRef.current = [];
    },
    [],
  );

  const stats = useMemo(() => {
    const connected = safeTargets.filter((target) => target.status === 'connected').length;
    const degraded = safeTargets.filter((target) => target.status === 'degraded').length;
    const enabled = safeTargets.filter((target) => target.enabled).length;
    const assets = safeTargets.reduce(
      (max, target) => Math.max(max, target.assets),
      0,
    );
    const recentJob = [...safeJobs].sort(
      (a, b) => new Date(b.startedAt).getTime() - new Date(a.startedAt).getTime(),
    )[0];
    const lastSync = [...safeTargets]
      .map((target) => target.lastSyncAt)
      .sort((a, b) => new Date(b).getTime() - new Date(a).getTime())[0];
    return { connected, degraded, enabled, assets, recentJob, lastSync };
  }, [safeTargets, safeJobs]);

  const jobCounts = useMemo(() => {
    const base: Record<string, number> = { all: safeJobs.length };
    for (const status of SYNC_JOB_ORDER) base[status] = 0;
    for (const job of safeJobs) base[job.status] = (base[job.status] ?? 0) + 1;
    return base;
  }, [safeJobs]);

  const filteredJobs = useMemo(
    () => (jobFilter === 'all' ? safeJobs : safeJobs.filter((job) => job.status === jobFilter)),
    [safeJobs, jobFilter],
  );

  const selectedJob = selectedJobId
    ? safeJobs.find((job) => job.id === selectedJobId) ?? null
    : null;

  const startSync = (requested: SyncTarget[]) => {
    const eligible = requested.filter((target) => target.enabled && target.status !== 'offline');
    if (eligible.length === 0) {
      toast(
        requested.length === 0
          ? 'Enable a sync target first'
          : 'No online, enabled targets to sync',
        'error',
      );
      return;
    }

    const now = nowIso();
    const newJobs: SyncJob[] = eligible.map((target) => ({
      id: uid('sync'),
      targetName: target.name,
      assets: target.assets,
      size: `${(0.4 + target.assets * 0.35).toFixed(1)} MB`,
      duration: '…',
      status: 'running',
      startedAt: now,
    }));

    setJobs((prev) => [...newJobs, ...(Array.isArray(prev) ? prev : SEED_SYNC_JOBS)]);
    setJobFilter('all');
    toast(
      `Sync started for ${eligible.length} target${eligible.length === 1 ? '' : 's'}`,
      'info',
    );

    newJobs.forEach((job, index) => {
      const target = eligible[index];
      const timer = window.setTimeout(
        () => {
          timersRef.current = timersRef.current.filter((item) => item !== timer);
          const warning = target.status === 'degraded';
          const duration = `${(0.8 + target.assets * 0.22).toFixed(1)} s`;
          setJobs((prev) =>
            (Array.isArray(prev) ? prev : SEED_SYNC_JOBS).map((item) =>
              item.id === job.id
                ? {
                    ...item,
                    status: warning ? ('warning' as const) : ('success' as const),
                    duration,
                    note: warning
                      ? 'Checksum retried 2× · disk headroom low'
                      : autoVerify
                        ? 'SHA-256 verified after replication'
                        : undefined,
                  }
                : item,
            ),
          );
          setTargets((prev) =>
            (Array.isArray(prev) ? prev : SEED_SYNC_TARGETS).map((item) =>
              item.id === target.id
                ? {
                    ...item,
                    lastSyncAt: warning ? item.lastSyncAt : nowIso(),
                    latencyMs: Math.max(
                      4,
                      Math.round(item.latencyMs * (autoVerify ? 1.04 : 0.96)),
                    ),
                  }
                : item,
            ),
          );
          toast(
            warning
              ? `${target.name} finished with warnings`
              : `${target.name} sync completed`,
            warning ? 'info' : 'success',
          );
        },
        900 + index * 380,
      );
      timersRef.current.push(timer);
    });
  };

  const toggleTarget = (target: SyncTarget) => {
    const nextEnabled = !target.enabled;
    setTargets((prev) =>
      (Array.isArray(prev) ? prev : SEED_SYNC_TARGETS).map((item) =>
        item.id === target.id
          ? {
              ...item,
              enabled: nextEnabled,
              status: nextEnabled
                ? item.status === 'offline'
                  ? ('connected' as const)
                  : item.status
                : ('offline' as const),
            }
          : item,
      ),
    );
    toast(
      nextEnabled ? `${target.name} enabled` : `${target.name} paused`,
      'info',
    );
  };

  const retryJob = (job: SyncJob) => {
    const target = safeTargets.find((item) => item.name === job.targetName);
    if (!target) {
      toast(`Target “${job.targetName}” is no longer configured`, 'error');
      return;
    }
    if (!target.enabled) {
      toast(`Enable ${target.name} before retrying`, 'error');
      return;
    }
    startSync([target]);
  };

  const jobChips = [
    { id: 'all', label: 'All', count: jobCounts.all },
    ...SYNC_JOB_ORDER.map((status) => ({
      id: status,
      label: SYNC_JOB_LABEL[status],
      count: jobCounts[status] ?? 0,
    })),
  ];

  return (
    <div className="aw-view">
      <ViewHeader
        eyebrow="Operations"
        title="Asset Sync"
        description="Replication targets, connection health, and recent sync jobs for workspace assets."
        actions={
          <Button
            variant="primary"
            icon={RefreshCw}
            onClick={() => startSync(safeTargets)}
          >
            Sync all
          </Button>
        }
      />

      <div className="aw-stats-grid">
        <StatCard
          label="Targets connected"
          value={`${stats.connected}/${safeTargets.length}`}
          icon={Cloud}
          hint={stats.degraded > 0 ? `${stats.degraded} degraded` : 'All healthy'}
        />
        <StatCard
          label="Enabled targets"
          value={formatNumber(stats.enabled)}
          icon={ToggleIcon}
          hint={`Interval: ${interval}`}
        />
        <StatCard
          label="Latest sync"
          value={stats.lastSync ? relativeTime(stats.lastSync) : 'Never'}
          icon={Clock}
          hint={stats.recentJob ? `${stats.recentJob.targetName} · ${SYNC_JOB_LABEL[stats.recentJob.status]}` : 'No jobs yet'}
        />
        <StatCard
          label="Jobs recorded"
          value={formatNumber(safeJobs.length)}
          icon={Layers}
          hint={`${jobCounts.success ?? 0} successful · ${jobCounts.failed ?? 0} failed`}
        />
      </div>

      <div className="aw-card aw-sync-settings">
        <div className="aw-sync-setting">
          <div>
            <strong>Verify checksums after replication</strong>
            <span>Compare SHA-256 digests on the destination before marking a job complete.</span>
          </div>
          <Toggle
            checked={autoVerify}
            onChange={(next) => {
              setAutoVerify(next);
              toast(next ? 'Checksum verification enabled' : 'Checksum verification disabled', 'info');
            }}
            label="Verify checksums after replication"
          />
        </div>
        <div className="aw-sync-setting">
          <div>
            <strong>Automatic sync interval</strong>
            <span>How often enabled targets are scanned for changed assets.</span>
          </div>
          <select
            className="aw-select"
            aria-label="Sync interval"
            value={interval}
            onChange={(event) => {
              const next = event.target.value as SyncIntervalValue;
              setIntervalValue(next);
              toast(`Sync interval set to ${next}`, 'info');
            }}
          >
            {SYNC_INTERVALS.map((option) => (
              <option key={option.id} value={option.id}>
                {option.label}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="aw-sync-grid">
        {safeTargets.map((target) => {
          const Icon = TARGET_ICONS[target.iconKey] ?? Server;
          return (
            <article className="aw-card aw-sync-card" key={target.id}>
              <div className="aw-sync-card-head">
                <span className="aw-sync-icon" aria-hidden="true">
                  <Icon size={18} />
                </span>
                <div className="aw-sync-card-title">
                  <h2>{target.name}</h2>
                  <span>{target.kind}</span>
                </div>
                <Toggle
                  checked={target.enabled}
                  onChange={() => toggleTarget(target)}
                  label={`Enable ${target.name}`}
                />
              </div>
              <div className="aw-chip-row">
                <Badge tone={TARGET_STATUS_TONE[target.status]} dot>
                  {TARGET_STATUS_LABEL[target.status]}
                </Badge>
                <Badge tone="outline">{target.assets} assets</Badge>
                <Badge tone="neutral">{target.latencyMs} ms</Badge>
              </div>
              <code className="aw-endpoint">{target.endpoint}</code>
              {target.note ? (
                <div className="aw-sync-note">
                  <AlertTriangle size={13} aria-hidden="true" />
                  <span>{target.note}</span>
                </div>
              ) : null}
              <div className="aw-kv">
                <div className="aw-kv-row">
                  <span className="aw-kv-key">Last sync</span>
                  <span className="aw-kv-val">
                    {target.lastSyncAt ? formatFullDateTime(target.lastSyncAt) : 'Never'}
                  </span>
                </div>
                <div className="aw-kv-row">
                  <span className="aw-kv-key">Transport</span>
                  <span className="aw-kv-val">{target.kind}</span>
                </div>
              </div>
              <div className="aw-sync-card-foot">
                <Button
                  variant="secondary"
                  icon={RefreshCw}
                  disabled={!target.enabled || target.status === 'offline'}
                  onClick={() => startSync([target])}
                >
                  Sync now
                </Button>
              </div>
            </article>
          );
        })}
      </div>

      <div className="aw-card aw-jobs-card">
        <div className="aw-card-head">
          <div>
            <h2 className="aw-card-title">Sync jobs</h2>
            <p className="aw-card-desc">Recent replication runs across all configured targets.</p>
          </div>
          <FilterChips
            options={jobChips}
            value={jobFilter}
            onChange={(id) => setJobFilter(id as 'all' | SyncJobStatus)}
            label="Filter sync jobs by status"
          />
        </div>

        {filteredJobs.length === 0 ? (
          <EmptyBlock
            icon={RefreshCw}
            title="No sync jobs match"
            body="Run a sync or choose another job status to see recent activity."
            action={
              <Button variant="secondary" size="sm" onClick={() => setJobFilter('all')}>
                Show all jobs
              </Button>
            }
          />
        ) : (
          <div className="aw-table-wrap">
            <table className="aw-table">
              <thead>
                <tr>
                  <th>Job</th>
                  <th>Target</th>
                  <th className="aw-num">Assets</th>
                  <th className="aw-num">Size</th>
                  <th className="aw-num">Duration</th>
                  <th>Status</th>
                  <th>Started</th>
                </tr>
              </thead>
              <tbody>
                {filteredJobs.map((job) => (
                  <tr
                    key={job.id}
                    className="aw-table-click"
                    onClick={() => setSelectedJobId(job.id)}
                  >
                    <td>
                      <button
                        type="button"
                        className="aw-link-btn aw-mono"
                        onClick={(event) => {
                          event.stopPropagation();
                          setSelectedJobId(job.id);
                        }}
                      >
                        {job.id}
                      </button>
                    </td>
                    <td>
                      {job.targetName}
                      {job.note ? <span className="aw-job-note">{job.note}</span> : null}
                    </td>
                    <td className="aw-num">{job.assets}</td>
                    <td className="aw-num">{job.size}</td>
                    <td className="aw-num">{job.duration}</td>
                    <td>
                      <Badge tone={SYNC_JOB_TONE[job.status]} dot>
                        {job.status === 'running' ? (
                          <span className="aw-inline-busy">
                            <Loader2 size={11} className="aw-spin" aria-hidden="true" />
                            Running
                          </span>
                        ) : (
                          SYNC_JOB_LABEL[job.status]
                        )}
                      </Badge>
                    </td>
                    <td>{formatListTime(job.startedAt)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <Drawer
        open={Boolean(selectedJob)}
        onClose={() => setSelectedJobId(null)}
        eyebrow={selectedJob ? selectedJob.id : 'Sync job'}
        title={selectedJob ? selectedJob.targetName : 'Sync job'}
        subtitle={selectedJob ? `Started ${formatFullDateTime(selectedJob.startedAt)}` : undefined}
        footer={
          selectedJob ? (
            <>
              {selectedJob.status === 'failed' || selectedJob.status === 'warning' ? (
                <Button
                  variant="secondary"
                  icon={RefreshCw}
                  onClick={() => {
                    retryJob(selectedJob);
                    setSelectedJobId(null);
                  }}
                >
                  Retry job
                </Button>
              ) : null}
              <Button variant="primary" onClick={() => setSelectedJobId(null)}>
                Done
              </Button>
            </>
          ) : undefined
        }
      >
        {selectedJob ? (
          <div className="aw-detail-stack">
            <div className="aw-chip-row">
              <Badge tone={SYNC_JOB_TONE[selectedJob.status]} dot>
                {SYNC_JOB_LABEL[selectedJob.status]}
              </Badge>
              <Badge tone="outline">{selectedJob.assets} assets</Badge>
              <Badge tone="neutral">{selectedJob.size}</Badge>
            </div>
            {selectedJob.note ? (
              <div className={`aw-banner ${selectedJob.status === 'failed' ? 'is-error' : 'is-warning'}`}>
                <AlertTriangle size={15} aria-hidden="true" />
                <div>
                  <strong>Job note</strong>
                  <span>{selectedJob.note}</span>
                </div>
              </div>
            ) : null}
            <div className="aw-kv">
              <div className="aw-kv-row">
                <span className="aw-kv-key">Job ID</span>
                <span className="aw-kv-val aw-mono">{selectedJob.id}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Target</span>
                <span className="aw-kv-val">{selectedJob.targetName}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Assets</span>
                <span className="aw-kv-val">{selectedJob.assets}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Payload size</span>
                <span className="aw-kv-val">{selectedJob.size}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Duration</span>
                <span className="aw-kv-val">{selectedJob.duration}</span>
              </div>
              <div className="aw-kv-row">
                <span className="aw-kv-key">Started</span>
                <span className="aw-kv-val">{formatFullDateTime(selectedJob.startedAt)}</span>
              </div>
            </div>
          </div>
        ) : null}
      </Drawer>
    </div>
  );
};

const ToggleIcon = CheckCircle2;

/* ═══════════════════════════════════════════════════════════════════════════
   WORKSPACE (real backend health + projects)
   ═══════════════════════════════════════════════════════════════════════════ */

interface BackendHealth {
  status: string;
  tools_loaded?: number;
}

function describeError(reason: unknown): string {
  if (reason instanceof Error && reason.message) return reason.message;
  if (typeof reason === 'string' && reason) return reason;
  return 'Request failed';
}

function healthTone(status: string | undefined): BadgeTone {
  const value = (status ?? '').toLowerCase();
  if (value === 'healthy' || value === 'ok' || value === 'up') return 'success';
  if (value === 'degraded') return 'warning';
  if (!value) return 'neutral';
  return 'danger';
}

export interface WorkspaceViewProps {
  onOpenSettings?: () => void;
}

export const WorkspaceView: React.FC<WorkspaceViewProps> = ({ onOpenSettings }) => {
  const [settings] = useStoredState<SystemSettings>(
    STORAGE_KEYS.systemSettings,
    DEFAULT_SYSTEM_SETTINGS,
  );
  const [health, setHealth] = useState<BackendHealth | null>(null);
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [overview, setOverview] = useState<DashboardOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [lastChecked, setLastChecked] = useState<string | null>(null);
  const requestRef = useRef(0);
  const aliveRef = useRef(true);

  const load = useCallback(async () => {
    const requestId = requestRef.current + 1;
    requestRef.current = requestId;
    setLoading(true);
    setError(null);
    const liveApi = api as unknown as typeof api & {
      getDashboardOverview?: () => Promise<DashboardOverview>;
    };
    const hasOverview = typeof liveApi.getDashboardOverview === 'function';
    const jobs: Array<Promise<unknown>> = [api.getHealth(), api.getProjects()];
    if (hasOverview) jobs.push(liveApi.getDashboardOverview!());
    const results = await Promise.allSettled(jobs);
    if (!aliveRef.current || requestRef.current !== requestId) return;

    const errors: string[] = [];
    if (results[0].status === 'fulfilled') {
      setHealth((results[0].value as BackendHealth) ?? null);
    } else {
      setHealth(null);
      errors.push(describeError(results[0].reason));
    }

    if (results[1].status === 'fulfilled') {
      setProjects((results[1].value as { projects?: Project[] } | null)?.projects ?? []);
    } else {
      setProjects(null);
      errors.push(describeError(results[1].reason));
    }

    if (hasOverview && results[2]) {
      if (results[2].status === 'fulfilled') {
        setOverview((results[2].value as DashboardOverview) ?? null);
      } else {
        setOverview(null);
      }
    }

    setError(errors.length > 0 ? Array.from(new Set(errors)).join(' · ') : null);
    setLastChecked(nowIso());
    setLoading(false);
  }, []);

  useEffect(() => {
    aliveRef.current = true;
    void load();
    return () => {
      aliveRef.current = false;
    };
  }, [load]);

  const origin = typeof window !== 'undefined' ? window.location.origin : '';
  const backendOnline = Boolean(health);
  const safeProjects = projects ?? [];
  const totalFiles = safeProjects.reduce((sum, project) => sum + (project.file_count ?? 0), 0);
  const lastCheckedLabel = lastChecked ? formatListTime(lastChecked) : '—';

  return (
    <div className="aw-view">
      <ViewHeader
        eyebrow="Operations"
        title="Workspace"
        description="Live connection check against the local NEXUS backend: runtime health, loaded tools, and the projects visible to this API key."
        actions={
          <>
            {onOpenSettings ? (
              <Button variant="secondary" icon={Wrench} onClick={onOpenSettings}>
                Workspace settings
              </Button>
            ) : null}
            <Button
              variant="primary"
              icon={loading ? Loader2 : RefreshCw}
              disabled={loading}
              onClick={() => void load()}
            >
              {loading ? 'Checking…' : 'Refresh'}
            </Button>
          </>
        }
      />

      {error ? (
        <div className="aw-banner is-error" role="alert">
          <AlertTriangle size={16} aria-hidden="true" />
          <div>
            <strong>
              {health || projects ? 'Some workspace checks failed' : 'Backend unreachable'}
            </strong>
            <span>
              {error}
              {health || projects
                ? ' — showing the responses that succeeded.'
                : ' — this view stays local until the backend responds.'}
            </span>
          </div>
          <Button variant="secondary" size="sm" onClick={() => void load()} disabled={loading}>
            Retry
          </Button>
        </div>
      ) : null}

      <div className="aw-stats-grid">
        <StatCard
          label="Backend health"
          value={loading && !health ? 'Checking…' : health ? titleCase(health.status) : 'Offline'}
          icon={Activity}
          hint={lastChecked ? `Checked ${lastCheckedLabel}` : 'Waiting for first check'}
        />
        <StatCard
          label="Tools loaded"
          value={health?.tools_loaded !== undefined ? formatNumber(health.tools_loaded) : '—'}
          icon={Wrench}
          hint="Reported by /v1/system/health"
        />
        <StatCard
          label="Projects"
          value={projects ? formatNumber(projects.length) : loading ? '…' : '—'}
          icon={FolderKanban}
          hint={projects ? `${formatNumber(totalFiles)} files tracked` : 'Requires backend + API key'}
        />
        <StatCard
          label="Workspace"
          value={settings.workspaceName || 'Local workspace'}
          icon={Server}
          hint={`${titleCase(settings.sandboxBackend)} sandbox · ${settings.maxSteps} max steps`}
        />
      </div>

      {overview ? (
        <div className="aw-card aw-overview-card">
          <div className="aw-card-head">
            <div>
              <h2 className="aw-card-title">Live workspace overview</h2>
              <p className="aw-card-desc">
                Aggregated by <code className="aw-mono">GET /api/dashboard/overview</code> for
                the active API key.
              </p>
            </div>
            <Badge tone="info" dot>
              {overview.identity.display_name || overview.identity.user_id}
            </Badge>
          </div>
          <div className="aw-kv">
            <div className="aw-kv-row">
              <span className="aw-kv-key">Identity</span>
              <span className="aw-kv-val">
                {overview.identity.display_name || overview.identity.user_id} ·{' '}
                {overview.identity.role} · tenant {overview.identity.tenant_id}
              </span>
            </div>
            <div className="aw-kv-row">
              <span className="aw-kv-key">Runtime catalog</span>
              <span className="aw-kv-val">
                {formatNumber(overview.tools.count)} tools ·{' '}
                {formatNumber(overview.mcp.tools)} MCP tools ·{' '}
                {formatNumber(overview.mcp.resources)} resources ·{' '}
                {formatNumber(overview.skills.count)} skills
              </span>
            </div>
            <div className="aw-kv-row">
              <span className="aw-kv-key">Models</span>
              <span className="aw-kv-val">
                {formatNumber(overview.models.count)} available · active{' '}
                {overview.models.active_model} · {overview.models.provider_status}
                {overview.models.has_api_key ? '' : ' · no API key'}
              </span>
            </div>
            <div className="aw-kv-row">
              <span className="aw-kv-key">Conversations</span>
              <span className="aw-kv-val">
                {formatNumber(overview.conversations.count)} stored sessions
              </span>
            </div>
            <div className="aw-kv-row">
              <span className="aw-kv-key">Memory</span>
              <span className="aw-kv-val">
                {overview.memory.memories !== null
                  ? `${formatNumber(overview.memory.memories)} memories`
                  : 'Memories unavailable'}{' '}
                ·{' '}
                {overview.memory.concepts !== null
                  ? `${formatNumber(overview.memory.concepts)} concepts`
                  : 'concepts unavailable'}
              </span>
            </div>
            <div className="aw-kv-row">
              <span className="aw-kv-key">Usage</span>
              <span className="aw-kv-val">
                {formatNumber(overview.costs.requests)} requests ·{' '}
                {formatNumber(overview.costs.total_tokens)} tokens · $
                {Number(overview.costs.cost_usd ?? 0).toFixed(4)}
              </span>
            </div>
            <div className="aw-kv-row">
              <span className="aw-kv-key">Generated</span>
              <span className="aw-kv-val">
                {overview.generated_at ? formatFullDateTime(overview.generated_at) : '—'}
              </span>
            </div>
          </div>
        </div>
      ) : null}

      <div className="aw-grid-2">
        <div className="aw-card">
          <div className="aw-card-head">
            <div>
              <h2 className="aw-card-title">Runtime health</h2>
              <p className="aw-card-desc">Public liveness probe plus authenticated project lookup.</p>
            </div>
            <Badge tone={healthTone(health?.status)} dot>
              {health ? titleCase(health.status) : loading ? 'Checking' : 'Offline'}
            </Badge>
          </div>
          <div className="aw-kv">
            <div className="aw-kv-row">
              <span className="aw-kv-key">Health endpoint</span>
              <span className="aw-kv-val aw-mono">GET /v1/system/health</span>
            </div>
            <div className="aw-kv-row">
              <span className="aw-kv-key">Reported status</span>
              <span className="aw-kv-val">{health?.status ?? (loading ? 'Checking…' : 'Unavailable')}</span>
            </div>
            <div className="aw-kv-row">
              <span className="aw-kv-key">Tools loaded</span>
              <span className="aw-kv-val">
                {health?.tools_loaded !== undefined ? formatNumber(health.tools_loaded) : '—'}
              </span>
            </div>
            <div className="aw-kv-row">
              <span className="aw-kv-key">Projects endpoint</span>
              <span className="aw-kv-val aw-mono">GET /api/projects</span>
            </div>
            <div className="aw-kv-row">
              <span className="aw-kv-key">Origin</span>
              <span className="aw-kv-val aw-mono">{origin || 'localhost'}</span>
            </div>
            <div className="aw-kv-row">
              <span className="aw-kv-key">Last checked</span>
              <span className="aw-kv-val">
                {lastChecked ? formatFullDateTime(lastChecked) : '—'}
              </span>
            </div>
          </div>
          <div className="aw-check-list">
            <div className={`aw-check-row${backendOnline ? ' is-ok' : error ? ' is-fail' : ''}`}>
              {backendOnline ? (
                <CheckCircle2 size={15} aria-hidden="true" />
              ) : (
                <CircleAlert size={15} aria-hidden="true" />
              )}
              <span>Backend health probe</span>
              <Badge tone={backendOnline ? 'success' : loading ? 'neutral' : 'danger'}>
                {backendOnline ? 'Passed' : loading ? 'Pending' : 'Failed'}
              </Badge>
            </div>
            <div className={`aw-check-row${projects ? ' is-ok' : error ? ' is-fail' : ''}`}>
              {projects ? (
                <CheckCircle2 size={15} aria-hidden="true" />
              ) : (
                <CircleAlert size={15} aria-hidden="true" />
              )}
              <span>Authenticated project listing</span>
              <Badge tone={projects ? 'success' : loading ? 'neutral' : 'danger'}>
                {projects ? 'Passed' : loading ? 'Pending' : 'Failed'}
              </Badge>
            </div>
          </div>
        </div>

        <div className="aw-card">
          <div className="aw-card-head">
            <div>
              <h2 className="aw-card-title">Workspace configuration</h2>
              <p className="aw-card-desc">Local settings currently applied to this workspace.</p>
            </div>
            <Badge tone="outline">Local mode</Badge>
          </div>
          <div className="aw-kv">
            <div className="aw-kv-row">
              <span className="aw-kv-key">Workspace name</span>
              <span className="aw-kv-val">{settings.workspaceName || 'Local workspace'}</span>
            </div>
            <div className="aw-kv-row">
              <span className="aw-kv-key">Sandbox backend</span>
              <span className="aw-kv-val">{titleCase(settings.sandboxBackend)}</span>
            </div>
            <div className="aw-kv-row">
              <span className="aw-kv-key">High-risk approvals</span>
              <span className="aw-kv-val">
                {settings.requireApprovalHighRisk ? 'Required' : 'Not required'}
              </span>
            </div>
            <div className="aw-kv-row">
              <span className="aw-kv-key">Auto-deny window</span>
              <span className="aw-kv-val">{settings.autoDenyMinutes} minutes</span>
            </div>
            <div className="aw-kv-row">
              <span className="aw-kv-key">Daily token budget</span>
              <span className="aw-kv-val">{formatNumber(settings.dailyTokenBudget)}</span>
            </div>
            <div className="aw-kv-row">
              <span className="aw-kv-key">Audit retention</span>
              <span className="aw-kv-val">{settings.auditRetentionDays} days</span>
            </div>
          </div>
          <div className="aw-card-foot">
            <span className="aw-muted">
              Workspace settings are stored in this browser under <code className="aw-mono">nexus_aw_system_settings</code>.
            </span>
            {onOpenSettings ? (
              <Button variant="secondary" size="sm" icon={ArrowUpRight} onClick={onOpenSettings}>
                Open settings
              </Button>
            ) : null}
          </div>
        </div>
      </div>

      <div className="aw-card aw-projects-card">
        <div className="aw-card-head">
          <div>
            <h2 className="aw-card-title">Projects</h2>
            <p className="aw-card-desc">
              Returned live by the backend for the active API key — not cached locally.
            </p>
          </div>
          <Badge tone={projects ? 'success' : 'neutral'} dot>
            {projects ? `${projects.length} from backend` : loading ? 'Loading' : 'Unavailable'}
          </Badge>
        </div>

        {loading && !projects ? (
          <div className="aw-loading-list" role="status" aria-live="polite">
            <div className="aw-skeleton-row" />
            <div className="aw-skeleton-row" />
            <div className="aw-skeleton-row" />
            <span className="aw-muted">Fetching projects from the backend…</span>
          </div>
        ) : projects && projects.length > 0 ? (
          <div className="aw-project-grid">
            {projects.map((project) => (
              <article className="aw-project-card" key={project.id}>
                <div className="aw-project-head">
                  <span className="aw-project-icon" aria-hidden="true">
                    <FolderKanban size={16} />
                  </span>
                  <div>
                    <h3>{project.name}</h3>
                    <span className="aw-muted aw-mono">{project.id}</span>
                  </div>
                  <Badge tone={project.visibility === 'private' ? 'neutral' : 'info'}>
                    {titleCase(project.visibility || 'private')}
                  </Badge>
                </div>
                <p className="aw-project-desc">
                  {project.description?.trim() || 'No description provided for this project.'}
                </p>
                <div className="aw-project-meta">
                  <span>
                    <Package size={12} aria-hidden="true" />
                    {formatNumber(project.file_count)} files
                  </span>
                  <span>
                    <Sparkles size={12} aria-hidden="true" />
                    Created {formatListTime(project.created_at)}
                  </span>
                </div>
                <div className="aw-project-foot">
                  <span className="aw-mono">owner {project.owner_id}</span>
                  <span className="aw-mono">tenant {project.tenant_id}</span>
                </div>
              </article>
            ))}
          </div>
        ) : projects ? (
          <EmptyBlock
            icon={FolderKanban}
            title="No projects returned"
            body="The backend answered successfully, but this API key has no projects yet."
            action={
              <Button variant="secondary" icon={RefreshCw} onClick={() => void load()}>
                Refresh
              </Button>
            }
          />
        ) : (
          <EmptyBlock
            icon={Server}
            title="Projects unavailable"
            body="Make sure the NEXUS backend is running and the API key is accepted, then refresh this view."
            action={
              <Button variant="primary" icon={RefreshCw} disabled={loading} onClick={() => void load()}>
                Retry connection
              </Button>
            }
          />
        )}
      </div>
    </div>
  );
};

export default AssetsView;
