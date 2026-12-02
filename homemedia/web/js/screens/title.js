// Title page: a big artwork "title card" with details and buttons, then (for
// shows) a Seasons selector right under it and a sideways row of episodes.
import { html, useEffect, useRef, useState } from '../../vendor/preact-htm.js';
import { api, forget } from '../api.js';
import { useLoad } from '../hooks.js';
import { back, toast, useStore } from '../store.js';
import { bytes, left, percent, plural, rating, resolutionLabel, runtime } from '../format.js';
import { Art, BackButton, Chip, Icon, PosterArt, Problem, genreHref } from '../ui.js';
import { playTitle } from './player.js';

function findEpisode(t, id) {
  for (const s of t.seasons || []) for (const e of s.episodes) if (e.id === id) return { season: s, episode: e };
  return null;
}
const epCode = (s, e) => `S${s.number} E${e.number}`;
const two = (n) => String(n).padStart(2, '0');

export function TitleScreen({ id }) {
  const { data: t, error, reload, setData } = useLoad(api.titlePath(id), () => api.title(id), [id]);
  useEffect(() => { window.scrollTo(0, 0); }, [id]);

  if (error && !t) return html`<main class="screen title-page title-problem">
    <div class="pad top-bar"><${BackButton} onClick=${() => back('/')} /></div>
    <${Problem} error=${error} onRetry=${reload} />
  </main>`;
  if (!t) return html`<${TitleSkeleton} />`;

  return html`<${TitleView} t=${t} setData=${setData} key=${t.id} />`;
}

/** Grey blocks in the same places as the real page (no spinner). */
function TitleSkeleton() {
  return html`<main class="screen title-page" aria-busy="true" aria-label="Loading">
    <section class="title-hero">
      <div class="hero-art skeleton" aria-hidden="true"></div>
      <div class="hero-back"><${BackButton} onClick=${() => back('/')} /></div>
      <div class="hero-content" aria-hidden="true">
        <div class="skeleton sk-line" style="width:30%"></div>
        <div class="skeleton sk-title"></div>
        <div class="skeleton sk-line" style="width:55%"></div>
        <div class="skeleton sk-line" style="width:90%"></div>
        <div class="skeleton sk-line" style="width:75%"></div>
        <div class="hero-actions">
          <div class="skeleton sk-play"></div>
          <div class="skeleton sk-actions"></div>
        </div>
      </div>
    </section>
    <div class="episodes" aria-hidden="true">
      <div class="pad"><div class="skeleton sk-tabs"></div></div>
      <div class="hscroll episode-row">
        ${[1, 2, 3, 4].map(() => html`<div class="episode"><div class="skeleton episode-frame"></div>
          <div class="skeleton sk-line" style="width:70%;margin-top:var(--space-3)"></div></div>`)}
      </div>
    </div>
  </main>`;
}

function TitleView({ t, setData }) {
  const isShow = t.kind === 'show';
  const c = t.colors || {};
  const [busy, setBusy] = useState('');
  const [showAll, setShowAll] = useState(false);

  // What the big button plays.
  const next = isShow ? findEpisode(t, t.next_up) || (t.seasons && t.seasons[0] && t.seasons[0].episodes[0] ? { season: t.seasons[0], episode: t.seasons[0].episodes[0] } : null) : null;
  let playLabel = 'Play', playId = t.id, restart = false, subtitle = '';
  if (isShow && next) {
    const started = next.episode.progress && next.episode.progress.seconds > 0 && !next.episode.watched;
    playLabel = `${started ? 'Resume' : 'Play'} ${epCode(next.season, next.episode)}`;
    playId = next.episode.id;
    restart = !!next.episode.watched; // already watched: start from the beginning, not near the end
    subtitle = `${epCode(next.season, next.episode)} · ${next.episode.title}`;
  } else if (!isShow) {
    if (t.watched) { playLabel = 'Play again'; restart = true; }
    else if (t.progress && t.progress.seconds > 0) playLabel = 'Resume';
  }
  const canPlay = !isShow || !!next;
  const play = (vid = playId, sub = subtitle, fromStart = restart) => playTitle(vid, { title: t.title, subtitle: sub, restart: fromStart });

  // `busy` names the field being saved ('' when idle): both toggles wait, the
  // one being saved shows the saving line.
  async function toggle(field, apiCall, onText, offText) {
    if (busy) return;
    const on = !t[field];
    setBusy(field);
    setData((current) => ({ ...current, [field]: on }));
    try {
      await apiCall(t.id, on);
      forget('/home');
      toast(on ? onText : offText);
    } catch (err) {
      setData((current) => ({ ...current, [field]: t[field] }));
      toast(err.offline ? 'Can’t reach homemedia. Try again in a moment.' : err.message, 'error');
    } finally { setBusy(''); }
  }

  const seasons = t.seasons || [];
  const episodeCount = seasons.reduce((n, s) => n + s.episodes.length, 0);
  const eyebrow = isShow
    ? [`Show`, seasons.length > 1 ? plural(seasons.length, 'season') : null, plural(episodeCount, 'episode')].filter(Boolean)
    : ['Movie'];
  const longOverview = (t.overview || '').length > 120;
  const hasArt = !!(t.art && t.art.backdrop);
  const meta = [t.year, runtime(t.runtime)].filter(Boolean);
  // Technical details are optional (proposed in docs/API.md): show what's there.
  const tech = t.tech || {};
  const specs = [resolutionLabel(tech.resolution), tech.hdr, tech.audio_channels && Number(tech.audio_channels) >= 5 ? tech.audio_channels : null].filter(Boolean);

  return html`<main class="screen title-page" style=${`--tint:${c.tint || 'var(--bg)'};--block-bg:${c.bg || 'var(--surface-2)'};--block-fg:${c.fg || 'var(--text)'}`}>
    <section class=${'title-hero ' + (hasArt ? 'has-art' : 'no-art')}>
      <div class="hero-art">
        <${Art} src=${hasArt && t.art.backdrop} eager fallback=${html`<div class="hero-block" aria-hidden="true"></div>`} />
        <div class="hero-shade"></div>
      </div>
      <div class="hero-back"><${BackButton} onClick=${() => back('/')} /></div>

      <div class="hero-content">
        <p class="eyebrow num">${eyebrow.map((x) => html`<span>${x}</span>`)}</p>
        <h1 class="hero-title">
          <${Art} src=${t.art && t.art.logo} alt=${t.title} class="title-logo" eager fallback=${html`<span class="hero-title-text">${t.title}</span>`} />
        </h1>
        ${meta.length || specs.length || t.rating ? html`<div class="hero-meta num">
          ${meta.map((m) => html`<span>${m}</span>`)}
          ${specs.map((m) => html`<span class="spec">${m}</span>`)}
          ${t.rating ? html`<span class="rating-badge" title="Rating">${rating(t.rating)}</span>` : null}
        </div>` : null}
        ${t.genres && t.genres.length ? html`<div class="hero-genres" aria-label="Genres">${t.genres.map((g) => html`<${Chip} href=${genreHref(g)}>${g}</${Chip}>`)}</div>` : null}
        ${t.overview ? html`<p class=${'hero-overview ' + (showAll ? 'open' : '')} id="overview">${t.overview}</p>` : null}
        ${longOverview ? html`<button class="link-btn more-btn" aria-controls="overview" aria-expanded=${showAll ? 'true' : 'false'} onClick=${() => setShowAll(!showAll)}>${showAll ? 'Less' : 'More'}</button>` : null}

        <div class="hero-actions">
          <button class="btn btn-accent btn-play" onClick=${() => play()} disabled=${!canPlay}><${Icon} name="play" size=${18} />${playLabel}</button>
          <div class="hero-small-actions" role="group" aria-label="More actions">
            <button class=${'action ' + (busy === 'in_my_list' ? 'is-busy' : '')} aria-pressed=${t.in_my_list ? 'true' : 'false'}
              aria-busy=${busy === 'in_my_list' ? 'true' : undefined} disabled=${!!busy}
              onClick=${() => toggle('in_my_list', api.setMyList, 'Added to My list', 'Removed from My list')}>
              <${Icon} name=${t.in_my_list ? 'check' : 'plus'} size=${20} /><span>My list</span></button>
            <button class=${'action ' + (busy === 'watched' ? 'is-busy' : '')} aria-pressed=${t.watched ? 'true' : 'false'}
              aria-busy=${busy === 'watched' ? 'true' : undefined} disabled=${!!busy}
              onClick=${() => toggle('watched', api.setWatched, 'Marked as watched', 'Marked as not watched')}>
              <${Icon} name="check" size=${20} /><span>${t.watched ? 'Watched' : 'Mark watched'}</span></button>
            <button class="action" disabled aria-describedby="dl-note" title="Downloads need the homemedia iPhone app, coming later.">
              <${Icon} name="download" size=${20} /><span>Download in app</span></button>
          </div>
          <span id="dl-note" class="visually-hidden">Downloads need the homemedia iPhone app, coming later.</span>
        </div>
      </div>
    </section>

    ${isShow ? html`<${Episodes} t=${t} nextId=${next && next.episode.id}
        onPlay=${(s, e) => play(e.id, `${epCode(s, e)} · ${e.title}`, !!e.watched)} />` : null}

    <${About} t=${t} setData=${setData} />
  </main>`;
}

/** Poster, credits and the technical spec sheet, side by side on wide screens. */
function About({ t, setData }) {
  const { me } = useStore();
  const isAdmin = !!(me && me.profile.kind === 'admin');
  const directors = t.directors || [], cast = t.cast || [];
  const tech = t.tech;
  const rows = tech ? [
    ['Video', [resolutionLabel(tech.resolution) && `${resolutionLabel(tech.resolution)}${tech.resolution && resolutionLabel(tech.resolution) !== tech.resolution ? ` (${tech.resolution})` : ''}`, tech.hdr, tech.video_codec].filter(Boolean).join(' · ')],
    ['Audio', [tech.audio_codec, tech.audio_channels].filter(Boolean).join(' · ')],
    ['File', [tech.container, bytes(tech.size)].filter(Boolean).join(' · ')],
  ].filter(([, v]) => v) : [];
  if (!directors.length && !cast.length && !rows.length && !isAdmin) return null;
  const names = (list) => html`<span class="credit-names">${list.map((p) => html`<span class="name-chip">${p.name}</span>`)}</span>`;
  return html`<section class="pad about" aria-label="About this title">
    <div class="about-poster" aria-hidden="true"><${PosterArt} item=${t} /></div>
    ${directors.length || cast.length ? html`<div class="about-block">
      <h2 class="about-head">Credits</h2>
      <div class="list-group">
        ${directors.length ? html`<div class="credit-line"><span class="credit-label">Directed by</span>${names(directors)}</div>` : null}
        ${cast.length ? html`<div class="credit-line"><span class="credit-label">Starring</span>${names(cast)}</div>` : null}
      </div>
    </div>` : null}
    ${rows.length ? html`<div class="about-block">
      <h2 class="about-head">Technical</h2>
      <dl class="list-group spec-sheet num">${rows.map(([k, v]) => html`<div class="credit-line"><dt class="credit-label">${k}</dt><dd>${v}</dd></div>`)}</dl>
    </div>` : null}
    ${isAdmin ? html`<${AdminRating} t=${t} setData=${setData} />` : null}
  </section>`;
}

// Admin only: set the rating by hand (e.g. so your own videos show on the Kids
// profile), or go back to automatic (Family folder, then TMDB). docs/API.md, Admin.
const RATING_CHOICES = [
  { value: 'auto', label: 'Automatic' },
  { value: 'family', label: 'Family' },
  { value: 'teen', label: 'Teen' },
  { value: 'adult', label: 'Adult' },
  { value: 'none', label: 'Not rated' },
];
const SOURCE_TEXT = {
  admin: 'Set by you.',
  folder: 'From the Family folder it’s in.',
  tmdb: 'From TMDB.',
};
function AdminRating({ t, setData }) {
  const [busy, setBusy] = useState(false);
  const value = t.rating_source === 'admin' ? (t.rating || 'none') : 'auto';
  const chosen = RATING_CHOICES.find((o) => o.value === value) || RATING_CHOICES[0];
  const note = t.rating_source === 'admin' || t.rating_source === 'folder' || t.rating_source === 'tmdb'
    ? SOURCE_TEXT[t.rating_source] : 'Not known, so hidden from Kids.';
  async function change(next) {
    if (next === value || busy) return;
    setBusy(true);
    try {
      const res = await api.setRating(t.id, next === 'none' ? null : next);
      setData((cur) => ({ ...cur, rating: res.rating, rating_source: res.rating_source }));
      forget('/home'); forget('/library');
      const label = RATING_CHOICES.find((o) => o.value === next).label;
      toast(next === 'auto' ? 'Rating set back to automatic' : `Rating set to ${label}`);
    } catch (err) {
      toast(err.offline ? 'Can’t reach homemedia, so the rating wasn’t changed.' : err.message, 'error');
    } finally { setBusy(false); }
  }
  return html`<div class="about-block">
    <h2 class="about-head">Rating <span class="muted">· admin only</span></h2>
    <div class="list-group">
      <div class="credit-line rating-line">
        <span class="credit-label">Rating</span>
        <span class="rating-control">
          <label class=${'filter-select ' + (value !== 'auto' ? 'is-set' : '')} aria-busy=${busy ? 'true' : undefined}>
            <span class="filter-value">${chosen.label}${value === 'auto' && t.rating ? ` (${rating(t.rating)})` : ''}</span>
            <${Icon} name="chevronDown" size=${14} stroke=${2.2} />
            <select aria-label="Rating" value=${value} disabled=${busy} onChange=${(e) => change(e.currentTarget.value)}>
              ${RATING_CHOICES.map((o) => html`<option value=${o.value}>${o.label}</option>`)}
            </select>
          </label>
          <span class="rating-note muted">${note} Only Family titles show on the Kids profile.</span>
        </span>
      </div>
    </div>
  </div>`;
}

function Episodes({ t, nextId, onPlay }) {
  const seasons = t.seasons || [];
  const startSeason = (seasons.find((s) => s.episodes.some((e) => e.id === nextId)) || seasons[0] || {}).number;
  const [seasonNo, setSeasonNo] = useState(startSeason);
  const season = seasons.find((s) => s.number === seasonNo) || seasons[0];
  const rowRef = useRef(null);

  // Bring the episode that's up next into view.
  useEffect(() => {
    const row = rowRef.current;
    if (!row) return;
    const el = row.querySelector('[data-next="true"]');
    row.scrollLeft = el ? Math.max(0, el.offsetLeft - row.offsetLeft - 16) : 0;
  }, [seasonNo]);

  if (!season) return null;
  const many = seasons.length > 1;
  return html`<section class="episodes" aria-label="Episodes">
    <div class="season-bar pad">
      ${many
        ? html`<label class="season-menu">
            <span class="season-menu-text num">Season ${season.number}</span>
            <${Icon} name="chevronDown" size=${16} stroke=${2.4} />
            <select aria-label="Season" value=${String(season.number)} onChange=${(e) => setSeasonNo(Number(e.currentTarget.value))}>
              ${seasons.map((s) => html`<option value=${String(s.number)}>Season ${s.number} (${plural(s.episodes.length, 'episode')})</option>`)}
            </select>
          </label>`
        : html`<h2 class="season-single num">Season ${season.number}</h2>`}
      <span class="season-count num">${plural(season.episodes.length, 'episode')}</span>
    </div>
    <div class="hscroll episode-row" ref=${rowRef}>
      ${season.episodes.map((e) => {
        const pct = e.watched ? 100 : percent(e.progress);
        const status = e.watched ? 'Watched' : e.new ? 'New' : pct > 0 ? left(e.progress) : '';
        const isNext = e.id === nextId;
        return html`<button class="episode" key=${e.id} data-next=${isNext ? 'true' : 'false'} onClick=${() => onPlay(season, e)}
            aria-label=${`Episode ${e.number}, ${e.title}${isNext ? ', up next' : ''}${status ? ', ' + status : ''}`}>
          <div class="episode-frame">
            <${Art} src=${e.still} fallback=${html`<div class="episode-block"><span class="num">E${two(e.number)}</span></div>`} />
            <span class="episode-code num">E${two(e.number)}</span>
            <span class="episode-play"><${Icon} name="play" size=${16} /></span>
            <div class=${'episode-bar ' + (pct ? '' : 'empty')}><div class="bar-fill" style=${`width:${pct}%`}></div></div>
          </div>
          ${isNext ? html`<div class="episode-next">Up next</div>` : null}
          <div class="episode-title">${e.title}</div>
          <div class="episode-sub num">
            <span>${runtime(e.runtime)}</span>
            ${status ? html`<span class=${'episode-status ' + (e.new && !e.watched ? 'is-new' : '')}>${status}</span>` : null}
          </div>
        </button>`;
      })}
    </div>
  </section>`;
}
