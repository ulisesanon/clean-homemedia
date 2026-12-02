// Title page: a big artwork "title card" with details and buttons, then (for
// shows) a Seasons selector right under it and a sideways row of episodes.
import { html, useEffect, useRef, useState } from '../../vendor/preact-htm.js';
import { api, forget } from '../api.js';
import { useLoad } from '../hooks.js';
import { back, toast } from '../store.js';
import { percent, plural, rating, runtime } from '../format.js';
import { Art, BackButton, Chip, Icon, Problem, genreHref } from '../ui.js';
import { playTitle } from './player.js';

function findEpisode(t, id) {
  for (const s of t.seasons || []) for (const e of s.episodes) if (e.id === id) return { season: s, episode: e };
  return null;
}
const epCode = (s, e) => `S${s.number} E${e.number}`;

export function TitleScreen({ id }) {
  const { data: t, error, reload, setData } = useLoad(api.titlePath(id), () => api.title(id), [id]);
  useEffect(() => { window.scrollTo(0, 0); }, [id]);

  if (error && !t) return html`<main class="screen title-page"><div class="pad top-bar"><${BackButton} onClick=${() => back('/')} /></div><${Problem} error=${error} onRetry=${reload} /></main>`;
  if (!t) return html`<main class="screen title-page" aria-busy="true">
    <div class="title-hero"><div class="hero-art skeleton"></div>
      <div class="hero-content"><div class="skeleton line" style="width:70%;height:40px"></div><div class="skeleton line" style="width:50%"></div><div class="skeleton" style="height:52px;border-radius:var(--radius-button);margin-top:12px"></div></div></div>
  </main>`;

  return html`<${TitleView} t=${t} setData=${setData} key=${t.id} />`;
}

function TitleView({ t, setData }) {
  const isShow = t.kind === 'show';
  const c = t.colors || {};
  const [busy, setBusy] = useState(false);
  const [showAll, setShowAll] = useState(false);

  // What the big button plays.
  const next = isShow ? findEpisode(t, t.next_up) || (t.seasons && t.seasons[0] && t.seasons[0].episodes[0] ? { season: t.seasons[0], episode: t.seasons[0].episodes[0] } : null) : null;
  let playLabel = 'Play', playId = t.id, restart = false, subtitle = '';
  if (isShow && next) {
    const started = next.episode.progress && next.episode.progress.seconds > 0 && !next.episode.watched;
    playLabel = `${started ? 'Resume' : 'Play'} ${epCode(next.season, next.episode)}`;
    playId = next.episode.id;
    subtitle = `${epCode(next.season, next.episode)} · ${next.episode.title}`;
  } else if (!isShow) {
    if (t.watched) { playLabel = 'Play again'; restart = true; }
    else if (t.progress && t.progress.seconds > 0) playLabel = 'Resume';
  }
  const canPlay = !isShow || !!next;
  const play = (vid = playId, sub = subtitle, fromStart = restart) => playTitle(vid, { title: t.title, subtitle: sub, restart: fromStart });

  async function toggle(field, apiCall, onText, offText) {
    if (busy) return;
    const on = !t[field];
    setBusy(true);
    setData((current) => ({ ...current, [field]: on }));
    try {
      await apiCall(t.id, on);
      forget('/home');
      toast(on ? onText : offText);
    } catch (err) {
      setData((current) => ({ ...current, [field]: t[field] }));
      toast(err.offline ? 'Can’t reach homemedia. Try again in a moment.' : err.message, 'error');
    } finally { setBusy(false); }
  }

  const episodeCount = (t.seasons || []).reduce((n, s) => n + s.episodes.length, 0);
  const eyebrow = isShow ? `Show · ${plural(episodeCount, 'episode')}` : 'Movie';
  const longOverview = (t.overview || '').length > 160;

  return html`<main class="screen title-page" style=${`--tint:${c.tint || 'var(--bg)'};--block-bg:${c.bg || 'var(--surface-2)'};--block-fg:${c.fg || 'var(--text)'}`}>
    <section class="title-hero">
      <div class="hero-art">
        <${Art} src=${t.art && t.art.backdrop} eager fallback=${html`<div class="hero-block"></div>`} />
        <div class="hero-shade"></div>
      </div>
      <div class="hero-back"><${BackButton} onClick=${() => back('/')} /></div>

      <div class="hero-content">
        <span class="eyebrow">${eyebrow}</span>
        <h1 class="hero-title">
          <${Art} src=${t.art && t.art.logo} alt=${t.title} class="title-logo" eager fallback=${html`<span class="hero-title-text">${t.title}</span>`} />
        </h1>
        <div class="hero-meta">
          ${[t.year, runtime(t.runtime)].filter(Boolean).map((m) => html`<span>${m}</span>`)}
          ${t.rating ? html`<span class="rating-badge">${rating(t.rating)}</span>` : null}
        </div>
        ${t.genres && t.genres.length ? html`<div class="hero-genres">${t.genres.map((g) => html`<${Chip} href=${genreHref(g)}>${g}</${Chip}>`)}</div>` : null}
        ${t.overview ? html`<p class=${'hero-overview ' + (showAll ? 'open' : '')}>${t.overview}</p>` : null}
        ${longOverview ? html`<button class="link-btn" aria-expanded=${showAll ? 'true' : 'false'} onClick=${() => setShowAll(!showAll)}>${showAll ? 'Less' : 'More'}</button>` : null}

        <div class="hero-actions">
          <button class="btn btn-accent btn-play" onClick=${() => play()} disabled=${!canPlay}><${Icon} name="play" size=${18} />${playLabel}</button>
          <div class="hero-small-actions">
            <button class="action" aria-pressed=${t.in_my_list ? 'true' : 'false'} disabled=${busy}
              onClick=${() => toggle('in_my_list', api.setMyList, 'Added to My list', 'Removed from My list')}>
              <${Icon} name=${t.in_my_list ? 'check' : 'plus'} size=${20} /><span>My list</span></button>
            <button class="action" aria-pressed=${t.watched ? 'true' : 'false'} disabled=${busy}
              onClick=${() => toggle('watched', api.setWatched, 'Marked as watched', 'Marked as not watched')}>
              <${Icon} name="check" size=${20} stroke=${t.watched ? 3 : 2} /><span>${t.watched ? 'Watched' : 'Mark watched'}</span></button>
            <button class="action" disabled aria-describedby="dl-note"
              onClick=${() => {}}><${Icon} name="download" size=${20} /><span>Download in app</span></button>
          </div>
          <span id="dl-note" class="visually-hidden">Downloads need the homemedia iPhone app, coming later.</span>
        </div>
      </div>
    </section>

    ${isShow ? html`<${Episodes} t=${t} nextId=${next && next.episode.id}
        onPlay=${(s, e) => play(e.id, `${epCode(s, e)} · ${e.title}`, !!e.watched)} />` : null}

    ${(t.directors && t.directors.length) || (t.cast && t.cast.length) ? html`<section class="pad credits">
      ${t.directors && t.directors.length ? html`<div class="credit-line"><span class="muted">Directed by</span>${t.directors.map((p) => html`<span class="name-chip">${p.name}</span>`)}</div>` : null}
      ${t.cast && t.cast.length ? html`<div class="credit-line"><span class="muted">Starring</span>${t.cast.map((p) => html`<span class="name-chip">${p.name}</span>`)}</div>` : null}
    </section>` : null}
  </main>`;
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
  return html`<section class="episodes">
    <div class="season-picker hscroll chips" role="group" aria-label="Season">
      ${seasons.map((s) => html`<${Chip} pressed=${s.number === season.number} onClick=${() => setSeasonNo(s.number)}>Season ${s.number}</${Chip}>`)}
    </div>
    <div class="row-head pad"><h2>Episodes</h2><span class="muted">${plural(season.episodes.length, 'episode')}</span></div>
    <div class="hscroll episode-row" ref=${rowRef}>
      ${season.episodes.map((e) => {
        const pct = e.watched ? 100 : percent(e.progress);
        const status = e.watched ? 'Watched' : e.new ? 'New' : pct > 0 ? `${runtime(e.progress.duration - e.progress.seconds) || '1 min'} left` : '';
        return html`<button class="episode" key=${e.id} data-next=${e.id === nextId ? 'true' : 'false'} onClick=${() => onPlay(season, e)}
            aria-label=${`Episode ${e.number}, ${e.title}${status ? ', ' + status : ''}`}>
          <div class="episode-frame">
            <${Art} src=${e.still} fallback=${html`<div class="episode-block"><span>E${e.number}</span></div>`} />
            <span class="episode-play"><${Icon} name="play" size=${18} /></span>
            ${e.new && !e.watched ? html`<span class="episode-new">New</span>` : null}
          </div>
          <div class=${'bar episode-bar ' + (pct ? '' : 'empty')}><div class="bar-fill" style=${`width:${pct}%`}></div></div>
          <div class="episode-title"><span class="muted">E${e.number}</span> ${e.title}</div>
          <div class="episode-sub">${[runtime(e.runtime), status].filter(Boolean).join(' · ')}</div>
        </button>`;
      })}
    </div>
  </section>`;
}
