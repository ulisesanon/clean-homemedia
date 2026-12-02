// Home: featured banner, Continue watching, Pick for me, rows of posters, genres.
import { html } from '../../vendor/preact-htm.js';
import { api } from '../api.js';
import { useLoad, useScrollMemory } from '../hooks.js';
import { go, toast, useStore } from '../store.js';
import { runtime } from '../format.js';
import { Art, Avatar, Chip, ContinueTile, EmptyLibrary, Icon, Logo, Poster, Problem, Row, SkeletonHome, genreHref } from '../ui.js';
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

    ${rows.continue && rows.continue.items.length ? html`<${Row} title=${rows.continue.title} class="row-tiles">
      ${rows.continue.items.map((it) => html`<${ContinueTile} item=${it} key=${it.id} onRemove=${remove}
        onPlay=${() => playTitle(it.id, { title: it.title, subtitle: it.subtitle })} />`)}
    </${Row}>` : null}

    <div class="pad">
      <button class="pick-card" onClick=${() => toast('Pick for me arrives in the next update.', 'info')}>
        <${Icon} name="dice" size=${34} />
        <span class="pick-text"><span class="pick-title">Pick for me</span><span class="pick-sub">Tell us your mood. We’ll suggest three.</span></span>
        <${Icon} name="chevron" size=${18} stroke=${2.4} />
      </button>
    </div>

    ${posterRow(rows.my_list)}
    ${posterRow(rows.recent, html`<a class="row-link" href="#/library">See all</a>`)}

    ${data.genres && data.genres.length ? html`<section class="row">
      <div class="row-head"><h2>Browse by genre</h2></div>
      <div class="hscroll chips">${data.genres.map((g) => html`<${Chip} href=${genreHref(g)}>${g}</${Chip}>`)}</div>
    </section>` : null}

    ${posterRow(rows.shows)}
    ${(data.rows || []).filter((r) => !known.has(r.key)).map((r) => posterRow(r))}
  </main>`;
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
