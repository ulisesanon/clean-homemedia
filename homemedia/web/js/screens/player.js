// Basic player: the iPhone's own video player underneath (so AirPlay and
// Picture in Picture work) with homemedia's controls on top.
import { html, useEffect, useRef, useState } from '../../vendor/preact-htm.js';
import { api, forget } from '../api.js';
import { back, go, useStore, sessionChangedElsewhere } from '../store.js';
import { clock } from '../format.js';
import { Icon, Problem } from '../ui.js';

// Title and episode name for the player's top bar, passed from the screen
// that started playback.
const contexts = new Map();
export function playTitle(id, ctx = {}) {
  contexts.set(id, ctx);
  go('/play/' + encodeURIComponent(id));
}

const SAVE_EVERY = 10; // seconds between progress saves
const HIDE_AFTER = 3000; // ms before controls fade while playing

export function PlayerScreen({ id }) {
  const { me } = useStore();
  const ctx = contexts.get(id) || {};
  const settings = (me && me.settings) || {};
  const video = useRef(null);
  const lastSaved = useRef(0);
  const [info, setInfo] = useState(null);
  const [error, setError] = useState(null);
  const [playing, setPlaying] = useState(false);
  const [time, setTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [buffering, setBuffering] = useState(true);
  const [showControls, setShowControls] = useState(true);
  const [captionsOn, setCaptionsOn] = useState(settings.captions !== false);
  const [airplay, setAirplay] = useState(false);
  const [scrubbing, setScrubbing] = useState(null);
  const hideTimer = useRef(null);

  const load = () => {
    setError(null);
    api.play(id).then(setInfo, setError);
  };
  useEffect(load, [id]);

  // Save progress (every ~10 s while playing, on pause and when leaving).
  const save = (keepalive = false) => {
    const v = video.current;
    if (!v || !v.duration || !isFinite(v.duration) || sessionChangedElsewhere) return;
    lastSaved.current = v.currentTime;
    api.progress(id, v.currentTime, v.duration, { keepalive }).then(() => forget('/home'), () => {});
  };
  useEffect(() => {
    const onHide = () => { if (document.visibilityState === 'hidden') save(true); };
    document.addEventListener('visibilitychange', onHide);
    return () => { document.removeEventListener('visibilitychange', onHide); save(true); };
  }, [id]);

  // Captions on/off.
  useEffect(() => {
    const v = video.current;
    if (!v) return;
    for (const track of v.textTracks) track.mode = 'disabled';
    if (captionsOn && v.textTracks.length) v.textTracks[0].mode = 'showing';
  }, [captionsOn, info]);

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

  // Keyboard on computers: space = play/pause, arrows = 10 s.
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
      else if (e.key === 'Escape') close();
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

  return html`<main class=${`screen player ${showControls || !playing ? 'controls-on' : 'controls-off'} ${capClass}`}
      onPointerMove=${(e) => { if (e.pointerType === 'mouse') poke(); }}
      onClick=${(e) => { if (e.target.closest('button, input')) return; if (showControls && playing) setShowControls(false); else poke(); }}>
    ${info ? html`<video ref=${video} src=${info.url} playsinline autoplay preload="auto" x-webkit-airplay="allow"
        onLoadedMetadata=${(e) => {
          const v = e.currentTarget;
          setDuration(v.duration);
          if (!ctx.restart && info.start_at && info.start_at < v.duration - 5) v.currentTime = info.start_at;
        }}
        onTimeUpdate=${(e) => {
          const v = e.currentTarget;
          setTime(v.currentTime);
          if (Math.abs(v.currentTime - lastSaved.current) >= SAVE_EVERY && !v.paused) save();
        }}
        onPlay=${() => { setPlaying(true); poke(); }}
        onPause=${() => { setPlaying(false); setShowControls(true); save(); }}
        onWaiting=${() => setBuffering(true)} onPlaying=${() => setBuffering(false)} onCanPlay=${() => setBuffering(false)}
        onEnded=${() => { setPlaying(false); save(); setShowControls(true); }}
        onError=${() => setError({ message: 'This video couldn’t be played on this device.' })}>
        ${(info.captions || []).map((c, i) => html`<track kind="subtitles" src=${c.url} srclang=${c.lang} label=${c.label} default=${i === 0 && captionsOn} />`)}
      </video>` : null}

    ${buffering ? html`<div class="player-loading" aria-label="Loading video" role="status"><span></span></div>` : null}

    <div class="player-ui">
      <div class="player-top">
        <button class="icon-btn glass" onClick=${close} aria-label="Close player"><${Icon} name="close" size=${20} stroke=${2.2} /></button>
        <div class="player-title">
          <div class="player-name">${ctx.title || 'Now playing'}</div>
          ${ctx.subtitle ? html`<div class="player-sub">${ctx.subtitle}</div>` : null}
        </div>
        <div class="player-top-right">
          ${airplay ? html`<button class="icon-btn glass" aria-label="AirPlay to a TV" onClick=${() => video.current.webkitShowPlaybackTargetPicker()}><${Icon} name="airplay" size=${20} /></button>` : null}
          ${info && info.captions && info.captions.length ? html`<button class="icon-btn glass" aria-label="Captions" aria-pressed=${captionsOn ? 'true' : 'false'}
              onClick=${() => { setCaptionsOn(!captionsOn); poke(); }}><${Icon} name="captions" size=${20} /></button>` : null}
        </div>
      </div>

      <div class="player-center">
        <button class="skip-btn" onClick=${() => skip(-10)} aria-label="Back 10 seconds"><${Icon} name="rewind" size=${34} stroke=${1.8} /></button>
        <button class="play-btn" onClick=${toggle} aria-label=${playing ? 'Pause' : 'Play'}><${Icon} name=${playing ? 'pause' : 'play'} size=${30} /></button>
        <button class="skip-btn" onClick=${() => skip(10)} aria-label="Forward 10 seconds"><${Icon} name="forward" size=${34} stroke=${1.8} /></button>
      </div>

      <div class="player-bottom">
        <input class="timeline" type="range" min="0" max=${duration || 0} step="1" value=${shownTime}
          style=${`--pct:${pct}%`} aria-label="Timeline" aria-valuetext=${`${clock(shownTime)} of ${clock(duration)}`}
          onInput=${(e) => { setScrubbing(Number(e.currentTarget.value)); poke(); }}
          onChange=${(e) => { const v = video.current; if (v) v.currentTime = Number(e.currentTarget.value); setScrubbing(null); }} />
        <div class="player-times"><span>${clock(shownTime)}</span><span>-${clock(Math.max(0, duration - shownTime))}</span></div>
      </div>
    </div>
  </main>`;
}
