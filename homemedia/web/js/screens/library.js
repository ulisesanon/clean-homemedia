// Library: All / Movies / Shows, filters (unwatched, genre, decade, picture
// size), sort, and a poster grid that loads 60 at a time as you scroll.
import { html, useEffect, useLayoutEffect, useRef, useState } from '../../vendor/preact-htm.js';
import { api, cached } from '../api.js';
import { signedOut, useLoad, useScrollMemory } from '../hooks.js';
import { go, state } from '../store.js';
import { count } from '../format.js';
import { Icon, LargeTitle, Poster, Problem, Segmented, SkeletonGrid } from '../ui.js';

const TYPES = [{ value: 'all', label: 'All' }, { value: 'movie', label: 'Movies' }, { value: 'show', label: 'Shows' }];
const SORTS = [{ value: 'added', label: 'Recently added' }, { value: 'title', label: 'A–Z' }, { value: 'year', label: 'Year' }];
const RES_LABEL = { '4k': '4K', '1080p': '1080p', '720p': '720p', sd: 'SD' };
const PAGE = 60;

// The filter choices the server offers (proposed `facets`). Kept between
// filter changes so the bar doesn't flicker while the next page loads.
let lastFacets = null;

export function LibraryScreen({ query }) {
  const type = TYPES.some((t) => t.value === query.get('type')) ? query.get('type') : 'all';
  const sort = SORTS.some((s) => s.value === query.get('sort')) ? query.get('sort') : 'added';
  const genre = query.get('genre') || '';
  const unwatched = query.get('unwatched') === '1';
  const decade = /^\d{4}$/.test(query.get('decade') || '') ? query.get('decade') : '';
  const resolution = RES_LABEL[query.get('res')] ? query.get('res') : '';
  const params = { type, genre, sort, unwatched, decade, resolution, offset: 0, limit: PAGE };
  const key = api.libraryPath(params);
  return html`<${LibraryResults} key=${key} cacheKey=${key} params=${params} />`;
}

function LibraryResults({ cacheKey, params }) {
  const { type, sort, genre, unwatched, decade, resolution } = params;

  const { data, error, reload, setData } = useLoad(cacheKey, () => api.library(params));
  useScrollMemory(cacheKey, !!data);
  if (data && data.facets) lastFacets = data.facets;
  const facets = (data && data.facets) || lastFacets;

  // Genre list: from the server's facets, else from the Home response.
  const [homeGenres, setHomeGenres] = useState(() => (cached('/home') || {}).genres || []);
  useEffect(() => { if (!homeGenres.length) api.home().then((h) => setHomeGenres(h.genres || []), () => {}); }, []);
  const genres = (facets && facets.genres) || homeGenres;

  // Filters live in the address (#/library?genre=Comedy&unwatched=1&decade=1950&res=4k).
  const current = { type, sort, genre, unwatched: unwatched ? '1' : '', decade, res: resolution };
  const update = (changes) => {
    const q = new URLSearchParams({ ...current, ...changes });
    for (const [k, v] of [...q]) if (!v || (k === 'type' && v === 'all') || (k === 'sort' && v === 'added')) q.delete(k);
    const s = q.toString();
    go('/library' + (s ? '?' + s : ''), { replace: true });
  };
  const active = [genre, unwatched, decade, resolution].filter(Boolean).length;
  const clear = () => update({ genre: '', unwatched: '', decade: '', res: '' });

  // Load more posters when the end of the grid scrolls into view.
  const [pageStatus, setPageStatus] = useState('idle');
  const pending = useRef(false);
  const activeKey = useRef(cacheKey);
  useLayoutEffect(() => () => { activeKey.current = null; }, []);
  const sentinel = useRef(null);
  const hasMore = data && data.items.length < data.total;

  async function loadMore() {
    if (pending.current || activeKey.current !== cacheKey) return;
    pending.current = true;
    setPageStatus('loading');
    const offset = data.items.length;
    const session = state.sessionGeneration; // which login this request belongs to
    try {
      const more = await api.library({ ...params, offset });
      if (activeKey.current !== cacheKey) return;
      setData((current) => ({ total: more.total, items: [...current.items, ...more.items] }));
      setPageStatus('idle');
    } catch (err) {
      // Login expired: back to "Who's watching?", but only if this request belongs to the
      // current login and filter (a late answer from an earlier login must not log out the new one).
      if (err.status === 401) {
        if (state.sessionGeneration === session && activeKey.current === cacheKey) signedOut();
        return;
      }
      if (activeKey.current === cacheKey) setPageStatus('error');
    } finally {
      pending.current = false;
    }
  }

  useEffect(() => {
    if (!hasMore || !sentinel.current || pageStatus !== 'idle') return;
    let observing = true;
    const io = new IntersectionObserver(([entry]) => {
      if (!observing || !entry.isIntersecting) return;
      observing = false;
      io.disconnect();
      loadMore();
    }, { rootMargin: '600px' });
    io.observe(sentinel.current);
    return () => { observing = false; io.disconnect(); };
  }, [data, hasMore, pageStatus]);

  const total = data ? data.total : null;
  return html`<main class="screen library with-navbar">
    <${LargeTitle} title=${genre || 'Library'}
      sub=${html`<span class="library-count num" aria-live="polite">${total === null ? '' : `${count(total)} ${total === 1 ? 'title' : 'titles'}`}</span>`} />
    <div class="filter-bar">
      <div class="pad filter-bar-inner">
        <${Segmented} label="Type" options=${TYPES} value=${type} onChange=${(v) => update({ type: v })} class="filter-type" />
        <div class="filter-tools hscroll" role="group" aria-label="Filters">
          ${facets && facets.unwatched ? html`<button class="filter-btn" aria-pressed=${unwatched ? 'true' : 'false'} onClick=${() => update({ unwatched: unwatched ? '' : '1' })}>
            <span class="filter-box" aria-hidden="true">${unwatched ? html`<${Icon} name="check" size=${12} stroke=${3} />` : null}</span>Unwatched</button>` : null}
          <${FilterSelect} label="Genre" value=${genre} onChange=${(v) => update({ genre: v })}
            options=${[{ value: '', label: 'All' }, ...genres.map((g) => ({ value: g, label: g }))]} />
          ${facets && facets.decades && facets.decades.length ? html`<${FilterSelect} label="Year" value=${decade} onChange=${(v) => update({ decade: v })}
            options=${[{ value: '', label: 'Any' }, ...facets.decades.map((d) => ({ value: String(d), label: `${d}s` }))]} />` : null}
          ${facets && facets.resolutions && facets.resolutions.length ? html`<${FilterSelect} label="Quality" value=${resolution} onChange=${(v) => update({ res: v })}
            options=${[{ value: '', label: 'Any' }, ...facets.resolutions.filter((r) => RES_LABEL[r]).map((r) => ({ value: r, label: RES_LABEL[r] }))]} />` : null}
          <${FilterSelect} label="Sort" value=${sort} onChange=${(v) => update({ sort: v })} options=${SORTS} />
          ${active ? html`<button class="filter-clear" onClick=${clear}>Clear <span class="num">(${active})</span></button>` : null}
        </div>
      </div>
    </div>
    <div class="pad library-body">
      ${error && !data ? html`<${Problem} error=${error} onRetry=${reload} />`
        : !data ? html`<${SkeletonGrid} />`
        : data.items.length === 0 ? html`<div class="empty-box">
            <p>${active ? 'Nothing matches these filters.' : 'Nothing here yet. Try another genre or type.'}</p>
            ${active ? html`<button class="btn btn-outline" onClick=${clear}>Clear filters</button>` : null}
          </div>`
        : html`<div class="grid">${data.items.map((it) => html`<${Poster} item=${it} key=${it.id} showBadge=${false} />`)}</div>`}
      ${hasMore ? html`<div class="grid-more" ref=${sentinel}>
        ${pageStatus === 'error' ? html`<button class="btn btn-outline" onClick=${loadMore}>Retry loading more</button>`
          : pageStatus === 'loading' ? html`<${SkeletonGrid} count=${6} />` : null}
      </div>` : null}
      ${data && data.items.length && !hasMore && data.total > PAGE ? html`<p class="grid-end num">All ${count(data.total)} titles shown</p>` : null}
    </div>
  </main>`;
}

/** A compact dropdown with its name shown inside: "Genre  All ▾". */
function FilterSelect({ label, value, options, onChange }) {
  const chosen = options.find((o) => o.value === value) || options[0];
  const isSet = value !== options[0].value && label !== 'Sort';
  return html`<label class=${'filter-select ' + (isSet ? 'is-set' : '')}>
    <span class="filter-label">${label}</span>
    <span class="filter-value">${chosen.label}</span>
    <${Icon} name="chevronDown" size=${14} stroke=${2.2} />
    <select value=${value} onChange=${(e) => onChange(e.currentTarget.value)} aria-label=${label}>
      ${options.map((o) => html`<option value=${o.value}>${o.label}</option>`)}
    </select>
  </label>`;
}
