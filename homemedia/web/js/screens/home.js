// Home: featured banner, the Continue watching hub (in progress + new), Pick
// for me, rows of posters, genres.
import { html, useState } from '../../vendor/preact-htm.js';
import { api } from '../api.js';
import { useLoad, useScrollMemory } from '../hooks.js';
import { go, toast, useStore } from '../store.js';
import { runtime } from '../format.js';
import { Art, Avatar, Chip, ContinueTile, EmptyLibrary, Icon, Logo, NewTile, Poster, Problem, Row, SkeletonHome, genreHref } from '../ui.js';
import { playTitle } from './player.js';

export function HomeScreen() {
  const { me } = useStore();
  const { data, error, reload, setData } = useLoad('/home', api.home);
  useScrollMemory('home', !!data);

  const kids = me && me.profile.kind === 'kids';
  const header = html`<header class="home-header">
    <div class="home-brand"><${Logo} />${kids ? html`<span class="kids-badge">KIDS</span>` : null}</div>
    ${me ? html`<${Avatar} profile=${me.profile} onClick=${() => go('/profile')} label="Profile and settings" />` : null}
  </header>`;

  if (error && !data) return html`<main class="screen">${header}<${Problem} error=${error} onRetry=${reload} /></main>`;
  if (!data) return html`<main class="screen">${header}<${SkeletonHome} /></main>`;

  const rows = Object.fromEntries((data.rows || []).map((r) => [r.key, r]));
  const isEmpty = !data.featured && !(data.rows || []).some((r) => r.items && r.items.length);
  if (isEmpty) return html`<main class="screen">${header}<${EmptyLibrary} /></main>`;

  async function remove(item) {
    const order = rows.continue.items;
    const updateItems = (update) => setData((current) => ({
      ...current,
      rows: current.rows.map((r) => r.key === 'continue' ? { ...r, items: update(r.items) } : r),
    }));
    updateItems((items) => items.filter((i) => i.id !== item.id));
    try {
      await api.removeContinue(item.id);
      toast('Removed from Continue watching');
    } catch (err) {
      updateItems((items) => {
        if (items.some((i) => i.id === item.id)) return items;
        const after = order.slice(order.findIndex((i) => i.id === item.id) + 1);
        const index = items.findIndex((i) => after.some((next) => next.id === i.id));
        if (index < 0) return [...items, item];
        return [...items.slice(0, index), item, ...items.slice(index)];
      });
      toast(err.offline ? 'Can’t reach homemedia. Try again in a moment.' : err.message, 'error');
    }
  }

  const known = new Set(['continue', 'my_list', 'recent', 'shows']);
  const posterRow = (r, action) => r && r.items && r.items.length ? html`<${Row} title=${r.title} action=${action}>
      ${r.items.map((it) => html`<${Poster} item=${it} key=${it.id} />`)}
    </${Row}>` : null;

  return html`<main class="screen home">
    ${header}
    ${data.featured ? html`<${Featured} item=${data.featured} />` : null}

    <${Hub} inProgress=${(rows.continue && rows.continue.items) || []} recent=${(rows.recent && rows.recent.items) || []} onRemove=${remove} />

    <div class="pad">
      <button class="pick-card" onClick=${() => toast('Pick for me arrives in the next update.', 'info')}>
        <${Icon} name="dice" size=${34} />
        <span class="pick-text"><span class="pick-title">Pick for me</span><span class="pick-sub">Tell us your mood. We’ll suggest three.</span></span>
        <${Icon} name="chevron" size=${18} stroke=${2.4} />
      </button>
    </div>

    ${posterRow(rows.my_list)}

    ${data.genres && data.genres.length ? html`<section class="row">
      <div class="row-head"><h2>Browse by genre</h2></div>
      <div class="hscroll chips">${data.genres.map((g) => html`<${Chip} href=${genreHref(g)}>${g}</${Chip}>`)}</div>
    </section>` : null}

    ${posterRow(rows.shows)}
    ${(data.rows || []).filter((r) => !known.has(r.key)).map((r) => posterRow(r))}
  </main>`;
}

const HUB_NEW_MAX = 8;
const HUB_TABS = [{ value: 'all', label: 'All' }, { value: 'progress', label: 'In progress' }, { value: 'new', label: 'New' }];

/** Continue watching hub: what you're in the middle of, then what's new and
 *  not started yet, in one row. A tab narrows it to either kind. */
function Hub({ inProgress, recent, onRemove }) {
  const [tab, setTab] = useState('all');
  const started = new Set(inProgress.map((it) => it.title_id || it.id));
  const fresh = recent.filter((it) => !it.watched && !started.has(it.id)).slice(0, HUB_NEW_MAX);
  if (!inProgress.length && !fresh.length) return null;
  const counts = { all: inProgress.length + fresh.length, progress: inProgress.length, new: fresh.length };
  const show = counts[tab] ? tab : 'all';
  return html`<section class="row hub" aria-labelledby="hub-title">
    <div class="row-head hub-head">
      <h2 id="hub-title">Continue watching</h2>
      <div class="hub-tabs" role="group" aria-label="Show">
        ${HUB_TABS.map((t) => html`<button class="hub-tab" aria-pressed=${show === t.value ? 'true' : 'false'} disabled=${!counts[t.value]}
          onClick=${() => setTab(t.value)}>${t.label}<span class="hub-count num">${counts[t.value]}</span></button>`)}
      </div>
      ${fresh.length ? html`<a class="row-link hub-all" href="#/library">See all new</a>` : null}
    </div>
    <div class="hscroll">
      ${show !== 'new' ? inProgress.map((it) => html`<${ContinueTile} item=${it} key=${it.id} onRemove=${onRemove}
        onPlay=${() => playTitle(it.id, { title: it.title, subtitle: it.subtitle })} />`) : null}
      ${show === 'all' && inProgress.length && fresh.length ? html`<div class="hub-divider" aria-hidden="true"><span>New</span></div>` : null}
      ${show !== 'progress' ? fresh.map((it) => html`<${NewTile} item=${it} key=${'n' + it.id} />`) : null}
    </div>
  </section>`;
}

function Featured({ item }) {
  const started = item.progress && item.progress.seconds > 0;
  const meta = [item.year, runtime(item.runtime), (item.genres || []).join(', ')].filter(Boolean).join(' · ');
  const open = () => go('/title/' + encodeURIComponent(item.id));
  const play = () => (item.id.startsWith('sh') ? open() : playTitle(item.id, { title: item.title }));
  const c = item.colors || {};
  return html`<section class=${'featured' + (item.art && item.art.backdrop ? ' has-art' : '')} style=${`--block-bg:${c.bg || 'var(--surface-2)'};--block-fg:${c.fg || 'var(--text)'}`} aria-label=${`Featured: ${item.title}`}>
    <div class="featured-art">
      <${Art} src=${item.art && item.art.backdrop} eager />
    </div>
    <div class="featured-title">
      <span class="eyebrow">Featured tonight</span>
      <${Art} src=${item.art && item.art.logo} alt=${item.title} class="title-logo" eager
        fallback=${html`<div class="title-text"><span class="rule"></span><h2>${item.title}</h2><span class="rule"></span></div>`} />
    </div>
    <div class="featured-band">
      <div class="featured-meta">${meta}</div>
      <div class="featured-actions">
        <button class="btn btn-accent" onClick=${play}><${Icon} name="play" size=${16} />${started ? 'Resume' : 'Play'}</button>
        <button class="btn btn-glass" onClick=${open}>More info</button>
      </div>
    </div>
  </section>`;
}
