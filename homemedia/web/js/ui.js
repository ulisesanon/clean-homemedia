// Building blocks shared by the screens.
import { html, useEffect, useRef, useState } from '../vendor/preact-htm.js';
import { go, useStore } from './store.js';
import { addedAgo, initial, left, percent } from './format.js';

// ---- Icons (simple line drawings, sized by the surrounding text) ------------
const PATHS = {
  play: html`<path d="M7 4.5v15a.8.8 0 0 0 1.2.7l12-7.5a.8.8 0 0 0 0-1.4l-12-7.5A.8.8 0 0 0 7 4.5z" fill="currentColor" stroke="none"/>`,
  pause: html`<rect x="6" y="4" width="4" height="16" rx="1.2" fill="currentColor" stroke="none"/><rect x="14" y="4" width="4" height="16" rx="1.2" fill="currentColor" stroke="none"/>`,
  back: html`<path d="M15 5l-7 7 7 7"/>`,
  close: html`<path d="M6 6l12 12M18 6L6 18"/>`,
  chevron: html`<path d="M9 5l7 7-7 7"/>`,
  chevronDown: html`<path d="M6 9l6 6 6-6"/>`,
  plus: html`<path d="M12 5v14M5 12h14"/>`,
  check: html`<path d="M5 12.5l4.5 4.5L19 7.5"/>`,
  download: html`<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>`,
  home: html`<path d="M4 10.5L12 4l8 6.5V20a1 1 0 0 1-1 1h-4.5v-6h-5v6H5a1 1 0 0 1-1-1z"/>`,
  search: html`<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>`,
  library: html`<rect x="3" y="5" width="18" height="14" rx="2.5"/><path d="M7.5 5v14M16.5 5v14"/>`,
  dice: html`<rect x="3" y="3" width="18" height="18" rx="4.5"/><circle cx="8" cy="8" r="1.3" fill="currentColor"/><circle cx="16" cy="8" r="1.3" fill="currentColor"/><circle cx="12" cy="12" r="1.3" fill="currentColor"/><circle cx="8" cy="16" r="1.3" fill="currentColor"/><circle cx="16" cy="16" r="1.3" fill="currentColor"/>`,
  airplay: html`<path d="M6 17H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1h16a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1h-2"/><path d="M12 15l5 6H7z" fill="currentColor"/>`,
  captions: html`<rect x="3" y="5" width="18" height="14" rx="2.5"/><path d="M7 13h4M13 13h4M7 16h6"/>`,
  rewind: html`<path d="M4 12a8 8 0 1 0 2.4-5.7"/><path d="M4 4v4h4"/><text x="12.4" y="15.6" font-size="7" font-weight="600" text-anchor="middle" fill="currentColor" stroke="none" font-family="IBM Plex Sans, sans-serif">10</text>`,
  forward: html`<path d="M20 12a8 8 0 1 1-2.4-5.7"/><path d="M20 4v4h-4"/><text x="11.6" y="15.6" font-size="7" font-weight="600" text-anchor="middle" fill="currentColor" stroke="none" font-family="IBM Plex Sans, sans-serif">10</text>`,
  wifiOff: html`<path d="M2 9a16 16 0 0 1 20 0"/><path d="M5.5 12.5a11 11 0 0 1 13 0"/><path d="M9 16a6 6 0 0 1 6 0"/><path d="M12 20h.01"/><path d="M3 3l18 18"/>`,
  film: html`<rect x="3" y="5" width="18" height="14" rx="2.5"/><path d="M7 5v14M17 5v14M12 9v6M9 12h6"/>`,
  alert: html`<circle cx="12" cy="12" r="9"/><path d="M12 7.5v5.5M12 16.5h.01"/>`,
  sliders: html`<path d="M4 7h10M18 7h2M4 17h4M12 17h8"/><circle cx="16" cy="7" r="2"/><circle cx="10" cy="17" r="2"/>`,
  minus: html`<path d="M5 12h14"/>`,
  lock: html`<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>`,
};
export function Icon({ name, size = 20, class: cls = '', stroke = 2 }) {
  return html`<svg class="icon ${cls}" width=${size} height=${size} viewBox="0 0 24 24" fill="none"
    stroke="currentColor" stroke-width=${stroke} stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${PATHS[name]}</svg>`;
}

export function Logo({ size = 'md' }) {
  return html`<div class="logo logo-${size}">home<span>media</span></div>`;
}

export function Avatar({ profile, size = 44, onClick, label }) {
  const style = `--avatar:${profile.color || 'var(--accent)'};--size:${size}px`;
  const inner = initial(profile.name);
  if (onClick) return html`<button class="avatar" style=${style} onClick=${onClick} aria-label=${label}>${inner}</button>`;
  return html`<div class="avatar" style=${style} aria-hidden="true">${inner}</div>`;
}

// ---- Artwork: an image when the server has one, else a coloured block ---------
/** Image that falls back to `fallback` content if it is missing or fails to load. */
export function Art({ src, alt = '', class: cls = '', fallback = null, eager = false }) {
  const [failed, setFailed] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const ref = useRef(null);
  useEffect(() => {
    setFailed(false);
    // Already loaded (e.g. from the cache) before the page noticed: show it now.
    const img = ref.current;
    setLoaded(!!(img && img.complete && img.naturalWidth));
  }, [src]);
  if (!src || failed) return fallback;
  return html`<img ref=${ref} onLoad=${() => setLoaded(true)} onError=${() => setFailed(true)}
    class="art ${cls} ${loaded ? 'is-loaded' : ''}" alt=${alt}
    loading=${eager ? 'eager' : 'lazy'} decoding="async" src=${src} />`;
}

function colorStyle(colors) {
  const c = colors || {};
  return `--block-bg:${c.bg || 'var(--surface-2)'};--block-fg:${c.fg || 'var(--text)'}`;
}

/** Coloured poster block: year above, title in Space Grotesk (docs/UI.md). */
function PosterBlock({ item }) {
  return html`<div class="poster-block" style=${colorStyle(item.colors)}>
    <span class="poster-year">${item.year || (item.kind === 'show' ? 'SHOW' : '')}</span>
    <span class="poster-title">${item.title}</span>
  </div>`;
}

/** Poster artwork that isn't a link (title page): image or colour block. */
export function PosterArt({ item }) {
  return html`<div class="poster-frame" style=${colorStyle(item.colors)}>
    <${Art} src=${item.art && item.art.poster} fallback=${html`<${PosterBlock} item=${item} />`} />
  </div>`;
}

export function Poster({ item, showBadge = true }) {
  return html`<a class="poster" href=${'#/title/' + encodeURIComponent(item.id)} aria-label=${item.title + (item.badge ? `, ${item.badge}` : '')}>
    <div class="poster-frame" style=${colorStyle(item.colors)}>
      <${Art} src=${item.art && item.art.poster} fallback=${html`<${PosterBlock} item=${item} />`} />
    </div>
    ${showBadge && item.badge ? html`<span class="poster-badge">${item.badge}</span>` : null}
  </a>`;
}

/** 16:9 tile for Continue watching, with progress bar and an ✕ to remove. */
export function ContinueTile({ item, onRemove, onPlay }) {
  return html`<div class="tile">
    <button class="tile-main" onClick=${() => onPlay(item)} aria-label=${`Resume ${item.title}, ${left(item.progress)}`}>
      <div class="tile-frame" style=${colorStyle(item.colors)}>
        <${Art} src=${item.art && (item.art.still || item.art.backdrop)}
          fallback=${html`<div class="tile-block"><span>${item.title}</span></div>`} />
        <div class="tile-play"><${Icon} name="play" size=${18} /></div>
        <div class="bar"><div class="bar-fill" style=${`width:${percent(item.progress)}%`}></div></div>
      </div>
      <div class="tile-title">${item.title}</div>
      <div class="tile-sub">${item.subtitle ? item.subtitle + ' · ' : ''}${left(item.progress)}</div>
    </button>
    <button class="tile-remove" onClick=${() => onRemove(item)} aria-label=${`Remove ${item.title} from Continue watching`}>
      <${Icon} name="close" size=${16} stroke=${2.4} />
    </button>
  </div>`;
}

/** 16:9 tile for something new (not started): opens its title page. */
export function NewTile({ item }) {
  const sub = [item.badge, addedAgo(item.added_at), !item.badge && item.year].filter(Boolean)[0] || (item.kind === 'show' ? 'Show' : 'Movie');
  return html`<div class="tile tile-new">
    <a class="tile-main" href=${'#/title/' + encodeURIComponent(item.id)} aria-label=${`${item.title}, new. ${sub}`}>
      <div class="tile-frame" style=${colorStyle(item.colors)}>
        <${Art} src=${item.art && (item.art.still || item.art.backdrop)}
          fallback=${html`<div class="tile-block"><span>${item.title}</span></div>`} />
        <span class="tile-flag">New</span>
      </div>
      <div class="tile-title">${item.title}</div>
      <div class="tile-sub num">${sub}</div>
    </a>
  </div>`;
}

export function Row({ title, action, children, class: cls = '' }) {
  return html`<section class="row ${cls}">
    <div class="row-head"><h2>${title}</h2>${action}</div>
    <div class="hscroll">${children}</div>
  </section>`;
}

// ---- Controls ---------------------------------------------------------------
export function Toggle({ label, sub, checked, onChange, disabled }) {
  return html`<button class="setting toggle" role="switch" aria-checked=${checked ? 'true' : 'false'}
      disabled=${disabled} onClick=${() => onChange(!checked)}>
    <span class="setting-text"><span class="setting-label">${label}</span>${sub ? html`<span class="setting-sub">${sub}</span>` : null}</span>
    <span class="switch" aria-hidden="true"><span class="knob"></span></span>
  </button>`;
}

/** Row of mutually exclusive options (All / Movies / Shows). */
export function Segmented({ label, options, value, onChange, disabled, class: cls = '' }) {
  return html`<div class="segmented ${cls}" role="group" aria-label=${label}>
    ${options.map((o) => html`<button disabled=${disabled} aria-pressed=${o.value === value ? 'true' : 'false'}
      onClick=${() => onChange(o.value)}>${o.label}</button>`)}
  </div>`;
}

export function Chip({ pressed, onClick, href, children }) {
  if (href) return html`<a class="chip" href=${href}>${children}</a>`;
  return html`<button class="chip" aria-pressed=${pressed === undefined ? undefined : pressed ? 'true' : 'false'} onClick=${onClick}>${children}</button>`;
}

// ---- Loading placeholders (grey blocks, no spinners) -------------------------
export function SkeletonHome() {
  return html`<div class="skeleton-wrap" aria-hidden="true">
    <div class="skeleton" style="height:var(--banner-h);border-radius:var(--radius-banner)"></div>
    <div class="skeleton line" style="width:45%;margin-top:28px"></div>
    <div class="skeleton-row">${[1, 2, 3].map(() => html`<div class="skeleton" style="flex:0 0 var(--tile-w);aspect-ratio:16/9;border-radius:var(--radius-button)"></div>`)}</div>
    <div class="skeleton line" style="width:35%;margin-top:28px"></div>
    <div class="skeleton-row">${[1, 2, 3, 4, 5].map(() => html`<div class="skeleton" style="flex:0 0 var(--poster-w);aspect-ratio:2/3;border-radius:var(--radius-poster)"></div>`)}</div>
  </div>`;
}
export function SkeletonGrid({ count = 12 }) {
  return html`<div class="grid" aria-hidden="true">${Array.from({ length: count }, () => html`<div class="skeleton" style="aspect-ratio:2/3;border-radius:var(--radius-poster)"></div>`)}</div>`;
}

// ---- Problems ---------------------------------------------------------------
export function Offline({ onRetry }) {
  return html`<div class="notice" role="alert">
    <div class="notice-icon danger"><${Icon} name="wifiOff" size=${40} stroke=${1.8} /></div>
    <h2>Can’t reach homemedia</h2>
    <p>The server may be off, or you’re away from home without Tailscale switched on. Open the Tailscale app, connect, then try again.</p>
    <button class="btn btn-accent" onClick=${onRetry}>Try again</button>
  </div>`;
}

export function Problem({ error, onRetry }) {
  if (error && error.offline) return html`<${Offline} onRetry=${onRetry} />`;
  return html`<div class="notice" role="alert">
    <div class="notice-icon danger"><${Icon} name="alert" size=${40} stroke=${1.8} /></div>
    <h2>Something went wrong</h2>
    <p>${(error && error.message) || 'Please try again.'}</p>
    ${onRetry ? html`<button class="btn btn-accent" onClick=${onRetry}>Try again</button>` : null}
  </div>`;
}

export function EmptyLibrary() {
  const [open, setOpen] = useState(false);
  return html`<div class="notice">
    <div class="notice-icon"><${Icon} name="film" size=${40} stroke=${1.8} /></div>
    <h2>Nothing here yet</h2>
    <p>Copy movies and shows into the videos folder on your server. They’ll show up here on their own, with posters.</p>
    <button class="btn btn-outline" aria-expanded=${open ? 'true' : 'false'} onClick=${() => setOpen(!open)}>How to add videos</button>
    ${open ? html`<ol class="howto">
      <li>On a computer at home, open the <b>homemedia</b> shared folder, then the <b>videos</b> folder.</li>
      <li>Put each movie in its own folder named like <b>Charade (1963)</b>.</li>
      <li>Put shows in a folder per show, with files named like <b>Show Name S01E03</b>.</li>
      <li>Wait a minute. New videos appear here with their posters.</li>
    </ol>` : null}
  </div>`;
}

// ---- Toasts (confirmations at the top of the screen) ------------------------
export function Toasts() {
  const { toasts } = useStore();
  return html`${toasts.map((t) => html`<div class="toast toast-${t.tone}" key=${t.id}>
    <span class="toast-dot"><${Icon} name=${t.tone === 'ok' ? 'check' : 'alert'} size=${16} stroke=${3} /></span>${t.text}
  </div>`)}`;
}

// ---- Bottom sheet / dialog ----------------------------------------------------
export function Sheet({ label, onClose, children, class: cls = '' }) {
  const ref = useRef(null);
  useEffect(() => {
    const prev = document.activeElement;
    const first = ref.current && ref.current.querySelector('input:not([hidden]):not([type="hidden"]), button');
    if (first) first.focus();
    const onKey = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => { window.removeEventListener('keydown', onKey); if (prev && prev.focus) prev.focus(); };
  }, []);
  return html`<div class="scrim" onClick=${(e) => { if (e.target === e.currentTarget) onClose(); }}>
    <div class="sheet ${cls}" role="dialog" aria-modal="true" aria-label=${label} ref=${ref}>${children}</div>
  </div>`;
}

/** PIN pad for kids profiles and logging in with a PIN. */
export function PinPad({ title, message, error, busy, onSubmit, onCancel }) {
  const [pin, setPin] = useState('');
  useEffect(() => { if (error) setPin(''); }, [error]);
  const press = (d) => {
    if (busy) return;
    const next = (pin + d).slice(0, 4);
    setPin(next);
    if (next.length === 4) onSubmit(next);
  };
  useEffect(() => {
    const onKey = (e) => {
      if (/^[0-9]$/.test(e.key)) press(e.key);
      else if (e.key === 'Backspace') setPin((p) => p.slice(0, -1));
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });
  const keys = ['1', '2', '3', '4', '5', '6', '7', '8', '9', '', '0', '⌫'];
  return html`<${Sheet} label=${title} onClose=${onCancel} class="pin-sheet">
    <h2 class="sheet-title center">${title}</h2>
    <p class=${'sheet-text center ' + (error ? 'text-danger' : '')} role=${error ? 'alert' : undefined}>${error || message}</p>
    <div class="pin-dots" aria-label=${`${pin.length} of 4 digits entered`}>
      ${[0, 1, 2, 3].map((i) => html`<span class=${i < pin.length ? 'on' : ''}></span>`)}
    </div>
    <div class="pin-keys">
      ${keys.map((k) => k === '' ? html`<span></span>`
        : html`<button class="pin-key" aria-label=${k === '⌫' ? 'Delete' : k}
            onClick=${() => (k === '⌫' ? setPin(pin.slice(0, -1)) : press(k))}>${k}</button>`)}
    </div>
    <button class="btn btn-ghost" onClick=${onCancel}>Cancel</button>
  </${Sheet}>`;
}

export function BackButton({ onClick, label = 'Back' }) {
  return html`<button class="icon-btn glass" onClick=${onClick} aria-label=${label}><${Icon} name="back" size=${22} stroke=${2.2} /></button>`;
}

export function genreHref(g) { return '#/library?genre=' + encodeURIComponent(g); }
export { go };
