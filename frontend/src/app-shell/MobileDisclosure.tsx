import { useSyncExternalStore, type ReactNode } from 'react';

const compact = window.matchMedia('(max-width: 760px)');

function subscribe(notify: () => void) {
  compact.addEventListener('change', notify);
  return () => compact.removeEventListener('change', notify);
}

export function MobileDisclosure({ label, children }: { label: string; children: ReactNode }) {
  const isCompact = useSyncExternalStore(subscribe, () => compact.matches);
  if (!isCompact) return <>{children}</>;

  return <details className="mobile-disclosure">
    <summary>{label}</summary>
    <div className="mobile-disclosure-content">{children}</div>
  </details>;
}
