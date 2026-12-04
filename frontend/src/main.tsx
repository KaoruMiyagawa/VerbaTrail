import React from 'react';
import ReactDOM from 'react-dom/client';
import { App } from './App';
import { ErrorBoundary } from './app-shell/ErrorBoundary';
import { ThemeProvider } from './design-system/ThemeProvider';
import './design-system/tokens.css';
import './app-shell/mobile.css';
import './app-shell/study-journal.css';

const rootElement = document.getElementById('root');
if (!rootElement) {
  throw new Error('Failed to locate #root container element in index.html');
}

const showPhonePreview = /^\/mobile-preview\/?$/.test(window.location.pathname);

ReactDOM.createRoot(rootElement).render(
  <React.StrictMode>
    {showPhonePreview ? (
      <main className="phone-preview" aria-label="VerbaTrail 手机尺寸预览">
        <iframe className="phone-preview-screen" src="/?preview=phone" title="VerbaTrail 移动版" />
      </main>
    ) : <ThemeProvider>
      <ErrorBoundary><App /></ErrorBoundary>
    </ThemeProvider>}
  </React.StrictMode>,
);
