// Library: All / Movies / Shows, one genre at a time, sort, poster grid.
import { html, useEffect, useRef, useState } from '../../vendor/preact-htm.js';
import { api, cached } from '../api.js';
import { useLoad, useScrollMemory } from '../hooks.js';
import { go } from '../store.js';
import { plural } from '../format.js';
import { Chip, Poster, Problem, Segmented, SkeletonGrid } from '../ui.js';

const TYPES = [{ value: 'all', label: 'All' }, { value: 'movie', label: 'Movies' }, { value: 'show', label: 'Shows' }];
const SORTS = [{ value: 'added', label: 'Recently added' }, { value: 'title', label: 'A–Z' }, { value: 'year', label: 'Year' }];
const PAGE = 60;

export function LibraryScreen({ query }) {
  const type = TYPES.some((t) => t.value === query.get('type')) ? query.get('type') : 'all';
  const sort = SORTS.some((s) => s.value === query.get('sort')) ? query.get('sort') : 'added';
  const genre = query.get('genre') || '';
  const params = { type, genre, sort, offset: 0, limit: PAGE };
  const key = api.libraryPath(params);

  const { data, error, reload, setData } = useLoad(key, () => api.library(params));
  useScrollMemory(key, !!data);

  // Genre list comes from the Home response.
  const [genres, setGenres] = useState(() => (cached('/home') || {}).genres || []);
  useEffect(() => { if (!genres.length) api.home().then((h) => setGenres(h.genres || []), () => {}); }, []);

  const update = (changes) => {
    const q = new URLSearchParams({ type, sort, genre, ...changes });
    for (const [k, v] of [...q]) if (!v || (k === 'type' && v === 'all') || (k === 'sort' && v === 'added')) q.delete(k);
    const s = q.toString();
    go('/library' + (s ? '?' + s : ''), { replace: true });
  };

  // Load more posters when the end of the grid scrolls into view.
  const [loadingMore, setLoadingMore] = useState(false);
  const sentinel = useRef(null);
  const hasMore = data && data.items.length < data.total;
  useEffect(() => {
    if (!hasMore || !sentinel.current) return;
    const io = new IntersectionObserver(async ([entry]) => {
      if (!entry.isIntersecting || loadingMore) return;
      setLoadingMore(true);
      try {
        const more = await api.library({ ...params, offset: data.items.length });
        setData({ total: more.total, items: [...data.items, ...more.items] });
      } catch { /* the user can scroll again to retry */ }
      setLoadingMore(false);
    }, { rootMargin: '600px' });
    io.observe(sentinel.current);
    return () => io.disconnect();
  }, [data, hasMore, loadingMore]);

  return html`<main class="screen library">
    <div class="pad">
      <h1 class="page-title">${genre || 'Library'}</h1>
      <${Segmented} label="Type" options=${TYPES} value=${type} onChange=${(v) => update({ type: v })} />
    </div>
    <div class="hscroll chips filter-chips" role="group" aria-label="Genre">
      <${Chip} pressed=${!genre} onClick=${() => update({ genre: '' })}>All genres</${Chip}>
      ${genres.map((g) => html`<${Chip} pressed=${g === genre} onClick=${() => update({ genre: g === genre ? '' : g })}>${g}</${Chip}>`)}
    </div>
    <div class="pad library-bar">
      <span class="muted">${data ? plural(data.total, 'title') : ' '}</span>
      <label class="select">
        <span class="visually-hidden">Sort by</span>
        <select value=${sort} onChange=${(e) => update({ sort: e.currentTarget.value })}>
          ${SORTS.map((s) => html`<option value=${s.value}>${s.label}</option>`)}
        </select>
      </label>
    </div>
    <div class="pad">
      ${error && !data ? html`<${Problem} error=${error} onRetry=${reload} />`
        : !data ? html`<${SkeletonGrid} />`
        : data.items.length === 0 ? html`<div class="empty-box">Nothing here yet. Try another genre or type.</div>`
        : html`<div class="grid">${data.items.map((it) => html`<${Poster} item=${it} key=${it.id} showBadge=${false} />`)}</div>`}
      ${hasMore ? html`<div ref=${sentinel} class="grid-more" aria-hidden="true">${loadingMore ? html`<${SkeletonGrid} count=${3} />` : null}</div>` : null}
    </div>
  </main>`;
}
