/**
 * Shared workspace primitives — buttons, badges, toggles, modals, drawers,
 * toasts, persistence hooks, and tiny charts used by every dashboard view.
 *
 * Everything is scoped under `.aw-*` so the dashboard's visual language never
 * leaks into the legacy enterprise pages.
 */

import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
} from 'react';
import { createPortal } from 'react-dom';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Code2,
  Info,
  Search,
  Sparkles,
  X,
  XCircle,
  type LucideIcon,
} from 'lucide-react';
import { AGENT_ACCENTS, SEED_AGENTS, type AgentConfig } from './workspaceData';
import {
  notifyWorkspaceStorageChange,
  subscribeWorkspaceHydration,
} from '../../services/workspaceSync';

/* ── Persistence ──────────────────────────────────────────────────────────── */

function readStored<T>(key: string, fallback: T): T {
  if (typeof window === 'undefined') return fallback;
  try {
    const raw = window.localStorage.getItem(key);
    if (raw === null) return fallback;
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

/** useState mirrored to localStorage (JSON-encoded). Never throws. */
export function useStoredState<T>(
  key: string,
  initial: T | (() => T),
): [T, React.Dispatch<React.SetStateAction<T>>] {
  const [value, setValue] = useState<T>(() => {
    const fallback = typeof initial === 'function' ? (initial as () => T)() : initial;
    return readStored<T>(key, fallback);
  });

  useEffect(() => {
    if (typeof window === 'undefined') return;
    const serialized = JSON.stringify(value) ?? 'null';
    try {
      window.localStorage.setItem(key, serialized);
    } catch {
      /* storage unavailable or full */
    }
    notifyWorkspaceStorageChange(key, serialized);
  }, [key, value]);

  useEffect(
    () =>
      subscribeWorkspaceHydration((changedKey, raw) => {
        if (changedKey !== key || raw === null) return;
        try {
          setValue(JSON.parse(raw) as T);
        } catch {
          /* ignore malformed hydrated state */
        }
      }),
    [key, setValue],
  );

  return [value, setValue];
}

/** Outside-click + Escape dismissal for dropdowns and popovers. */
export function useDismissable<T extends HTMLElement>(
  open: boolean,
  onClose: () => void,
): React.RefObject<T | null> {
  const ref = useRef<T | null>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  useEffect(() => {
    if (!open) return undefined;
    const handlePointer = (event: MouseEvent) => {
      if (ref.current && !ref.current.contains(event.target as Node)) closeRef.current();
    };
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') closeRef.current();
    };
    document.addEventListener('mousedown', handlePointer);
    document.addEventListener('keydown', handleKey);
    return () => {
      document.removeEventListener('mousedown', handlePointer);
      document.removeEventListener('keydown', handleKey);
    };
  }, [open]);

  return ref;
}

/* ── Toasts ───────────────────────────────────────────────────────────────── */

export type ToastTone = 'success' | 'info' | 'error';

interface ToastItem {
  id: number;
  message: string;
  tone: ToastTone;
}

type ToastFn = (message: string, tone?: ToastTone) => void;

const ToastContext = createContext<ToastFn>(() => undefined);

export const ToastProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [items, setItems] = useState<ToastItem[]>([]);
  const timersRef = useRef<Map<number, ReturnType<typeof setTimeout>>>(new Map());
  const nextIdRef = useRef(1);

  const dismiss = useCallback((id: number) => {
    const timer = timersRef.current.get(id);
    if (timer) {
      clearTimeout(timer);
      timersRef.current.delete(id);
    }
    setItems((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const push = useCallback<ToastFn>(
    (message, tone = 'success') => {
      const id = nextIdRef.current;
      nextIdRef.current += 1;
      setItems((prev) => [...prev.slice(-3), { id, message, tone }]);
      const timer = setTimeout(() => dismiss(id), 3600);
      timersRef.current.set(id, timer);
    },
    [dismiss],
  );

  useEffect(
    () => () => {
      timersRef.current.forEach((timer) => clearTimeout(timer));
      timersRef.current.clear();
    },
    [],
  );

  const value = useMemo(() => push, [push]);

  return (
    <ToastContext.Provider value={value}>
      {children}
      {typeof document !== 'undefined'
        ? createPortal(
            <div className="aw-toasts" role="region" aria-label="Status messages" aria-live="polite">
              {items.map((item) => {
                const Icon =
                  item.tone === 'success'
                    ? CheckCircle2
                    : item.tone === 'error'
                      ? XCircle
                      : Info;
                return (
                  <div key={item.id} className={`aw-toast aw-toast-${item.tone}`}>
                    <Icon size={15} aria-hidden="true" />
                    <span>{item.message}</span>
                    <button
                      type="button"
                      className="aw-toast-close"
                      aria-label="Dismiss message"
                      onClick={() => dismiss(item.id)}
                    >
                      <X size={13} aria-hidden="true" />
                    </button>
                  </div>
                );
              })}
            </div>,
            document.body,
          )
        : null}
    </ToastContext.Provider>
  );
};

export function useToast(): ToastFn {
  return useContext(ToastContext);
}

/* ── Buttons ──────────────────────────────────────────────────────────────── */

export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger';
export type ButtonSize = 'sm' | 'md';

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  icon?: LucideIcon;
}

export const Button: React.FC<ButtonProps> = ({
  variant = 'secondary',
  size = 'md',
  icon: Icon,
  children,
  className,
  type = 'button',
  ...rest
}) => (
  <button
    type={type}
    className={`aw-btn aw-btn-${variant} aw-btn-${size}${className ? ` ${className}` : ''}`}
    {...rest}
  >
    {Icon ? <Icon size={size === 'sm' ? 14 : 15} aria-hidden="true" /> : null}
    {children !== undefined && children !== null ? <span>{children}</span> : null}
  </button>
);

export interface IconButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  label: string;
  icon: LucideIcon;
  iconSize?: number;
  active?: boolean;
  tone?: 'ghost' | 'secondary' | 'danger';
}

export const IconButton: React.FC<IconButtonProps> = ({
  label,
  icon: Icon,
  iconSize = 16,
  active = false,
  tone = 'ghost',
  className,
  type = 'button',
  ...rest
}) => (
  <button
    type={type}
    aria-label={label}
    title={label}
    className={`aw-icon-btn aw-icon-btn-${tone}${active ? ' is-active' : ''}${className ? ` ${className}` : ''}`}
    {...rest}
  >
    <Icon size={iconSize} aria-hidden="true" />
  </button>
);

/* ── Badges / toggles ─────────────────────────────────────────────────────── */

export type BadgeTone =
  | 'neutral'
  | 'dark'
  | 'success'
  | 'warning'
  | 'danger'
  | 'info'
  | 'outline';

export const Badge: React.FC<{
  tone?: BadgeTone;
  children: React.ReactNode;
  dot?: boolean;
  className?: string;
}> = ({ tone = 'neutral', children, dot = false, className }) => (
  <span className={`aw-badge aw-badge-${tone}${className ? ` ${className}` : ''}`}>
    {dot ? <i className="aw-badge-dot" aria-hidden="true" /> : null}
    {children}
  </span>
);

export const Toggle: React.FC<{
  checked: boolean;
  onChange: (next: boolean) => void;
  label: string;
  disabled?: boolean;
}> = ({ checked, onChange, label, disabled = false }) => (
  <button
    type="button"
    role="switch"
    aria-checked={checked}
    aria-label={label}
    disabled={disabled}
    className={`aw-toggle${checked ? ' is-on' : ''}`}
    onClick={() => onChange(!checked)}
  >
    <span className="aw-toggle-thumb" aria-hidden="true" />
  </button>
);

/* ── Overlays: modal + drawer ─────────────────────────────────────────────── */

function useOverlayBehaviour(open: boolean, onClose: () => void) {
  const panelRef = useRef<HTMLDivElement | null>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;

  useEffect(() => {
    if (!open) return undefined;
    const previous = document.activeElement as HTMLElement | null;
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation();
        closeRef.current();
      }
    };
    document.addEventListener('keydown', handleKey);
    const focusTimer = setTimeout(() => panelRef.current?.focus(), 0);
    return () => {
      document.removeEventListener('keydown', handleKey);
      clearTimeout(focusTimer);
      if (previous && typeof previous.focus === 'function' && document.contains(previous)) {
        previous.focus();
      }
    };
  }, [open]);

  return panelRef;
}

export interface ModalProps {
  open: boolean;
  title: string;
  description?: string;
  eyebrow?: string;
  onClose: () => void;
  children: React.ReactNode;
  footer?: React.ReactNode;
  size?: 'sm' | 'md' | 'lg';
}

export const Modal: React.FC<ModalProps> = ({
  open,
  title,
  description,
  eyebrow,
  onClose,
  children,
  footer,
  size = 'md',
}) => {
  const titleId = useId();
  const descriptionId = useId();
  const panelRef = useOverlayBehaviour(open, onClose);

  if (!open || typeof document === 'undefined') return null;

  return createPortal(
    <div
      className="aw-overlay"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        ref={panelRef}
        className={`aw-modal aw-modal-${size}`}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={description ? descriptionId : undefined}
        tabIndex={-1}
      >
        <header className="aw-modal-head">
          <div>
            {eyebrow ? <span className="aw-overline">{eyebrow}</span> : null}
            <h2 id={titleId}>{title}</h2>
            {description ? (
              <p id={descriptionId} className="aw-modal-desc">
                {description}
              </p>
            ) : null}
          </div>
          <IconButton label="Close dialog" icon={X} onClick={onClose} />
        </header>
        <div className="aw-modal-body">{children}</div>
        {footer ? <footer className="aw-modal-foot">{footer}</footer> : null}
      </div>
    </div>,
    document.body,
  );
};

export interface DrawerProps {
  open: boolean;
  title: string;
  subtitle?: string;
  eyebrow?: string;
  onClose: () => void;
  children: React.ReactNode;
  footer?: React.ReactNode;
  width?: string;
}

export const Drawer: React.FC<DrawerProps> = ({
  open,
  title,
  subtitle,
  eyebrow,
  onClose,
  children,
  footer,
  width,
}) => {
  const titleId = useId();
  const panelRef = useOverlayBehaviour(open, onClose);

  if (!open || typeof document === 'undefined') return null;

  return createPortal(
    <div
      className="aw-overlay aw-overlay-drawer"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <aside
        ref={panelRef}
        className="aw-drawer"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        style={width ? { width } : undefined}
      >
        <header className="aw-drawer-head">
          <div className="aw-drawer-head-text">
            {eyebrow ? <span className="aw-overline">{eyebrow}</span> : null}
            <h2 id={titleId}>{title}</h2>
            {subtitle ? <p>{subtitle}</p> : null}
          </div>
          <IconButton label="Close panel" icon={X} onClick={onClose} />
        </header>
        <div className="aw-drawer-body">{children}</div>
        {footer ? <footer className="aw-drawer-foot">{footer}</footer> : null}
      </aside>
    </div>,
    document.body,
  );
};

/* ── Form field ───────────────────────────────────────────────────────────── */

export const FormField: React.FC<{
  label: string;
  hint?: string;
  children: React.ReactNode;
}> = ({ label, hint, children }) => (
  <label className="aw-field">
    <span className="aw-field-label">{label}</span>
    {children}
    {hint ? <span className="aw-field-hint">{hint}</span> : null}
  </label>
);

/* ── Layout primitives ────────────────────────────────────────────────────── */

export const ViewHeader: React.FC<{
  eyebrow?: string;
  title: string;
  description?: React.ReactNode;
  actions?: React.ReactNode;
}> = ({ eyebrow, title, description, actions }) => (
  <header className="aw-view-head">
    <div className="aw-view-head-text">
      {eyebrow ? <span className="aw-overline">{eyebrow}</span> : null}
      <h1>{title}</h1>
      {description ? <p>{description}</p> : null}
    </div>
    {actions ? <div className="aw-view-actions">{actions}</div> : null}
  </header>
);

export const StatCard: React.FC<{
  label: string;
  value: React.ReactNode;
  hint?: React.ReactNode;
  icon?: LucideIcon;
  delta?: string;
  deltaTone?: 'up' | 'down' | 'neutral';
}> = ({ label, value, hint, icon: Icon, delta, deltaTone = 'neutral' }) => (
  <div className="aw-stat-card">
    <div className="aw-stat-top">
      <span className="aw-stat-label">{label}</span>
      {Icon ? (
        <span className="aw-stat-icon" aria-hidden="true">
          <Icon size={15} />
        </span>
      ) : null}
    </div>
    <div className="aw-stat-value">{value}</div>
    {hint || delta ? (
      <div className="aw-stat-foot">
        {delta ? <span className={`aw-stat-delta is-${deltaTone}`}>{delta}</span> : null}
        {hint ? <span className="aw-stat-hint">{hint}</span> : null}
      </div>
    ) : null}
  </div>
);

export interface ChipOption {
  id: string;
  label: string;
  count?: number;
}

export const FilterChips: React.FC<{
  options: ChipOption[];
  value: string;
  onChange: (id: string) => void;
  label: string;
}> = ({ options, value, onChange, label }) => (
  <div className="aw-chips" role="group" aria-label={label}>
    {options.map((option) => (
      <button
        key={option.id}
        type="button"
        aria-pressed={value === option.id}
        className={`aw-chip${value === option.id ? ' is-active' : ''}`}
        onClick={() => onChange(option.id)}
      >
        {option.label}
        {option.count !== undefined ? (
          <span className="aw-chip-count">{option.count}</span>
        ) : null}
      </button>
    ))}
  </div>
);

export const SearchField: React.FC<{
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  label?: string;
  className?: string;
}> = ({ value, onChange, placeholder = 'Search…', label, className }) => (
  <div className={`aw-search-field${className ? ` ${className}` : ''}`}>
    <Search size={15} aria-hidden="true" />
    <input
      type="text"
      value={value}
      placeholder={placeholder}
      aria-label={label ?? placeholder}
      onChange={(event) => onChange(event.target.value)}
    />
    {value ? (
      <button
        type="button"
        className="aw-search-clear"
        aria-label="Clear search"
        onClick={() => onChange('')}
      >
        <X size={13} aria-hidden="true" />
      </button>
    ) : null}
  </div>
);

export const EmptyBlock: React.FC<{
  icon: LucideIcon;
  title: string;
  body?: string;
  action?: React.ReactNode;
}> = ({ icon: Icon, title, body, action }) => (
  <div className="aw-empty">
    <span className="aw-empty-icon" aria-hidden="true">
      <Icon size={20} />
    </span>
    <h3>{title}</h3>
    {body ? <p>{body}</p> : null}
    {action ? <div className="aw-empty-action">{action}</div> : null}
  </div>
);

/* ── Agent mark ───────────────────────────────────────────────────────────── */

const AGENT_ICONS: Record<string, LucideIcon> = {
  main: Sparkles,
  research: Search,
  coding: Code2,
  ops: Activity,
};

export const AgentMark: React.FC<{
  agentId: string;
  agents?: AgentConfig[];
  size?: 'xs' | 'sm' | 'md' | 'lg';
}> = ({ agentId, agents = SEED_AGENTS, size = 'md' }) => {
  const agent = agents.find((item) => item.id === agentId);
  const Icon = AGENT_ICONS[agentId] ?? Sparkles;
  const accent = agent?.accent ?? AGENT_ACCENTS[agentId] ?? '#111111';
  const iconSize = size === 'xs' ? 10 : size === 'sm' ? 13 : size === 'md' ? 16 : 20;
  return (
    <span
      className={`aw-agent-mark aw-agent-mark-${size}`}
      style={{ backgroundColor: accent }}
      aria-hidden="true"
    >
      <Icon size={iconSize} />
    </span>
  );
};

/* ── Sparkline ────────────────────────────────────────────────────────────── */

export const Sparkline: React.FC<{
  data: number[];
  width?: number;
  height?: number;
  fill?: boolean;
  className?: string;
}> = ({ data, width = 120, height = 34, fill = true, className }) => {
  if (!data || data.length < 2) return null;
  const max = Math.max(...data);
  const min = Math.min(...data);
  const range = max - min || 1;
  const pad = 2;
  const innerW = width - pad * 2;
  const innerH = height - pad * 2;
  const points = data.map((value, index) => {
    const x = pad + (index / (data.length - 1)) * innerW;
    const y = pad + innerH - ((value - min) / range) * innerH;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  const line = points.join(' ');
  const area = `${pad},${height - pad} ${line} ${width - pad},${height - pad}`;
  return (
    <svg
      className={`aw-sparkline${className ? ` ${className}` : ''}`}
      viewBox={`0 0 ${width} ${height}`}
      width={width}
      height={height}
      preserveAspectRatio="none"
      aria-hidden="true"
      focusable="false"
    >
      {fill ? <polygon points={area} fill="currentColor" opacity="0.1" /> : null}
      <polyline
        points={line}
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
};

/* ── Clipboard + download helpers ─────────────────────────────────────────── */

export async function copyText(text: string): Promise<boolean> {
  try {
    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    /* fall through to the legacy path */
  }
  try {
    if (typeof document === 'undefined') return false;
    const area = document.createElement('textarea');
    area.value = text;
    area.style.position = 'fixed';
    area.style.opacity = '0';
    document.body.appendChild(area);
    area.select();
    const ok =
      typeof document.execCommand === 'function' ? document.execCommand('copy') : false;
    area.remove();
    return ok;
  } catch {
    return false;
  }
}

export function downloadTextFile(
  filename: string,
  content: string,
  mime = 'text/plain;charset=utf-8',
): boolean {
  try {
    if (
      typeof document === 'undefined' ||
      typeof URL === 'undefined' ||
      typeof URL.createObjectURL !== 'function'
    ) {
      return false;
    }
    const blob = new Blob([content], { type: mime });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = filename;
    anchor.style.display = 'none';
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(url), 0);
    return true;
  } catch {
    return false;
  }
}

/* Re-exported icons convenient for views. */
export { AlertTriangle };
