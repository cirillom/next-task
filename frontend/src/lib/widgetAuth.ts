import { writable } from 'svelte/store';

export const compact = typeof location !== 'undefined' && /^\/phonebox\/?$/.test(location.pathname);
const storageKey = 'next-task-widget-token';
let saved: string | null = null;
try { if (compact) saved = localStorage.getItem(storageKey); }
catch { /* Embedded browsers may block storage; the in-memory token still works. */ }

export const widgetToken = writable<string | null>(saved);
widgetToken.subscribe(token => {
  if (!compact) return;
  try {
    if (token) localStorage.setItem(storageKey, token);
    else localStorage.removeItem(storageKey);
  } catch { /* Keep the token in memory when storage is unavailable. */ }
});
