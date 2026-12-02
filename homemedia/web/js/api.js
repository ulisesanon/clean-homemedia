// Talks to the homemedia server (docs/API.md). In demo mode (?demo in the
// address) the same calls are answered by js/mock.js instead, so the app can be
// tried without a server.

export class ApiError extends Error {
  constructor(status, code, message, retryAfter = null) {
    super(message);
    this.status = status;          // 0 = could not reach the server
    this.code = code;
    this.retryAfter = retryAfter;  // seconds, for 429
  }
  get offline() { return this.status === 0 || this.status === 502 || this.status === 503 || this.status === 504; }
}

// ---- Demo mode -------------------------------------------------------------
// Lasts only for this visit (this browser tab), so a browser that once tried
// the demo never shows sample data in place of the real library.
const DEMO_KEY = 'hm-demo';
function readDemoFlag() {
  try { localStorage.removeItem(DEMO_KEY); } catch { /* older builds kept it here */ }
  try {
    const p = new URLSearchParams(location.search);
    if (p.has('demo')) {
      const v = p.get('demo');
      if (v === 'off' || v === '0') sessionStorage.removeItem(DEMO_KEY);
      else sessionStorage.setItem(DEMO_KEY, v || 'on');
    }
    return sessionStorage.getItem(DEMO_KEY);
  } catch { return null; }
}
export const demo = readDemoFlag(); // null, 'on', 'empty' or 'offline'

let mockModule = null;
async function send(method, path, body, keepalive) {
  if (demo) {
    mockModule ||= await import('./mock.js');
    return mockModule.handle(method, path, body, demo);
  }
  const headers = {};
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (method !== 'GET') headers['X-Requested-With'] = 'homemedia';
  return fetch('/api' + path, {
    method, headers, credentials: 'same-origin', keepalive,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
}

async function request(method, path, body, { keepalive = false } = {}) {
  let res;
  try {
    res = await send(method, path, body, keepalive);
  } catch {
    throw new ApiError(0, 'offline', 'Can’t reach homemedia');
  }
  if (res.status === 204) return null;
  let data = null;
  try { data = await res.json(); } catch { /* empty body */ }
  if (!res.ok) {
    const e = (data && data.error) || {};
    throw new ApiError(res.status, e.code || 'error', e.message || 'Something went wrong. Please try again.',
      Number(res.headers.get('Retry-After')) || null);
  }
  return data;
}

// ---- Small cache so going Back shows the last screen instantly --------------
const cache = new Map();
let cacheEpoch = 0; // goes up on a full clear (e.g. a new login), so late answers can't refill it
export function cached(key) { return cache.get(key); }
export function forget(prefix = '') {
  if (!prefix) cacheEpoch++;
  for (const k of [...cache.keys()]) if (k.startsWith(prefix)) cache.delete(k);
}
async function get(path) {
  const epoch = cacheEpoch;
  const data = await request('GET', path);
  if (epoch === cacheEpoch) cache.set(path, data); // ignore answers that started before a login change
  return data;
}

// ---- Endpoints (docs/API.md, stage 1) ---------------------------------------
const enc = encodeURIComponent;
export const api = {
  profiles: () => request('GET', '/profiles'),
  login: (profile, secret) => request('POST', '/login', { profile, ...secret }),
  logout: () => request('POST', '/logout', {}),
  switchProfile: (pin) => request('POST', '/switch-profile', pin ? { pin } : {}),
  me: () => request('GET', '/me'),
  saveSettings: (changes) => request('PATCH', '/me/settings', changes),

  home: () => get('/home'),
  removeContinue: (id) => request('DELETE', `/continue/${enc(id)}`),

  // unwatched / decade / resolution are proposed filters (docs/API.md "Proposed").
  libraryPath: ({ type = 'all', genre = '', sort = 'added', unwatched = false, decade = '', resolution = '', offset = 0, limit = 60 }) => {
    const q = new URLSearchParams({ type, sort, offset, limit });
    if (genre) q.set('genre', genre);
    if (unwatched) q.set('unwatched', 'true');
    if (decade) q.set('decade', decade);
    if (resolution) q.set('resolution', resolution);
    return `/library?${q}`;
  },
  library: (params) => get(api.libraryPath(params)),

  titlePath: (id) => `/titles/${enc(id)}`,
  title: (id) => get(api.titlePath(id)),
  setMyList: (id, on) => request(on ? 'PUT' : 'DELETE', `/my-list/${enc(id)}`),
  setWatched: (id, on) => request(on ? 'PUT' : 'DELETE', `/watched/${enc(id)}`),

  play: (id) => request('GET', `/play/${enc(id)}`),
  // `ticket` comes from GET /play and is renewed by every save (docs/API.md, "Playback ticket").
  progress: (id, seconds, duration, ticket, opts) =>
    request('POST', '/progress', { id, seconds: Math.round(seconds), duration: Math.round(duration), ticket }, opts),

  // Admin: set a title's rating by hand ('family' | 'teen' | 'adult' | null = not rated),
  // or 'auto' to go back to automatic (Family folder, then TMDB).
  setRating: (id, value) => (value === 'auto'
    ? request('DELETE', `/admin/titles/${enc(id)}/rating`)
    : request('PUT', `/admin/titles/${enc(id)}/rating`, { rating: value })),
};
