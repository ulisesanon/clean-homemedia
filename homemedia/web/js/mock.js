// A pretend homemedia server that runs inside the browser, answering the same
// requests as the real one (docs/API.md) with sample data. Used only in demo
// mode: add ?demo to the address (?demo=empty for an empty library,
// ?demo=offline for "can't reach the server", ?demo=off to stop).
//
// Demo logins: any password works except "wrong"; PINs are 1234.

const STORE_KEY = 'hm-demo-state';

const PROFILES = [
  { id: 'p1', name: 'You', color: '#F2A541', kind: 'admin', needs: 'password' },
  { id: 'p2', name: 'Sam', color: '#7FB2FF', kind: 'member', needs: 'password' },
  { id: 'p3', name: 'Alex', color: '#6EDBA8', kind: 'member', needs: 'pin' },
  { id: 'p4', name: 'Kids', color: '#FF8A7A', kind: 'kids', needs: 'nothing' },
];

const DEFAULT_SETTINGS = {
  autoplay: true, auto_skip_intro: false, captions: true, caption_style: 'default',
  cellular_quality: 'auto', audio_descriptions: false, larger_text: false, reduce_motion: false,
  request_alerts: true,
};

// Artwork drawn on the fly so the demo has backdrops without image files.
function backdropSvg(bg, fg, seed) {
  const r = (n) => ((Math.sin(seed * 97.13 + n * 12.9898) * 43758.5453) % 1 + 1) % 1;
  const blobs = [0, 1, 2, 3].map((i) => `<circle cx="${(r(i) * 1280) | 0}" cy="${(r(i + 9) * 720) | 0}" r="${(180 + r(i + 4) * 320) | 0}" fill="${i % 2 ? fg : bg}" opacity="${(0.18 + r(i + 7) * 0.3).toFixed(2)}"/>`).join('');
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 720" preserveAspectRatio="xMidYMid slice">
    <defs><radialGradient id="g" cx="70%" cy="35%" r="80%"><stop offset="0" stop-color="${bg}"/><stop offset="1" stop-color="#131211"/></radialGradient>
    <filter id="b"><feGaussianBlur stdDeviation="60"/></filter></defs>
    <rect width="1280" height="720" fill="url(#g)"/><g filter="url(#b)">${blobs}</g>
    <g stroke="${fg}" stroke-opacity=".10" stroke-width="2">${[0, 1, 2, 3, 4, 5, 6, 7].map((i) => `<line x1="${640 + i * 90}" y1="0" x2="${320 + i * 140}" y2="720"/>`).join('')}</g></svg>`;
  return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
}

const T = (id, kind, title, year, minutes, rating, genres, bg, fg, tint, overview, extra = {}) =>
  ({ id, kind, title, year, runtime: minutes * 60, rating, genres, colors: { bg, fg, tint }, overview, ...extra });

const TITLES = [
  T('vi1a2b', 'movie', 'Metropolis', 1927, 153, 'teen', ['Sci-fi', 'Drama'], '#C9A227', '#1B1608', '#2A2617',
    'In a towering city of the future, the son of the city’s ruler falls for a woman from the workers’ underground and sees the machines that keep the city running.',
    { directors: ['Fritz Lang'], cast: ['Brigitte Helm', 'Gustav Fröhlich', 'Alfred Abel'], art: true, added: 1 }),
  T('vi3c4d', 'movie', 'Charade', 1963, 113, 'teen', ['Thriller', 'Romance', 'Comedy'], '#B84A62', '#FBEFF2', '#2A1419',
    'After her husband is murdered, a woman in Paris is pursued by men who want the fortune he stole — and by a charming stranger whose name keeps changing.',
    { directors: ['Stanley Donen'], cast: ['Cary Grant', 'Audrey Hepburn', 'Walter Matthau'], art: true, added: 6 }),
  T('vi5e6f', 'movie', 'Night of the Living Dead', 1968, 96, 'adult', ['Horror'], '#2B2D31', '#E8E3D9', '#17181B',
    'Strangers barricade themselves in a farmhouse in rural Pennsylvania as the dead begin to rise.',
    { directors: ['George A. Romero'], cast: ['Duane Jones', 'Judith O’Dea'], added: 7 }),
  T('vi7g8h', 'movie', 'The General', 1926, 78, 'family', ['Comedy', 'Action'], '#8C3B2E', '#F6E7D8', '#24130F',
    'A train engineer chases down the spies who stole his locomotive — and the woman he loves.',
    { directors: ['Buster Keaton', 'Clyde Bruckman'], cast: ['Buster Keaton', 'Marion Mack'], added: 2 }),
  T('vi9i0j', 'movie', 'Nosferatu', 1922, 94, 'teen', ['Horror'], '#3E4A3D', '#DCE5C9', '#161B16',
    'An estate agent travels to the remote castle of Count Orlok, who has his eye on a house — and a wife — back home.',
    { directors: ['F. W. Murnau'], cast: ['Max Schreck', 'Gustav von Wangenheim'], preparing: true, added: 3 }),
  T('vi1k2l', 'movie', 'His Girl Friday', 1940, 92, 'family', ['Comedy', 'Romance'], '#E6DDD0', '#2A2622', '#24211D',
    'A newspaper editor uses every trick he knows to keep his star reporter, who is also his ex-wife, from leaving the business.',
    { directors: ['Howard Hawks'], cast: ['Cary Grant', 'Rosalind Russell'], added: 4 }),
  T('vi3m4n', 'movie', 'Sherlock Jr.', 1924, 45, 'family', ['Comedy'], '#2F4A6D', '#E9EEF5', '#141C27',
    'A projectionist who dreams of being a detective falls asleep at work and walks into the movie.',
    { directors: ['Buster Keaton'], cast: ['Buster Keaton', 'Kathryn McGuire'], added: 5 }),
  T('vi5o6p', 'movie', 'Detour', 1945, 68, 'teen', ['Thriller', 'Drama'], '#46505E', '#ECEFF3', '#191C21',
    'A nightclub pianist hitchhikes across the country to reach his girlfriend, and one bad turn leads to another.',
    { directors: ['Edgar G. Ulmer'], cast: ['Tom Neal', 'Ann Savage'], added: 8 }),
  T('vi7q8r', 'movie', 'The Kid', 1921, 68, 'family', ['Comedy', 'Family', 'Drama'], '#D7C49E', '#2B2416', '#221E15',
    'A tramp takes in an abandoned baby, and five years later the two are a team — until the authorities come calling.',
    { directors: ['Charlie Chaplin'], cast: ['Charlie Chaplin', 'Jackie Coogan'], art: true, added: 9 }),
  T('vi9s0t', 'movie', 'The Cabinet of Dr. Caligari', 1920, 76, 'teen', ['Horror', 'Thriller'], '#5B3F6B', '#F0E6F5', '#1D1523',
    'A hypnotist and his sleepwalking servant arrive at a village fair, and a string of murders follows.',
    { directors: ['Robert Wiene'], cast: ['Werner Krauss', 'Conrad Veidt'], added: 10 }),
  T('vi1u2v', 'movie', 'Safety Last!', 1923, 70, 'family', ['Comedy', 'Family'], '#A8673A', '#FBF0E6', '#26180F',
    'A small-town boy trying to impress his girl ends up climbing the outside of a department store.',
    { directors: ['Fred C. Newmeyer', 'Sam Taylor'], cast: ['Harold Lloyd', 'Mildred Davis'], added: 11 }),
  T('sh9e8f', 'show', 'Home Videos', null, 11, 'family', ['Family'], '#5F7F6B', '#F1F5EF', '#18201B',
    'Family moments straight from your phone: birthdays, first snow, days at the beach.',
    { art: true, added: 0, seasons: [
      { number: 1, episodes: [['Birthday Party', 14], ['First Snow', 6], ['Beach Day', 11], ['Picnic', 9, true]] },
      { number: 2, episodes: [['New Puppy', 8, true], ['Garden', 12, true]] },
    ] }),
  T('sh7d6c', 'show', 'Guitar Basics', null, 20, 'family', ['Learning', 'Music'], '#6B5A86', '#F3EFFA', '#1C1724',
    'A beginner guitar course you own, lesson by lesson.',
    { badge: '3 new lessons', added: 0.5, seasons: [
      { number: 1, episodes: [['Holding the Guitar', 18, true], ['First Chords', 22, true], ['Strumming', 20, true]] },
    ] }),
  T('sh5b4a', 'show', 'Live Sets', null, 58, 'family', ['Music'], '#1F6F78', '#E6F6F7', '#11272A',
    'Concert recordings and live sessions.',
    { added: 12, seasons: [{ number: 1, episodes: [['Summer Festival', 62], ['Acoustic Night', 54]] }] }),
];

// Give each show's episodes ids like vish9e8f-1-3.
for (const t of TITLES) {
  if (!t.seasons) continue;
  t.seasons = t.seasons.map((s) => ({
    number: s.number,
    episodes: s.episodes.map(([title, minutes, isNew], i) => ({
      id: `vi${t.id}-${s.number}-${i + 1}`, number: i + 1, title, runtime: minutes * 60, new: !!isNew,
    })),
  }));
}
// Technical details (PROPOSED in docs/API.md, not agreed with the server yet).
// Some titles have none on purpose, so the UI is seen without them.
const TECH = {
  vi1a2b: { resolution: '2160p', hdr: 'HDR10', video_codec: 'HEVC', audio_codec: 'DTS-HD MA', audio_channels: '5.1', container: 'MKV', size: 18400000000 },
  vi3c4d: { resolution: '1080p', hdr: null, video_codec: 'H.264', audio_codec: 'AAC', audio_channels: '2.0', container: 'MP4', size: 4200000000 },
  vi7g8h: { resolution: '1080p', hdr: null, video_codec: 'H.264', audio_codec: 'AC-3', audio_channels: '1.0', container: 'MP4', size: 2900000000 },
  vi1k2l: { resolution: '720p', hdr: null, video_codec: 'H.264', audio_codec: 'AAC', audio_channels: '2.0', container: 'MP4', size: 1600000000 },
  vi3m4n: { resolution: '1080p', hdr: null, video_codec: 'HEVC', audio_codec: 'AAC', audio_channels: '2.0', container: 'MKV', size: 1900000000 },
  vi5o6p: { resolution: '480p', hdr: null, video_codec: 'H.264', audio_codec: 'AAC', audio_channels: '1.0', container: 'MP4', size: 900000000 },
  vi7q8r: { resolution: '2160p', hdr: 'Dolby Vision', video_codec: 'HEVC', audio_codec: 'TrueHD Atmos', audio_channels: '7.1', container: 'MKV', size: 22100000000 },
  vi9s0t: { resolution: '1080p', hdr: null, video_codec: 'H.264', audio_codec: 'AAC', audio_channels: '2.0', container: 'MP4', size: 2400000000 },
  vi1u2v: { resolution: '1080p', hdr: null, video_codec: 'H.264', audio_codec: 'AAC', audio_channels: '2.0', container: 'MP4', size: 2500000000 },
  sh9e8f: { resolution: '2160p', hdr: 'HDR10', video_codec: 'HEVC', audio_codec: 'AAC', audio_channels: '2.0', container: 'MOV', size: 6100000000 },
  sh7d6c: { resolution: '1080p', hdr: null, video_codec: 'H.264', audio_codec: 'AAC', audio_channels: '2.0', container: 'MP4', size: 3300000000 },
  sh5b4a: { resolution: '1080p', hdr: null, video_codec: 'H.264', audio_codec: 'AC-3', audio_channels: '5.1', container: 'MKV', size: 7800000000 },
};
for (const t of TITLES) if (TECH[t.id]) t.tech = TECH[t.id];
// A big archive of made-up films so the Library can be tried with thousands of
// titles (no artwork: colour blocks). Deterministic, so reloads look the same.
const ARCHIVE_SIZE = 2400;
(function addArchive() {
  const A = ['Silent', 'Northern', 'Last', 'Glass', 'Paper', 'Iron', 'Hidden', 'Golden', 'Winter', 'Distant', 'Velvet', 'Broken', 'Midnight', 'Painted', 'Lonely', 'Crimson'];
  const B = ['Harbor', 'Express', 'Garden', 'Signal', 'Avenue', 'Lantern', 'Circus', 'Frontier', 'Orchard', 'Station', 'Island', 'Letter', 'Mirror', 'Canyon', 'Ballroom', 'Bridge'];
  const C = ['', '', '', ' II', ' Returns', ' at Dawn', ' in Spring', ' of Mars'];
  const GEN = ['Comedy', 'Drama', 'Thriller', 'Romance', 'Horror', 'Sci-fi', 'Action', 'Family', 'Music', 'Documentary'];
  const COL = [['#C9A227', '#1B1608', '#2A2617'], ['#B84A62', '#FBEFF2', '#2A1419'], ['#2F4A6D', '#E9EEF5', '#141C27'], ['#5F7F6B', '#F1F5EF', '#18201B'],
    ['#8C3B2E', '#F6E7D8', '#24130F'], ['#46505E', '#ECEFF3', '#191C21'], ['#D7C49E', '#2B2416', '#221E15'], ['#1F6F78', '#E6F6F7', '#11272A']];
  const RES = ['2160p', '1080p', '1080p', '1080p', '720p', '480p'];
  const RAT = ['family', 'teen', 'teen', 'adult'];
  let seed = 7;
  const rnd = (n) => { seed = (seed * 16807) % 2147483647; return seed % n; };
  for (let i = 0; i < ARCHIVE_SIZE; i++) {
    const title = A[rnd(A.length)] + ' ' + B[rnd(B.length)] + C[rnd(C.length)];
    const year = 1915 + rnd(106);
    const g1 = GEN[rnd(GEN.length)], g2 = GEN[rnd(GEN.length)];
    const [bg, fg, tint] = COL[rnd(COL.length)];
    const t = T(`vg${i.toString(36)}`, 'movie', title, year, 70 + rnd(80), RAT[rnd(RAT.length)], g1 === g2 ? [g1] : [g1, g2], bg, fg, tint,
      'A film from the family archive. The real server fills this in from TMDB.', { added: 20 + i });
    t.tech = { resolution: RES[rnd(RES.length)], hdr: null, video_codec: 'H.264', audio_codec: 'AAC', audio_channels: '2.0', container: 'MP4', size: (8 + rnd(40)) * 100000000 };
    TITLES.push(t);
  }
})();
const byId = new Map(TITLES.map((t) => [t.id, t]));
function findVideo(id) {
  if (byId.has(id)) return { title: byId.get(id) };
  for (const t of TITLES) for (const s of t.seasons || []) for (const e of s.episodes) if (e.id === id) return { title: t, season: s, episode: e };
  return null;
}

// ---- Saved demo state (survives a reload) -----------------------------------
function freshState() {
  return {
    session: null,
    settings: {},
    myList: { p1: ['vi1k2l', 'vi7q8r'] },
    watched: { p1: ['vish9e8f-1-1', 'vish9e8f-1-2'] },
    progress: {
      p1: {
        'vi5e6f': 3720, 'vi3c4d': 1022, 'vish9e8f-1-3': 204,
      },
    },
    hidden: {},
  };
}
let S;
function load() {
  try { S = JSON.parse(localStorage.getItem(STORE_KEY)) || freshState(); } catch { S = freshState(); }
}
function persist() { try { localStorage.setItem(STORE_KEY, JSON.stringify(S)); } catch { /* ignore */ } }
load();

const me = () => PROFILES.find((p) => p.id === S.session);
const list = (bag) => (bag[S.session] ||= []);
const prog = () => (S.progress[S.session] ||= {});
const isKids = () => me() && me().kind === 'kids';
// Rating as the server works it out: the admin's choice, then a Family
// folder, then TMDB (docs/API.md). Home Videos stands in for a Family folder.
function effRating(t) {
  const o = (S.ratings || {})[t.id];
  if (o) return { rating: o.rating, rating_source: 'admin' };
  if (t.id === 'sh9e8f') return { rating: 'family', rating_source: 'folder' };
  return { rating: t.rating || null, rating_source: t.rating ? 'tmdb' : null };
}
const visible = (t) => !isKids() || effRating(t).rating === 'family';

function art(t, kind, w) {
  if (!t.art) return null;
  if (kind === 'logo' || kind === 'poster') return null; // demo has backdrops only; posters use colour blocks
  return backdropSvg(t.colors.bg, t.colors.fg, t.title.length + w);
}
function progressFor(id, duration) {
  const s = prog()[id];
  return s ? { seconds: s, duration } : null;
}
const isWatched = (id) => list(S.watched).includes(id);
function nextUp(t) {
  const eps = t.seasons.flatMap((s) => s.episodes);
  const started = eps.find((e) => prog()[e.id] && !isWatched(e.id));
  return (started || eps.find((e) => !isWatched(e.id)) || eps[0]).id;
}
function resBucket(t) {
  const n = parseInt((t.tech || {}).resolution, 10);
  if (!n) return null;
  return n >= 2000 ? '4k' : n >= 1000 ? '1080p' : n >= 700 ? '720p' : 'sd';
}
function posterItem(t) {
  return { id: t.id, kind: t.kind, title: t.title, year: t.year, badge: t.badge || null,
    art: { poster: art(t, 'poster', 342) }, colors: { bg: t.colors.bg, fg: t.colors.fg } };
}
function details(t) {
  const out = {
    id: t.id, kind: t.kind, title: t.title, year: t.year, runtime: t.kind === 'movie' ? t.runtime : null,
    rating: effRating(t).rating, ...(me().kind === 'admin' ? { rating_source: effRating(t).rating_source } : {}),
    genres: t.genres, overview: t.overview,
    directors: (t.directors || []).map((name, i) => ({ name, person: `pe${t.id}${i}` })),
    cast: (t.cast || []).map((name, i) => ({ name, person: `pc${t.id}${i}` })),
    art: { backdrop: art(t, 'backdrop', 1280), logo: art(t, 'logo', 600), poster: art(t, 'poster', 342) },
    colors: t.colors, in_my_list: list(S.myList).includes(t.id), watched: isWatched(t.id),
    progress: { seconds: prog()[t.id] || 0, duration: t.runtime }, imdb_id: null, tmdb_id: null,
  };
  if (t.tech) out.tech = t.tech;
  if (t.seasons) {
    out.seasons = t.seasons.map((s) => ({ number: s.number, episodes: s.episodes.map((e) => ({
      id: e.id, number: e.number, title: e.title, runtime: e.runtime,
      still: t.art ? backdropSvg(t.colors.bg, t.colors.fg, e.number * 7 + s.number) : null,
      progress: progressFor(e.id, e.runtime), watched: isWatched(e.id), new: e.new && !isWatched(e.id) && !prog()[e.id],
    })) }));
    out.next_up = nextUp(t);
    out.watched = t.seasons.every((s) => s.episodes.every((e) => isWatched(e.id)));
  }
  return out;
}

// ---- Request handling -----------------------------------------------------------
const json = (status, body, headers = {}) => new Response(body === null ? null : JSON.stringify(body),
  { status, headers: { 'Content-Type': 'application/json', ...headers } });
const fail = (status, code, message) => json(status, { error: { code, message } });
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
let wrongTries = 0;

export async function handle(method, fullPath, body, mode) {
  await wait(250 + Math.random() * 250); // feel like a real network
  if (mode === 'offline') throw new TypeError('Failed to fetch');
  const [path, qs = ''] = fullPath.split('?');
  const q = new URLSearchParams(qs);
  const parts = path.split('/').filter(Boolean).map(decodeURIComponent);

  if (method === 'GET' && path === '/profiles') return json(200, { profiles: PROFILES });

  if (method === 'POST' && path === '/login') {
    const p = PROFILES.find((x) => x.id === body.profile);
    if (!p) return fail(404, 'not_found', 'No such profile.');
    if (wrongTries >= 5) return json(429, { error: { code: 'too_many', message: 'Too many tries.' } }, { 'Retry-After': '120' });
    const ok = p.needs === 'nothing' || (p.needs === 'pin' ? body.pin === '1234' : body.password && body.password !== 'wrong');
    if (!ok) { wrongTries++; return fail(401, 'wrong_secret', 'That didn’t match.'); }
    wrongTries = 0;
    S.session = p.id; persist();
    return json(200, meBody());
  }

  // Everything below needs a login.
  if (!me()) return fail(401, 'not_logged_in', 'Please log in.');

  if (method === 'POST' && path === '/logout') { S.session = null; persist(); return json(204, null); }
  if (method === 'POST' && path === '/switch-profile') {
    if (isKids() && body.pin !== '1234') { wrongTries++; return fail(403, 'wrong_pin', 'That PIN didn’t match.'); }
    S.session = null; persist();
    return json(204, null);
  }
  if (method === 'GET' && path === '/me') return json(200, meBody());
  if (method === 'PATCH' && path === '/me/settings') {
    S.settings[S.session] = { ...(S.settings[S.session] || {}), ...body }; persist();
    return json(200, meBody());
  }

  if (method === 'GET' && path === '/home') return json(200, mode === 'empty' ? { featured: null, rows: [], genres: [] } : home());
  if (method === 'DELETE' && parts[0] === 'continue') {
    (S.hidden[S.session] ||= []).push(parts[1]); persist();
    return json(204, null);
  }

  if (method === 'GET' && path === '/library') {
    if (mode === 'empty') return json(200, { total: 0, items: [] });
    const type = q.get('type') || 'all', genre = q.get('genre'), sort = q.get('sort') || 'added';
    // Proposed filters (docs/API.md "Proposed"): unwatched, decade, resolution.
    const unwatched = q.get('unwatched') === 'true', decade = Number(q.get('decade')) || 0, res = q.get('resolution');
    const all = TITLES.filter(visible);
    let items = all
      .filter((t) => type === 'all' || t.kind === type)
      .filter((t) => !genre || t.genres.includes(genre))
      .filter((t) => !unwatched || !(isWatched(t.id) || (t.seasons && t.seasons.every((s) => s.episodes.every((e) => isWatched(e.id))))))
      .filter((t) => !decade || (t.year >= decade && t.year < decade + 10))
      .filter((t) => !res || resBucket(t) === res);
    items.sort(sort === 'title' ? (a, b) => a.title.localeCompare(b.title)
      : sort === 'year' ? (a, b) => (b.year || 9999) - (a.year || 9999)
      : (a, b) => a.added - b.added);
    const offset = Number(q.get('offset') || 0), limit = Number(q.get('limit') || 60);
    const facets = {
      genres: [...new Set(all.flatMap((t) => t.genres))].sort(),
      decades: [...new Set(all.filter((t) => t.year).map((t) => Math.floor(t.year / 10) * 10))].sort((a, b) => b - a),
      resolutions: ['4k', '1080p', '720p', 'sd'].filter((r) => all.some((t) => resBucket(t) === r)),
      unwatched: true,
    };
    return json(200, { total: items.length, items: items.slice(offset, offset + limit).map(posterItem), facets });
  }

  if (method === 'GET' && parts[0] === 'titles') {
    const t = byId.get(parts[1]);
    if (!t || !visible(t)) return fail(404, 'not_found', 'That title isn’t in the library.');
    return json(200, details(t));
  }

  if ((method === 'PUT' || method === 'DELETE') && (parts[0] === 'my-list' || parts[0] === 'watched')) {
    const bag = parts[0] === 'my-list' ? S.myList : S.watched;
    const arr = list(bag).filter((x) => x !== parts[1]);
    const t = byId.get(parts[1]);
    const ids = parts[0] === 'watched' && t && t.seasons ? t.seasons.flatMap((s) => s.episodes.map((e) => e.id)) : [parts[1]];
    bag[S.session] = method === 'PUT' ? [...new Set([...arr, ...ids])] : arr.filter((x) => !ids.includes(x));
    if (parts[0] === 'watched') for (const id of ids) delete prog()[id];
    persist();
    return json(204, null);
  }

  if (method === 'GET' && parts[0] === 'play') {
    const found = findVideo(parts[1]);
    if (!found) return fail(404, 'not_found', 'That video isn’t in the library.');
    if (found.title.preparing) return fail(409, 'needs_preparing', 'This one is being converted so it plays on iPhone. It should be ready tonight.');
    // next: the following episode (stage 2 field). audio_tracks, queue and
    // credits_at are PROPOSED (docs/API.md), so the demo shows them.
    let next = null, queue = [];
    if (found.episode) {
      const eps = found.title.seasons.flatMap((s) => s.episodes.map((e) => ({ s, e })));
      const i = eps.findIndex((x) => x.e.id === found.episode.id);
      queue = eps.slice(i + 1, i + 4).map(({ s, e }) => ({ id: e.id, title: `S${s.number} E${e.number} · ${e.title}`, runtime: e.runtime,
        still: found.title.art ? backdropSvg(found.title.colors.bg, found.title.colors.fg, e.number * 7 + s.number) : null }));
      next = queue[0] ? { id: queue[0].id, title: queue[0].title } : null;
    }
    const audio_tracks = found.title.tech && Number(found.title.tech.audio_channels) >= 5
      ? [{ id: 'a1', label: 'English', lang: 'en', detail: `${found.title.tech.audio_codec} ${found.title.tech.audio_channels}`, default: true },
         { id: 'a2', label: 'English · Commentary', lang: 'en', detail: 'AAC 2.0' },
         { id: 'a3', label: 'Español', lang: 'es', detail: 'AC-3 5.1' }]
      : null;
    return json(200, { url: 'demo/sample.mp4', type: 'video/mp4', start_at: prog()[parts[1]] ? 8 : 0,
      captions: [{ label: 'English', lang: 'en', url: 'demo/sample.en.vtt' }, { label: 'Español', lang: 'es', url: 'demo/sample.en.vtt' /* demo reuses the English file */ }],
      next, queue, credits_at: next ? 9 : null, ...(audio_tracks ? { audio_tracks } : {}),
      ticket: newTicket(parts[1]) });
  }

  if (method === 'POST' && path === '/progress') {
    const { id, seconds, duration, ticket } = body;
    // Playback ticket: must belong to this profile and this video, or nothing is saved.
    if (!ticket || !String(ticket).startsWith(`${S.session}.${id}.`)) {
      return fail(409, 'profile_changed', 'Progress wasn’t saved: the profile changed since this video started.');
    }
    let watched = false;
    if (duration && seconds / duration >= 0.95) { delete prog()[id]; list(S.watched).push(id); watched = true; }
    else prog()[id] = seconds;
    S.hidden[S.session] = (S.hidden[S.session] || []).filter((x) => x !== id); // saving puts it back in Continue watching
    persist();
    return json(200, { watched, ticket: newTicket(id) });
  }

  // Admin: set or clear a title's rating by hand.
  if ((method === 'PUT' || method === 'DELETE') && parts[0] === 'admin' && parts[1] === 'titles' && parts[3] === 'rating') {
    if (me().kind !== 'admin') return fail(403, 'admin_only', 'Only an admin can do that.');
    const t = byId.get(parts[2]);
    if (!t) return fail(404, 'not_found', 'That title isn’t in the library.');
    S.ratings ||= {};
    if (method === 'DELETE') delete S.ratings[t.id];
    else {
      const r = body && body.rating;
      if (![null, 'family', 'teen', 'adult'].includes(r)) return fail(400, 'bad_request', 'Unknown rating.');
      S.ratings[t.id] = { rating: r };
    }
    persist();
    return json(200, { id: t.id, ...effRating(t) });
  }

  return fail(404, 'not_found', 'Not found.');
}

let ticketSeq = 0;
function newTicket(id) { return `${S.session}.${id}.${Date.now()}-${++ticketSeq}`; }

function meBody() {
  const p = me();
  return { profile: { id: p.id, name: p.name, color: p.color, kind: p.kind },
    settings: { ...DEFAULT_SETTINGS, ...(S.settings[p.id] || {}) } };
}

function home() {
  const vis = TITLES.filter(visible);
  const featured = byId.get('vi1a2b');
  const hidden = S.hidden[S.session] || [];
  const cont = Object.entries(prog())
    .filter(([id]) => !hidden.includes(id))
    .map(([id, seconds]) => {
      const f = findVideo(id);
      if (!f || !visible(f.title)) return null;
      const duration = f.episode ? f.episode.runtime : f.title.runtime;
      return { id, title_id: f.title.id, kind: f.episode ? 'episode' : 'movie', title: f.title.title,
        // docs/API.md: episodes carry `show` and `episode` ("S1 E3 · Chords")
        ...(f.episode ? { show: f.title.id, episode: `S${f.season.number} E${f.episode.number} · ${f.episode.title}` } : {}),
        year: f.title.year, art: { still: art(f.title, 'backdrop', 640) }, colors: { bg: f.title.colors.bg, fg: f.title.colors.fg },
        progress: { seconds, duration } };
    }).filter(Boolean);
  const rows = [
    { key: 'continue', title: 'Continue watching', items: cont },
    { key: 'my_list', title: 'My list', items: list(S.myList).map((id) => byId.get(id)).filter((t) => t && visible(t)).map(posterItem) },
    // added_at and art.backdrop on these items are PROPOSED (docs/API.md P4).
    { key: 'recent', title: 'Recently added', items: [...vis].sort((a, b) => a.added - b.added).slice(0, 10).map((t) => ({
      ...posterItem(t), art: { poster: art(t, 'poster', 342), backdrop: art(t, 'backdrop', 640) },
      added_at: new Date(Date.now() - t.added * 2 * 86400000).toISOString(), watched: isWatched(t.id) })) },
    { key: 'shows', title: 'Shows & collections', items: vis.filter((t) => t.kind === 'show').map(posterItem) },
  ].filter((r) => r.items.length);
  const genres = [...new Set(vis.flatMap((t) => t.genres))].sort();
  const f = visible(featured) ? featured : vis[0];
  return {
    featured: { id: f.id, title: f.title, year: f.year, runtime: f.runtime, genres: f.genres, rating: f.rating,
      art: { backdrop: art(f, 'backdrop', 1280), logo: null }, colors: { bg: f.colors.bg, fg: f.colors.fg },
      progress: prog()[f.id] ? { seconds: prog()[f.id], duration: f.runtime } : null },
    rows, genres,
  };
}
