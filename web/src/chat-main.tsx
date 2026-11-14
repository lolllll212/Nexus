import React, { Component, type ErrorInfo, type ReactNode } from 'react';
import ReactDOM from 'react-dom/client';
import { ChatAppModern } from './chat/ChatAppModern';
import './chat/ChatStyles.css';

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
  error: Error | null;
}

class ChatErrorBoundary extends Component<Props, State> {
  declare props: Props;

  public state: State = {
    hasError: false,
    error: null,
  };

  public static getDerivedStateFromError(error: Error): State {
    return { hasError: true, error };
  }

  public componentDidCatch(error: Error, errorInfo: ErrorInfo) {
    console.error('Uncaught error in Nexus Chat:', error, errorInfo);
  }

  public render() {
    if (this.state.hasError) {
      return (
        <div className="chat-app" style={{display: 'flex', alignItems: 'center', justifyContent: 'center', minHeight: '100vh', padding: '24px'}}>
          <div className="glass-panel" style={{maxWidth: '480px', width: '100%', padding: '32px', textAlign: 'center', borderRadius: '16px'}}>
            <div style={{fontSize: '48px', marginBottom: '16px'}}>⚠️</div>
            <h1 style={{fontSize: '20px', fontWeight: '700', color: 'var(--chat-text-primary)', marginBottom: '12px'}}>
              Nexus Chat hit a rendering error
            </h1>
            <p style={{fontSize: '14px', color: 'var(--chat-text-secondary)', marginBottom: '24px', lineHeight: '1.6'}}>
              {this.state.error?.message || 'An unexpected error occurred while rendering the chat workspace.'}
            </p>
            <div style={{display: 'flex', gap: '12px', justifyContent: 'center', flexWrap: 'wrap'}}>
              <button
                onClick={() => window.location.reload()}
                className="btn-primary"
                style={{padding: '12px 24px', fontSize: '14px'}}
              >
                Reload chat
              </button>
              <a
                href="/"
                className="btn-secondary"
                style={{padding: '12px 24px', fontSize: '14px', textDecoration: 'none'}}
              >
                Open Workplace OS
              </a>
            </div>
          </div>
        </div>
      );
    }

    return this.props.children;
  }
}

ReactDOM.createRoot(document.getElementById('root') as HTMLElement).render(
  <React.StrictMode>
    <ChatErrorBoundary>
      <ChatAppModern />
    </ChatErrorBoundary>
  </React.StrictMode>,
);
