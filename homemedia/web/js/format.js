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

/** Time left, e.g. "34 min left" */
export function left(progress) {
  if (!progress || !progress.duration) return '';
  if (progress.label) return progress.label;
  const rest = Math.max(0, progress.duration - progress.seconds);
  return `${runtime(rest) || '1 min'} left`;
}

export function percent(progress) {
  if (!progress || !progress.duration) return 0;
  return Math.max(0, Math.min(100, (progress.seconds / progress.duration) * 100));
}

const RATINGS = { family: 'Family', teen: 'Teen', mature: 'Mature' };
export function rating(r) { return RATINGS[r] || (r ? r[0].toUpperCase() + r.slice(1) : ''); }

export function initial(name) { return (name || '?').trim().charAt(0).toUpperCase(); }

export function plural(n, word, many = word + 's') { return `${n} ${n === 1 ? word : many}`; }
