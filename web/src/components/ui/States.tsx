import React from 'react';
import { AlertTriangle, Inbox, Loader2 } from 'lucide-react';

/**
 * One consistent treatment for the three states every data page needs.
 *
 * Before this, each page invented its own markup: `Projects` used
 * `.skeleton-card` (defined only in Dashboard.css, so it was zero-height on a
 * deep link), `Conversations` used `.skeleton-conv`, and error states were a
 * `console.error` with the previous frame left on screen.
 */

interface PageHeaderProps {
  title: string;
  subtitle?: string;
  actions?: React.ReactNode;
}

export const PageHeader: React.FC<PageHeaderProps> = ({ title, subtitle, actions }) => (
  <header className="nx-page-header">
    <div className="nx-page-header-text">
      <h1>{title}</h1>
      {subtitle && <p>{subtitle}</p>}
    </div>
    {actions && <div className="nx-page-header-actions">{actions}</div>}
  </header>
);

interface LoadingProps {
  label?: string;
  rows?: number;
}

/** Skeleton rows with a real shimmer that is not tied to a page stylesheet. */
export const LoadingState: React.FC<LoadingProps> = ({ label = 'Loading', rows = 3 }) => (
  <div className="nx-state" role="status" aria-live="polite" aria-label={label}>
    <div className="nx-skeleton-rows">
      {Array.from({ length: rows }).map((_, index) => (
        <div key={index} className="nx-skeleton nx-skeleton-row" />
      ))}
    </div>
    <span className="nx-state-caption">{label}…</span>
  </div>
);

interface ErrorProps {
  title?: string;
  message: string;
  onRetry?: () => void;
}

export const ErrorState: React.FC<ErrorProps> = ({
  title = 'Could not load this page',
  message,
  onRetry,
}) => (
  <div className="nx-state nx-state--error" role="alert">
    <span className="nx-state-icon" aria-hidden="true">
      <AlertTriangle size={18} />
    </span>
    <div>
      <h3>{title}</h3>
      <p>{message}</p>
    </div>
    {onRetry && (
      <button type="button" className="nx-btn" onClick={onRetry}>
        Retry
      </button>
    )}
  </div>
);

interface EmptyProps {
  title: string;
  description?: string;
  action?: React.ReactNode;
  icon?: React.ReactNode;
}

export const EmptyState: React.FC<EmptyProps> = ({ title, description, action, icon }) => (
  <div className="nx-state nx-state--empty">
    <span className="nx-state-icon" aria-hidden="true">
      {icon ?? <Inbox size={18} />}
    </span>
    <div className="nx-state-text">
      <h3>{title}</h3>
      {description && <p>{description}</p>}
    </div>
    {action && <div className="nx-state-action">{action}</div>}
  </div>
);

/** Small inline spinner for buttons and rows. */
export const Spinner: React.FC<{ label?: string }> = ({ label = 'Working' }) => (
  <Loader2 size={15} className="nx-spin" aria-label={label} />
);

interface NoticeProps {
  tone?: 'info' | 'success' | 'warning' | 'danger';
  children: React.ReactNode;
  onDismiss?: () => void;
}

/** Inline feedback. Used where Settings used to print invented success copy. */
export const Notice: React.FC<NoticeProps> = ({ tone = 'info', children, onDismiss }) => (
  <div className={`nx-notice nx-notice--${tone}`} role={tone === 'danger' ? 'alert' : 'status'}>
    <span>{children}</span>
    {onDismiss && (
      <button type="button" className="nx-notice-dismiss" onClick={onDismiss} aria-label="Dismiss">
        ×
      </button>
    )}
  </div>
);
