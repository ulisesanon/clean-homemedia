// Starts the app: checks who is logged in, then shows the right screen for the
// address (e.g. #/title/vi1a2b) and keeps the tab bar in sync.
import { html, render, useEffect, useState } from '../vendor/preact-htm.js';
import { api, demo } from './api.js';
import { applySettings, back, canGoBack, go, profileStillFresh, rememberProfile, setSession, useStore, state } from './store.js';
import { Icon, Offline, Toasts, SkeletonHome } from './ui.js';
import { WhoScreen } from './screens/who.js';
import { HomeScreen } from './screens/home.js';
import { LibraryScreen } from './screens/library.js';
import { TitleScreen } from './screens/title.js';
import { PlayerScreen } from './screens/player.js';
import { ProfileScreen, SoonScreen } from './screens/profile.js';

function parseRoute() {
  const raw = location.hash.replace(/^#/, '') || '/';
  const [path, qs = ''] = raw.split('?');
  const parts = path.split('/').filter(Boolean);
  let id = null;
  if (parts[1]) {
    try { id = decodeURIComponent(parts[1]); } catch { id = null; } // broken link (bad % code): treat as no id → Home
  }
  return { name: parts[0] || 'home', id, query: new URLSearchParams(qs), key: raw };
}

const FULL_SCREEN = new Set(['title', 'play', 'who']); // no tab bar on these
const TABS = [
  { name: 'home', label: 'Home', icon: 'home', href: '#/' },
  { name: 'search', label: 'Search', icon: 'search', href: '#/search' },
  { name: 'library', label: 'Library', icon: 'library', href: '#/library' },
  { name: 'profile', label: 'Profile', icon: 'profile', href: '#/profile' },
];

function TabBar({ current, me }) {
  return html`<nav class="tabbar" aria-label="Main">
    ${TABS.map((t) => html`<a href=${t.href} class="tab" aria-current=${current === t.name ? 'page' : undefined}>
      ${t.icon === 'profile' && me
        ? html`<span class="tab-avatar" style=${`--avatar:${me.profile.color}`} aria-hidden="true">${me.profile.name.charAt(0).toUpperCase()}</span>`
        : html`<${Icon} name=${t.icon} size=${24} />`}
      <span>${t.label}</span>
    </a>`)}
  </nav>`;
}

function App() {
  const { me } = useStore();
  const [route, setRoute] = useState(parseRoute);
  const [boot, setBoot] = useState('loading'); // loading | ready | offline

  useEffect(() => {
    const onHash = () => setRoute(parseRoute());
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);

  // Who is logged in on this device?
  const start = async () => {
    setBoot('loading');
    try {
      const meBody = await api.me();
      applySettings(meBody.settings);
      setSession(meBody);
      if (profileStillFresh(meBody.profile.id)) rememberProfile(meBody.profile.id);
      else go('/who', { replace: true }); // long time away
      setBoot('ready');
    } catch (err) {
      if (err.offline) return setBoot('offline');
      setSession(null);
      if (parseRoute().name !== 'who') go('/who', { replace: true });
      setBoot('ready');
    }
  };
  useEffect(() => { start(); }, []);

  // Not logged in: only the picker is allowed.
  useEffect(() => {
    if (boot === 'ready' && !me && route.name !== 'who') go('/who', { replace: true });
  }, [boot, me, route.name]);

  if (boot === 'offline') return html`<main class="screen"><${Offline} onRetry=${start} /></main>`;
  if (boot === 'loading') return html`<main class="screen pad-top"><${SkeletonHome} /></main>`;

  let screen;
  const r = route;
  if (r.name === 'who' || !me) screen = html`<${WhoScreen} />`;
  else if (r.name === 'home') screen = html`<${HomeScreen} />`;
  else if (r.name === 'library') screen = html`<${LibraryScreen} query=${r.query} />`;
  else if (r.name === 'title' && r.id) screen = html`<${TitleScreen} id=${r.id} />`;
  else if (r.name === 'play' && r.id) screen = html`<${PlayerScreen} id=${r.id} />`;
  else if (r.name === 'profile') screen = html`<${ProfileScreen} />`;
  else if (r.name === 'search') screen = html`<${SoonScreen} title="Search"
      text="Search by title, actor or director, and ask for things that aren’t here yet. For now, browse everything in the Library." />`;
  else screen = html`<${HomeScreen} />`;

  const withTabs = me && !FULL_SCREEN.has(r.name);
  return html`
    <div class=${'view ' + (withTabs ? 'has-tabs' : '')} key=${r.name + (r.id || '')}>${screen}</div>
    ${withTabs ? html`<${TabBar} current=${r.name} me=${me} />` : null}
    ${demo && withTabs ? html`<div class="demo-flag" title="Using built-in sample data. Add ?demo=off to the address to stop.">Demo</div>` : null}
  `;
}

const root = document.getElementById('app');
root.textContent = ''; // remove the placeholder shown while loading
render(html`<${App} />`, root);
render(html`<${Toasts} />`, document.getElementById('toasts'));

// ---- Backstop for profile changes made in another tab: when this tab comes
// back into view, ask the server who is logged in; if it's someone else (or
// nobody), start over so the previous profile's rows never stay on screen.
document.addEventListener('visibilitychange', async () => {
  if (document.visibilityState !== 'visible' || !state.me) return;
  const mine = state.me.profile.id;
  try {
    const now = await api.me();
    if (now.profile.id !== mine) location.reload();
  } catch (err) {
    if (err.status === 401) location.reload();
  }
});

// ---- Swipe from the left edge to go back (added when installed on the Home
// Screen, where iPhone doesn't provide it; Safari already does it in a tab).
const standalone = window.navigator.standalone || window.matchMedia('(display-mode: standalone)').matches;
if (standalone) {
  let sx = 0, sy = 0, tracking = false;
  window.addEventListener('touchstart', (e) => {
    const t = e.touches[0];
    tracking = t.clientX < 24 && canGoBack();
    sx = t.clientX; sy = t.clientY;
  }, { passive: true });
  window.addEventListener('touchend', (e) => {
    if (!tracking) return;
    tracking = false;
    const t = e.changedTouches[0];
    const dx = t.clientX - sx, dy = Math.abs(t.clientY - sy);
    if (dx > 70 && dy < dx * 0.6) back();
  }, { passive: true });
}

// ---- Keep a copy of the app on the device so the "Can't reach homemedia"
// screen still shows when the server is off. Needs HTTPS (or localhost).
if ('serviceWorker' in navigator && window.isSecureContext) {
  navigator.serviceWorker.register('sw.js').catch(() => {});
}
