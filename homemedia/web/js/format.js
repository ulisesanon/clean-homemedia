// Turning numbers from the server into words people read.

/** 9180 → "2h 33m"; 660 → "11 min" */
export function runtime(seconds) {
  if (!seconds) return '';
  const m = Math.max(1, Math.round(seconds / 60));
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60), r = m % 60;
  return r ? `${h}h ${r}m` : `${h}h`;
}

/** 3725 → "1:02:05"; 65 → "1:05" (player clock) */
export function clock(seconds) {
  if (!isFinite(seconds) || seconds < 0) seconds = 0;
  const s = Math.floor(seconds % 60), m = Math.floor(seconds / 60) % 60, h = Math.floor(seconds / 3600);
  const ss = String(s).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${ss}` : `${m}:${ss}`;
}

/** Time left, e.g. "34 min left"; under a minute: "Less than a minute left" */
export function left(progress) {
  if (!progress || !progress.duration) return '';
  if (progress.label) return progress.label;
  const rest = Math.max(0, progress.duration - progress.seconds);
  if (rest < 60) return 'Less than a minute left';
  return `${runtime(rest)} left`;
}

export function percent(progress) {
  if (!progress || !progress.duration) return 0;
  return Math.max(0, Math.min(100, (progress.seconds / progress.duration) * 100));
}

const RATINGS = { family: 'Family', teen: 'Teen', adult: 'Adult', mature: 'Adult' };
export function rating(r) { return RATINGS[r] || (r ? r[0].toUpperCase() + r.slice(1) : ''); }

export function initial(name) { return (name || '?').trim().charAt(0).toUpperCase(); }

export function plural(n, word, many = word + 's') { return `${n} ${n === 1 ? word : many}`; }

/** Picture size from the server's tech details: "2160p" → "4K". */
export function resolutionLabel(r) {
  if (!r) return '';
  const n = parseInt(r, 10);
  if (n >= 2000) return '4K';
  if (n >= 1000) return '1080p';
  if (n >= 700) return '720p';
  return 'SD';
}

/** 18400000000 → "18.4 GB" */
export function bytes(n) {
  if (!n) return '';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let i = 0;
  while (n >= 1000 && i < units.length - 1) { n /= 1000; i++; }
  return `${n >= 100 || i === 0 ? Math.round(n) : n.toFixed(1)} ${units[i]}`;
}

/** 1482 → "1,482" */
export function count(n) { return Number(n || 0).toLocaleString('en-US'); }

/** "2026-11-30T…" → "Added 2 days ago" (empty when there's no date). */
export function addedAgo(iso, now = Date.now()) {
  const t = Date.parse(iso || '');
  if (!t) return '';
  const days = Math.floor((now - t) / 86400000);
  if (days <= 0) return 'Added today';
  if (days === 1) return 'Added yesterday';
  if (days < 14) return `Added ${days} days ago`;
  if (days < 60) return `Added ${Math.floor(days / 7)} weeks ago`;
  return `Added ${Math.floor(days / 30)} months ago`;
}
