// Keeps a copy of the app's own files on the device, so it opens (and can show
// "Can't reach homemedia") even when the server is unreachable.
// Always tries the network first, so updates show up straight away.
// Never stores anything from /api (your library, videos, logins).
const PREFIX = 'homemedia-shell-';
const CACHE = PREFIX + 'v8';
const SHELL = [
  './', 'index.html', 'theme.css', 'app.css', 'manifest.webmanifest',
  'vendor/preact-htm.js',
  'js/app.js', 'js/api.js', 'js/store.js', 'js/hooks.js', 'js/ui.js', 'js/format.js',
  'js/screens/who.js', 'js/screens/home.js', 'js/screens/library.js', 'js/screens/title.js',
  'js/screens/player.js', 'js/screens/profile.js', 'js/mock.js',
  'icons/icon.svg', 'icons/apple-touch-icon.png',
];

// Only these exact files are ever stored or served from the copy: never
// another page on the server (such as the logged-in status page).
const SHELL_URLS = new Set(SHELL.map((p) => new URL(p, self.registration.scope).href));

// The start page is stored only if it really is the app's page, so if the
// server ever serves something else at this address (such as a logged-in
// status page) it is never kept on the device.
const APP_MARKER = '<script type="module" src="js/app.js">';
async function isAppFile(url, res) {
  if (!url.pathname.endsWith('/') && !url.pathname.endsWith('/index.html')) return true;
  try { return (await res.text()).includes(APP_MARKER); } catch { return false; }
}

async function retire() {
  const keys = await caches.keys();
  await Promise.all(keys.filter((k) => k.startsWith(PREFIX)).map((k) => caches.delete(k)));
  await self.registration.unregister();
}

self.addEventListener('install', (e) => {
  // Same check as below: a start page that isn't the app's is never stored.
  e.waitUntil(caches.open(CACHE).then((c) => Promise.all(SHELL.map(async (p) => {
    const req = new Request(new URL(p, self.registration.scope));
    const res = await fetch(req, { cache: 'no-cache' });
    if (!res.ok) throw new TypeError(`Couldn't fetch ${p}: ${res.status}`);
    if (await isAppFile(new URL(req.url), res.clone())) await c.put(req, res);
  }))).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys()
    // Remove only homemedia's own older copies, never other caches on the site.
    .then((keys) => Promise.all(keys.filter((k) => k.startsWith(PREFIX) && k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || e.request.headers.has('range')) return;
  if (!SHELL_URLS.has(url.origin + url.pathname)) return; // not one of the app's own files: leave it alone
  e.respondWith(
    fetch(e.request)
      .then(async (res) => {
        if (!res.ok) return res;
        if (await isAppFile(url, res.clone())) {
          // Keep the worker alive until the copy is written; a failed write never breaks the page.
          const copy = res.clone();
          e.waitUntil(caches.open(CACHE).then((c) => c.put(e.request, copy)).catch(() => {}));
        } else {
          // The server no longer serves the app at this address (e.g. it was rolled back):
          // remove homemedia's offline copy and this worker so they can't come back offline.
          e.waitUntil(retire());
        }
        return res;
      })
      .catch(() => caches.open(CACHE).then((c) => c.match(e.request, { ignoreSearch: true })) // only homemedia's own copy
        .then((hit) => hit || Response.error())),
  );
});
