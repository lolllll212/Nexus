/**
 * Error boundary for the routed app.
 *
 * The enterprise tree had none: a single render error (for example
 * `org.name[0].toUpperCase()` on an empty name) unmounted the whole app and
 * left a blank page with only a console trace.
 */

import React from 'react';

interface Props {
  children: React.ReactNode;
  /** Optional label shown in the fallback ("Dashboard failed to render"). */
  label?: string;
}

interface State {
  error: Error | null;
  info: string | null;
}

export class ErrorBoundary extends React.Component<Props, State> {
  state: State = { error: null, info: null };

  static getDerivedStateFromError(error: Error): Partial<State> {
    return { error };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo): void {
    this.setState({ info: info.componentStack ?? null });
    // Keep the trace available for the report-a-bug flow without hiding the UI.
    console.error('[Nexus] render error', error, info.componentStack);
  }

  private reset = (): void => {
    this.setState({ error: null, info: null });
  };

  private reload = (): void => {
    window.location.reload();
  };

  private copyReport = async (): Promise<void> => {
    const { error, info } = this.state;
    const report = [
      `# Nexus UI error`,
      `url: ${window.location.href}`,
      `time: ${new Date().toISOString()}`,
      '',
      error ? `${error.name}: ${error.message}` : 'unknown error',
      '',
      error?.stack ?? '',
      '',
      info ?? '',
    ].join('\n');

    try {
      await navigator.clipboard.writeText(report);
    } catch {
      console.log(report);
    }
  };

  render(): React.ReactNode {
    const { error, info } = this.state;
    if (!error) return this.props.children;

    return (
      <div className="nx-error-page" role="alert">
        <div className="nx-error-card">
          <span className="nx-error-mark" aria-hidden="true">
            !
          </span>
          <div>
            <h1>{this.props.label ? `${this.props.label} hit an error` : 'Something broke on this screen'}</h1>
            <p className="nx-error-message">{error.message || 'Unknown error'}</p>
            <p className="nx-error-hint">
              The rest of the app is still running. Retry this view, or copy the details and file a
              report.
            </p>
          </div>

          <div className="nx-error-actions">
            <button type="button" className="nx-btn nx-btn--primary" onClick={this.reset}>
              Retry view
            </button>
            <button type="button" className="nx-btn" onClick={this.reload}>
              Reload app
            </button>
            <button type="button" className="nx-btn nx-btn--quiet" onClick={() => void this.copyReport()}>
              Copy details
            </button>
          </div>

          {info && (
            <details className="nx-error-details">
              <summary>Stack trace</summary>
              <pre>{error.stack}</pre>
              <pre>{info}</pre>
            </details>
          )}
        </div>
      </div>
    );
  }
}

export default ErrorBoundary;
