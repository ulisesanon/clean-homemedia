// Shared app state: who is logged in, their settings, toasts, and navigation.
import { useEffect, useState } from '../vendor/preact-htm.js';

const listeners = new Set();
export const state = {
  me: null,          // body of GET /api/me, or null when not logged in
  sessionGeneration: 0,
  savingSettings: false,
  toasts: [],        // [{id, text, tone}]
};
function emit() { for (const fn of listeners) fn(); }
export function setState(patch) { Object.assign(state, patch); emit(); }

export function setSession(me) {
  setState({ me, sessionGeneration: state.sessionGeneration + 1, savingSettings: false });
}

/** Re-render a component whenever shared state changes. */
export function useStore() {
  const [, force] = useState(0);
  useEffect(() => {
    const fn = () => force((n) => n + 1);
    listeners.add(fn);
    return () => listeners.delete(fn);
  }, []);
  return state;
}

// ---- Toasts (shown at the top, disappear on their own) ----------------------
let toastId = 0;
export function toast(text, tone = 'ok') {
  const id = ++toastId;
  setState({ toasts: [...state.toasts, { id, text, tone }].slice(-3) });
  setTimeout(() => setState({ toasts: state.toasts.filter((t) => t.id !== id) }), 3200);
}

// ---- Settings: apply the ones that change the whole page --------------------
export function applySettings(settings = {}) {
  const root = document.documentElement;
  root.classList.toggle('larger-text', !!settings.larger_text);
  root.classList.toggle('reduce-motion', !!settings.reduce_motion);
}

// ---- Remember the last profile on this device -------------------------------
const LAST_KEY = 'hm-last-profile';
// Another tab on this device logged in as someone else (or logged out). The
// login cookie is shared between tabs, so this tab must stop and start over.
export let sessionChangedElsewhere = false;
window.addEventListener('storage', (e) => {
  if (e.key !== LAST_KEY && e.key !== null) return;
  let id = null;
  try { id = JSON.parse(e.newValue || 'null')?.id ?? null; } catch { /* ignore */ }
  const mine = state.me && state.me.profile.id;
  if (!mine || id === mine) return;
  sessionChangedElsewhere = true; // stops this tab saving progress for the wrong profile
  location.reload();              // start over as whoever is logged in now
});
const LONG_AWAY_MS = 14 * 24 * 60 * 60 * 1000; // show the picker again after 2 weeks away
export function rememberProfile(id) {
  try { localStorage.setItem(LAST_KEY, JSON.stringify({ id, at: Date.now() })); } catch { /* private mode */ }
}
export function forgetProfile() {
  try { localStorage.removeItem(LAST_KEY); } catch { /* ignore */ }
}
export function profileStillFresh(id) {
  try {
    const last = JSON.parse(localStorage.getItem(LAST_KEY) || 'null');
    return !!last && last.id === id && Date.now() - last.at < LONG_AWAY_MS;
  } catch { return false; }
}

// ---- Navigation (address looks like  /#/library?genre=Comedy) ---------------
const pendingReplacements = [];
export function go(path, { replace = false } = {}) {
  const hash = '#' + path;
  const oldURL = location.href;
  const newURL = new URL(hash, oldURL).href;
  if (oldURL === newURL) return;
  if (replace) {
    pendingReplacements.push({ oldURL, newURL });
    location.replace(hash);
  } else location.hash = hash;
}
// A rough record of the screens visited in this tab, so Back knows whether
// there is an app screen to return to.
const visited = [location.hash];
window.addEventListener('hashchange', ({ oldURL, newURL }) => {
  const hash = new URL(newURL).hash;
  const pending = pendingReplacements[0];
  if (pending && pending.oldURL === oldURL && pending.newURL === newURL) {
    pendingReplacements.shift();
    visited[visited.length - 1] = hash;
  } else if (visited.length > 1 && visited[visited.length - 2] === hash) visited.pop();
  else visited.push(hash);
});
export function canGoBack() { return visited.length > 1; }
/** Go back if there is somewhere in the app to go back to, else to `fallback`. */
export function back(fallback = '/') {
  if (canGoBack()) history.back();
  else go(fallback, { replace: true });
}
