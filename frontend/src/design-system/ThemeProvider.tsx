import React, { createContext, useCallback, useContext, useLayoutEffect, useMemo, useState } from 'react';

export type ThemeName = 'premium' | 'noir';
const STORAGE_KEY = 'verbatrail.design.theme';
function readTheme(key: string, fallback: ThemeName): ThemeName {
  try {
    const saved = window.localStorage.getItem(key);
    return saved === 'noir' || saved === 'premium' ? saved : fallback;
  } catch { return fallback; }
}
interface ThemeContextValue { theme: ThemeName; toggleTheme: () => void }
const ThemeContext = createContext<ThemeContextValue | null>(null);

export const ThemeProvider: React.FC<React.PropsWithChildren> = ({ children }) => {
  const [phonePreview] = useState(() => window.frameElement?.classList.contains('phone-preview-screen') ||
    new URLSearchParams(window.location.search).get('preview') === 'phone');
  const key = phonePreview ? `${STORAGE_KEY}.phone-preview` : STORAGE_KEY;
  const [theme, setTheme] = useState<ThemeName>(() => readTheme(key, phonePreview ? 'noir' : 'premium'));
  useLayoutEffect(() => { document.documentElement.dataset.theme = theme; }, [theme]);
  const toggleTheme = useCallback(() => {
    const next: ThemeName = theme === 'premium' ? 'noir' : 'premium';
    setTheme(next);
    try { window.localStorage.setItem(key, next); } catch { /* Theme still changes for this page. */ }
  }, [key, theme]);
  const value = useMemo(() => ({ theme, toggleTheme }), [theme, toggleTheme]);
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
};

export function useTheme(): ThemeContextValue {
  const value = useContext(ThemeContext);
  if (!value) throw new Error('useTheme must be used within ThemeProvider');
  return value;
}
