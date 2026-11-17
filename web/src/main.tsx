/**
 * Workplace OS entry point.
 *
 * `App.css` is imported here only — it used to be imported by both `main.tsx`
 * and `App.tsx`, which duplicated the base layer and made cascade order depend
 * on module evaluation.
 */

import React from 'react';
import ReactDOM from 'react-dom/client';
import App from './App';
import './App.css';

// Explicit theme only: never follow the OS preference implicitly, otherwise
// the shell and the chat surface disagree on dark-mode machines.
try {
  const stored = localStorage.getItem('nexus_theme');
  document.documentElement.dataset.theme = stored === 'dark' ? 'dark' : 'light';
} catch {
  document.documentElement.dataset.theme = 'light';
}

const rootElement = document.getElementById('root');
if (!rootElement) throw new Error('Root element #root is missing from index.html');

ReactDOM.createRoot(rootElement).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
