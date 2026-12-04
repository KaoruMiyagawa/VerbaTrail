import { type CSSProperties, type MouseEvent, type ReactNode } from 'react';
import { WORKSPACE_PATHS, type WorkspaceId } from './navigation';

const destinations = [
  { id: 'home', label: '首页', icon: <path d="m3 10 9-7 9 7v10H5a2 2 0 0 1-2-2Zm6 10v-6h6v6" /> },
  { id: 'discover', label: 'Discover', icon: <><circle cx="12" cy="12" r="9" /><path d="m15.5 8.5-2 5-5 2 2-5Z" /></> },
  { id: 'agent-study', label: 'Agent 学习', icon: <path d="M12 2c0 6 4 10 10 10-6 0-10 4-10 10 0-6-4-10-10-10 6 0 10-4 10-10Z" /> },
  { id: 'review', label: '复习', icon: <path d="M3 11a9 9 0 1 1 2 7m-2-7V5m0 6h6m3-3v5l3 2" /> },
  { id: 'profile', label: '档案', icon: <><circle cx="12" cy="7.5" r="3.5" /><path d="M4 21v-2a5 5 0 0 1 5-5h6a5 5 0 0 1 5 5v2" /></> },
] as const satisfies ReadonlyArray<{ id: WorkspaceId; label: string; icon: ReactNode }>;

export function MobileNavigation({ workspace, onNavigate }: {
  workspace: WorkspaceId;
  onNavigate: (workspace: WorkspaceId) => void;
}) {
  const current = destinations.findIndex(item => item.id === workspace);
  const discoverIndex = destinations.findIndex(item => item.id === 'discover');
  const activeIndex = current < 0 && workspace !== 'model-settings' ? discoverIndex : current;

  function follow(event: MouseEvent<HTMLAnchorElement>, id: WorkspaceId) {
    if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    onNavigate(id);
    if (window.location.pathname === WORKSPACE_PATHS[id]) window.scrollTo(0, 0);
  }

  return <div className="mobile-navigation">
    <nav aria-label="手机导航" className="mobile-tab-bar"
      style={{ '--mobile-active-tab': activeIndex } as CSSProperties} data-selected={activeIndex >= 0}>
      {destinations.map(({ id, label, icon }, index) => (
        <a key={id} className={`mobile-tab${activeIndex === index ? ' active' : ''}`}
          href={WORKSPACE_PATHS[id]} aria-current={workspace === id ? 'page' : activeIndex === index ? 'location' : undefined}
          onClick={event => follow(event, id)}>
          <span className="mobile-tab-icon"><svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor"
            strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round">{icon}</svg></span>
          <span>{label}</span>
        </a>
      ))}
    </nav>
  </div>;
}
