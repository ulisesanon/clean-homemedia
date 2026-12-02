// Player: the iPhone's own video player underneath (so AirPlay and Picture in
// Picture work) with homemedia's controls on top: close, title, AirPlay,
// captions, a settings panel (subtitles + timing, audio track, speed, up next),
// −10 s / play / +10 s, the timeline, and an "Up next" card at the credits.
import { html, useEffect, useRef, useState } from '../../vendor/preact-htm.js';
import { api, forget } from '../api.js';
import { back, go, toast, useStore, sessionChangedElsewhere } from '../store.js';
import { clock, runtime } from '../format.js';
import { Art, Icon, Problem } from '../ui.js';

// Title and episode name for the player's top bar, passed from the screen
// that started playback.
const contexts = new Map();
export function playTitle(id, ctx = {}) {
  contexts.set(id, ctx);
  go('/play/' + encodeURIComponent(id));
}
/** Start the next episode in place of this one (Back still returns to the title page). */
function playNext(next, ctx) {
  contexts.set(next.id, { title: ctx.title, subtitle: next.title, backTo: ctx.backTo });
  go('/play/' + encodeURIComponent(next.id), { replace: true });
}

const SAVE_EVERY = 10; // seconds between progress saves
const HIDE_AFTER = 3000; // ms before controls fade while playing
const COUNTDOWN = 8; // seconds before the next episode starts (docs/UI.md)
const SPEEDS = [0.5, 0.75, 1, 1.25, 1.5, 2];
const SYNC_STEP = 0.25; // seconds per tap on subtitle timing
const SYNC_MAX = 10;

/** Move every caption by `offset` seconds (positive = later), from the original times. */
function shiftCues(video, offset) {
  for (const track of video.textTracks) {
    if (!track.cues) continue;
    for (const cue of [...track.cues]) { // copy: the live list re-sorts as times change
      if (cue.hmStart === undefined) { cue.hmStart = cue.startTime; cue.hmEnd = cue.endTime; }
      cue.startTime = Math.max(0, cue.hmStart + offset);
      cue.endTime = Math.max(cue.startTime + 0.1, cue.hmEnd + offset);
    }
  }
}
const signed = (n) => `${n > 0 ? '+' : n < 0 ? '−' : '±'}${Math.abs(n).toFixed(2).replace(/0$/, '')} s`;
const speedLabel = (s) => `${s}×`;

export function PlayerScreen({ id }) {
  const { me } = useStore();
  const ctx = contexts.get(id) || {};
  const settings = (me && me.settings) || {};
  const video = useRef(null);
  const lastSaved = useRef(0);
  const [info, setInfo] = useState(null);
  const [error, setError] = useState(null);
  const [playing, setPlaying] = useState(false);
  const [ended, setEnded] = useState(false);
  const [time, setTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [buffering, setBuffering] = useState(true);
  const [showControls, setShowControls] = useState(true);
  const [capIndex, setCapIndex] = useState(settings.captions !== false ? 0 : -1); // -1 = off
  const lastCap = useRef(0);
  const [syncOffset, setSyncOffset] = useState(0);
  const [speed, setSpeed] = useState(1);
  const [audio, setAudio] = useState({ tracks: [], native: false, current: 0 });
  const [panel, setPanel] = useState(false);
  const [airplay, setAirplay] = useState(false);
  const [scrubbing, setScrubbing] = useState(null);
  const [upNext, setUpNext] = useState({ dismissed: false, left: COUNTDOWN });
  const hideTimer = useRef(null);

  // Playback ticket: proves progress belongs to the profile that started this
  // video. Each save returns a fresh one. If the server says the profile has
  // changed, stop saving for this player (nothing would be saved anyway).
  const ticket = useRef(null);
  const stopSaving = useRef(false);
  const load = () => {
    setError(null);
    api.play(id).then((d) => { ticket.current = d.ticket || null; stopSaving.current = false; setInfo(d); }, setError);
  };
  useEffect(load, [id]);

  // Save progress (every ~10 s while playing, on pause and when leaving).
  const save = (keepalive = false) => {
    const v = video.current;
    if (!v || !v.duration || !isFinite(v.duration) || sessionChangedElsewhere || stopSaving.current) return;
    lastSaved.current = v.currentTime;
    api.progress(id, v.currentTime, v.duration, ticket.current, { keepalive }).then(
      (res) => { if (res && res.ticket) ticket.current = res.ticket; forget('/home'); },
      (err) => {
        if (err.code !== 'profile_changed' || stopSaving.current) return;
        stopSaving.current = true;
        toast('Switched profile, so progress for this video isn’t being saved', 'info');
      },
    );
  };
  useEffect(() => {
    const onHide = () => { if (document.visibilityState === 'hidden') save(true); };
    document.addEventListener('visibilitychange', onHide);
    return () => { document.removeEventListener('visibilitychange', onHide); save(true); };
  }, [id]);

  // Which captions show (or none).
  useEffect(() => {
    const v = video.current;
    if (!v) return;
    [...v.textTracks].forEach((track, i) => { track.mode = i === capIndex ? 'showing' : 'disabled'; });
    if (capIndex >= 0) lastCap.current = capIndex;
  }, [capIndex, info]);

  // Subtitle timing: re-apply when the offset changes and when captions finish loading.
  useEffect(() => {
    const v = video.current;
    if (!v) return;
    shiftCues(v, syncOffset);
    const els = [...v.querySelectorAll('track')];
    const onLoad = () => shiftCues(v, syncOffset);
    els.forEach((el) => el.addEventListener('load', onLoad));
    return () => els.forEach((el) => el.removeEventListener('load', onLoad));
  }, [syncOffset, info, capIndex]);

  // Playback speed (done entirely in the browser).
  useEffect(() => { if (video.current) video.current.playbackRate = speed; }, [speed, info]);

  // Audio tracks: switchable where the browser supports it (Safari: HLS and
  // multi-audio MP4). Otherwise the server's list (proposed) is shown read-only.
  const readAudio = () => {
    const v = video.current;
    const native = v && v.audioTracks && v.audioTracks.length > 1;
    if (native) {
      const tracks = [...v.audioTracks].map((t, i) => ({ id: t.id || String(i), label: t.label || t.language || `Track ${i + 1}`, detail: t.language || '' }));
      setAudio({ tracks, native: true, current: Math.max(0, [...v.audioTracks].findIndex((t) => t.enabled)) });
    } else {
      const list = (info && info.audio_tracks) || [];
      setAudio({ tracks: list, native: false, current: Math.max(0, list.findIndex((t) => t.default)) });
    }
  };
  useEffect(() => {
    const v = video.current;
    if (!v) return;
    readAudio();
    if (!v.audioTracks) return;
    v.audioTracks.addEventListener('addtrack', readAudio);
    v.audioTracks.addEventListener('change', readAudio);
    return () => { v.audioTracks.removeEventListener('addtrack', readAudio); v.audioTracks.removeEventListener('change', readAudio); };
  }, [info]);
  const chooseAudio = (i) => {
    const v = video.current;
    if (!audio.native || !v) return;
    [...v.audioTracks].forEach((t, j) => { t.enabled = j === i; });
    setAudio((a) => ({ ...a, current: i }));
  };

  // AirPlay button only where AirPlay exists (Safari on Apple devices).
  useEffect(() => {
    const v = video.current;
    if (!v || !window.WebKitPlaybackTargetAvailabilityEvent) return;
    const onAvail = (e) => setAirplay(e.availability === 'available');
    v.addEventListener('webkitplaybacktargetavailabilitychanged', onAvail);
    return () => v.removeEventListener('webkitplaybacktargetavailabilitychanged', onAvail);
  }, [info]);

  // Fade the controls out while playing; any tap brings them back.
  const poke = () => {
    setShowControls(true);
    clearTimeout(hideTimer.current);
    hideTimer.current = setTimeout(() => { if (video.current && !video.current.paused) setShowControls(false); }, HIDE_AFTER);
  };
  useEffect(() => () => clearTimeout(hideTimer.current), []);
  useEffect(() => { if (panel) { clearTimeout(hideTimer.current); setShowControls(true); } }, [panel]);

  // Up next: shows at the credits (server's credits_at, else the last 20 s,
  // or the last third of a very short video). Counts down 8 s when Autoplay
  // is on; the countdown waits while the video is paused before the end.
  const next = info && info.next;
  const creditsAt = info && info.credits_at ? info.credits_at : Math.max(duration - 20, duration * 0.66);
  const atCredits = !!next && duration > 0 && (ended || time >= creditsAt);
  const showUpNext = atCredits && !upNext.dismissed;
  const autoplay = settings.autoplay !== false;
  useEffect(() => {
    if (!showUpNext || !autoplay || (!playing && !ended)) return;
    const t = setInterval(() => setUpNext((u) => ({ ...u, left: Math.max(0, u.left - 1) })), 1000);
    return () => clearInterval(t);
  }, [showUpNext, autoplay, playing, ended]);
  useEffect(() => { if (showUpNext && autoplay && upNext.left === 0) { save(true); playNext(next, ctx); } }, [upNext.left]);
  useEffect(() => { if (!atCredits) setUpNext({ dismissed: false, left: COUNTDOWN }); }, [atCredits]);

  const toggle = () => {
    const v = video.current;
    if (!v) return;
    if (v.paused) v.play().catch(() => {}); else v.pause();
    poke();
  };
  const skip = (s) => {
    const v = video.current;
    if (!v) return;
    v.currentTime = Math.max(0, Math.min((v.duration || 0) - 0.5, v.currentTime + s));
    poke();
  };
  const close = () => { save(true); back(ctx.backTo || '/'); };

  // Keyboard on computers: space = play/pause, arrows = 10 s, Esc = close panel / player.
  useEffect(() => {
    const onKey = (e) => {
      if (e.key === ' ' || e.key === 'k') {
        if (e.target.isContentEditable || e.target.closest?.('button, input, select, textarea, a[href], summary, [role="button"], [role="slider"], [role="switch"]')) return;
        e.preventDefault();
        toggle();
        return;
      }
      if (e.target.tagName === 'INPUT') return;
      if (e.key === 'ArrowLeft') skip(-10);
      else if (e.key === 'ArrowRight') skip(10);
      else if (e.key === 'Escape') { if (panel) setPanel(false); else close(); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  if (error) {
    const preparing = error.code === 'needs_preparing';
    return html`<main class="screen player player-message">
      <div class="player-top"><button class="icon-btn glass" onClick=${close} aria-label="Close player"><${Icon} name="close" size=${20} stroke=${2.2} /></button></div>
      ${preparing ? html`<div class="notice">
          <div class="notice-icon"><${Icon} name="film" size=${40} stroke=${1.8} /></div>
          <h2>Getting this one ready</h2>
          <p>${error.message || 'This video needs preparing before it can play here. Try again later.'}</p>
          <button class="btn btn-outline" onClick=${close}>Back</button>
        </div>`
        : html`<${Problem} error=${error} onRetry=${load} />`}
    </main>`;
  }

  const shownTime = scrubbing !== null ? scrubbing : time;
  const pct = duration ? (shownTime / duration) * 100 : 0;
  const capClass = { large: 'cap-large', high_contrast: 'cap-contrast' }[settings.caption_style] || '';
  const captions = (info && info.captions) || [];
  const changed = (capIndex >= 0 && syncOffset !== 0) || speed !== 1;

  return html`<main class=${`screen player ${showControls || !playing || panel ? 'controls-on' : 'controls-off'} ${capClass}`}
      onPointerMove=${(e) => { if (e.pointerType === 'mouse' && !panel) poke(); }}
      onClick=${(e) => { if (e.target.closest('button, input, select, .osd-panel, .upnext')) return; if (showControls && playing) setShowControls(false); else poke(); }}>
    ${info ? html`<video ref=${video} src=${info.url} playsinline autoplay preload="auto" x-webkit-airplay="allow"
        onLoadedMetadata=${(e) => {
          const v = e.currentTarget;
          setDuration(v.duration);
          v.playbackRate = speed;
          if (!ctx.restart && info.start_at && info.start_at < v.duration - 5) v.currentTime = info.start_at;
          readAudio();
        }}
        onTimeUpdate=${(e) => {
          const v = e.currentTarget;
          setTime(v.currentTime);
          if (Math.abs(v.currentTime - lastSaved.current) >= SAVE_EVERY && !v.paused) save();
        }}
        onPlay=${() => { setPlaying(true); setEnded(false); if (!panel) poke(); }}
        onPause=${() => { setPlaying(false); setShowControls(true); save(); }}
        onRateChange=${(e) => setSpeed(e.currentTarget.playbackRate)}
        onWaiting=${() => setBuffering(true)} onPlaying=${() => setBuffering(false)} onCanPlay=${() => setBuffering(false)}
        onEnded=${() => { setPlaying(false); setEnded(true); save(); setShowControls(true); }}
        onError=${() => setError({ message: 'This video couldn’t be played on this device.' })}>
        ${captions.map((c, i) => html`<track kind="subtitles" src=${c.url} srclang=${c.lang} label=${c.label} default=${i === 0 && capIndex === 0} />`)}
      </video>` : null}

    ${buffering ? html`<div class="player-loading" aria-label="Loading video" role="status"><span></span></div>` : null}

    <div class="player-ui">
      <div class="player-top">
        <button class="icon-btn glass" onClick=${close} aria-label="Close player"><${Icon} name="close" size=${18} stroke=${2.2} /></button>
        <div class="player-top-right">
          ${airplay ? html`<button class="icon-btn glass" aria-label="AirPlay to a TV" onClick=${() => video.current.webkitShowPlaybackTargetPicker()}><${Icon} name="airplay" size=${20} /></button>` : null}
        </div>
      </div>

      <div class="player-center">
        <button class="skip-btn" onClick=${() => skip(-10)} aria-label="Back 10 seconds" disabled=${!info}><${Icon} name="rewind" size=${36} stroke=${1.7} /></button>
        <button class="play-btn" onClick=${toggle} aria-label=${playing ? 'Pause' : 'Play'} disabled=${!info}><${Icon} name=${playing ? 'pause' : 'play'} size=${48} /></button>
        <button class="skip-btn" onClick=${() => skip(10)} aria-label="Forward 10 seconds" disabled=${!info}><${Icon} name="forward" size=${36} stroke=${1.7} /></button>
      </div>

      <div class="player-bottom">
        <div class="player-info">
          <div class="player-title">
            <div class="player-name">${ctx.title || 'Now playing'}</div>
            ${ctx.subtitle ? html`<div class="player-sub">${ctx.subtitle}</div>` : null}
          </div>
          <div class="player-tools">
            ${speed !== 1 ? html`<span class="osd-status num">${speedLabel(speed)}</span>` : null}
            ${captions.length ? html`<button class="icon-btn glass" aria-label="Captions" aria-pressed=${capIndex >= 0 ? 'true' : 'false'}
                onClick=${() => { setCapIndex(capIndex >= 0 ? -1 : lastCap.current); poke(); }}><${Icon} name="captions" size=${20} /></button>` : null}
            <button class=${'icon-btn glass ' + (changed ? 'has-dot' : '')} aria-label="Playback settings" aria-expanded=${panel ? 'true' : 'false'} aria-controls="osd-panel"
              disabled=${!info} onClick=${() => setPanel(!panel)}><${Icon} name="ellipsis" size=${22} /></button>
          </div>
        </div>
        <input class="timeline" type="range" min="0" max=${duration || 0} step="1" value=${shownTime}
          style=${`--pct:${pct}%`} aria-label="Timeline" aria-valuetext=${`${clock(shownTime)} of ${clock(duration)}`}
          onInput=${(e) => { setScrubbing(Number(e.currentTarget.value)); poke(); }}
          onChange=${(e) => { const v = video.current; if (v) v.currentTime = Number(e.currentTarget.value); setScrubbing(null); }} />
        <div class="player-times num"><span>${clock(shownTime)}</span><span>-${clock(Math.max(0, duration - shownTime))}</span></div>
      </div>
    </div>

    ${showUpNext && !panel ? html`<${UpNextCard} next=${next} queue=${info.queue} autoplay=${autoplay} left=${upNext.left} counting=${playing || ended}
        onPlay=${() => { save(true); playNext(next, ctx); }} onCancel=${() => setUpNext((u) => ({ ...u, dismissed: true }))} />` : null}

    ${panel ? html`<${SettingsPanel}
        captions=${captions} capIndex=${capIndex} setCapIndex=${setCapIndex}
        syncOffset=${syncOffset} setSyncOffset=${setSyncOffset}
        audio=${audio} chooseAudio=${chooseAudio}
        speed=${speed} setSpeed=${setSpeed}
        queue=${(info && info.queue && info.queue.length ? info.queue : next ? [next] : [])}
        onPlayQueued=${(item) => { save(true); playNext(item, ctx); }}
        onClose=${() => setPanel(false)} />` : null}
  </main>`;
}

/** The "Up next" card at the credits: Play now / Cancel, with an 8-second countdown. */
function UpNextCard({ next, queue, autoplay, left, counting, onPlay, onCancel }) {
  const item = (queue || []).find((q) => q.id === next.id) || next;
  return html`<aside class="upnext" aria-label="Up next" role="status">
    <div class="upnext-thumb" aria-hidden="true">
      <${Art} src=${item.still} fallback=${html`<div class="upnext-block"><${Icon} name="play" size=${20} /></div>`} />
    </div>
    <div class="upnext-body">
      <span class="upnext-label num">${autoplay ? (counting ? `Up next in ${left}` : 'Up next · paused') : 'Up next'}</span>
      <span class="upnext-title">${next.title}</span>
      <div class="upnext-actions">
        <button class="btn btn-accent btn-small" onClick=${onPlay}><${Icon} name="play" size=${14} />Play now</button>
        <button class="btn btn-glass btn-small" onClick=${onCancel}>Cancel</button>
      </div>
    </div>
    ${autoplay ? html`<span class="upnext-meter" style=${`--left:${left / COUNTDOWN}`} aria-hidden="true"></span>` : null}
  </aside>`;
}

/** Side panel (bottom sheet on phone): subtitles + timing, audio, speed, up next. */
function SettingsPanel({ captions, capIndex, setCapIndex, syncOffset, setSyncOffset, audio, chooseAudio, speed, setSpeed, queue, onPlayQueued, onClose }) {
  const ref = useRef(null);
  useEffect(() => {
    const prev = document.activeElement;
    const first = ref.current && ref.current.querySelector('button');
    if (first) first.focus();
    return () => { if (prev && prev.focus) prev.focus(); };
  }, []);
  const nudge = (d) => setSyncOffset((o) => Math.max(-SYNC_MAX, Math.min(SYNC_MAX, Math.round((o + d) / SYNC_STEP) * SYNC_STEP)));
  const capsOff = capIndex < 0;
  return html`<div class="osd-scrim" onClick=${(e) => { if (e.target === e.currentTarget) onClose(); }}>
    <section class="osd-panel" id="osd-panel" role="dialog" aria-label="Playback settings" ref=${ref}>
      <div class="sheet-grabber" aria-hidden="true"></div>
      <div class="osd-head">
        <h2>Playback</h2>
        <button class="icon-btn" onClick=${onClose} aria-label="Close settings"><${Icon} name="close" size=${18} stroke=${2.2} /></button>
      </div>

      ${captions.length ? html`<div class="osd-section">
        <h3 class="osd-label">Subtitles</h3>
        <div class="osd-options" role="radiogroup" aria-label="Subtitles">
          <${Option} checked=${capsOff} onClick=${() => setCapIndex(-1)}>Off</${Option}>
          ${captions.map((c, i) => html`<${Option} checked=${capIndex === i} onClick=${() => setCapIndex(i)}>${c.label}</${Option}>`)}
        </div>
        <div class="osd-sync" aria-disabled=${capsOff ? 'true' : 'false'}>
          <span class="osd-sync-text"><span class="osd-sync-name">Timing</span>
            <span class="osd-sync-hint">${syncOffset > 0 ? 'Subtitles later' : syncOffset < 0 ? 'Subtitles earlier' : 'In sync with the video'}</span></span>
          <div class="stepper">
            <button onClick=${() => nudge(-SYNC_STEP)} disabled=${capsOff || syncOffset <= -SYNC_MAX} aria-label="Show subtitles earlier"><${Icon} name="minus" size=${16} /></button>
            <output class="num" aria-live="polite" aria-label="Subtitle offset">${signed(syncOffset)}</output>
            <button onClick=${() => nudge(SYNC_STEP)} disabled=${capsOff || syncOffset >= SYNC_MAX} aria-label="Show subtitles later"><${Icon} name="plus" size=${16} /></button>
          </div>
          ${syncOffset !== 0 ? html`<button class="link-btn osd-reset" onClick=${() => setSyncOffset(0)} disabled=${capsOff}>Reset</button>` : null}
        </div>
      </div>` : null}

      ${audio.tracks.length > 1 ? html`<div class="osd-section">
        <h3 class="osd-label">Audio</h3>
        <div class="osd-options" role="radiogroup" aria-label="Audio track">
          ${audio.tracks.map((t, i) => html`<${Option} checked=${audio.current === i} disabled=${!audio.native && audio.current !== i}
              onClick=${() => chooseAudio(i)} detail=${t.detail}>${t.label}</${Option}>`)}
        </div>
        ${audio.native ? null : html`<p class="osd-note">Switching audio works in Safari on iPhone, iPad and Mac.</p>`}
      </div>` : null}

      <div class="osd-section">
        <h3 class="osd-label">Speed</h3>
        <div class="speed-grid" role="radiogroup" aria-label="Playback speed">
          ${SPEEDS.map((s) => html`<button role="radio" aria-checked=${speed === s ? 'true' : 'false'} class="num" onClick=${() => setSpeed(s)}>${s === 1 ? 'Normal' : speedLabel(s)}</button>`)}
        </div>
      </div>

      ${queue.length ? html`<div class="osd-section">
        <h3 class="osd-label">Up next</h3>
        <ol class="queue">
          ${queue.map((q, i) => html`<li><button class="queue-item" onClick=${() => onPlayQueued(q)}>
            <span class="queue-n num">${String(i + 1).padStart(2, '0')}</span>
            <span class="queue-title">${q.title}</span>
            ${q.runtime ? html`<span class="queue-time num">${runtime(q.runtime)}</span>` : null}
            <${Icon} name="play" size=${14} />
          </button></li>`)}
        </ol>
      </div>` : null}
    </section>
  </div>`;
}

function Option({ checked, disabled, onClick, detail, children }) {
  return html`<button role="radio" aria-checked=${checked ? 'true' : 'false'} class="osd-option" disabled=${disabled} onClick=${onClick}>
    <span class="osd-radio" aria-hidden="true"></span>
    <span class="osd-option-text">${children}${detail ? html`<span class="osd-option-detail num">${detail}</span>` : null}</span>
    ${checked ? html`<${Icon} name="check" size=${16} stroke=${2.4} />` : null}
  </button>`;
}
