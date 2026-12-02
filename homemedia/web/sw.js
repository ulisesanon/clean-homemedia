// Keeps a copy of the app's own files on the device, so it opens (and can show
// "Can't reach homemedia") even when the server is unreachable.
// Always tries the network first, so updates show up straight away.
// Never stores anything from /api (your library, videos, logins).
const CACHE = 'homemedia-shell-v2';
const SHELL = [
  './', 'index.html', 'theme.css', 'app.css', 'manifest.webmanifest',
  'vendor/preact-htm.js',
  'js/app.js', 'js/api.js', 'js/store.js', 'js/hooks.js', 'js/ui.js', 'js/format.js',
  'js/screens/who.js', 'js/screens/home.js', 'js/screens/library.js', 'js/screens/title.js',
  'js/screens/player.js', 'js/screens/profile.js',
  'fonts/inter-latin-400-normal.woff2', 'fonts/inter-latin-500-normal.woff2',
  'fonts/inter-latin-600-normal.woff2', 'fonts/space-grotesk-latin-700-normal.woff2',
  'icons/icon.svg', 'icons/apple-touch-icon.png',
];

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== location.origin) return;
  if (url.pathname.startsWith('/api/') || url.pathname.startsWith('/demo/') || e.request.headers.has('range')) return;
  e.respondWith(
    fetch(e.request)
      .then((res) => {
        if (res.ok) { const copy = res.clone(); caches.open(CACHE).then((c) => c.put(e.request, copy)); }
        return res;
      })
      .catch(() => caches.match(e.request, { ignoreSearch: true })
        .then((hit) => hit || (e.request.mode === 'navigate' ? caches.match('index.html') : Response.error()))),
  );
});
