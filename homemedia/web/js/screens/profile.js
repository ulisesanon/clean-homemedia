// Profile and settings.
import { html, useState } from '../../vendor/preact-htm.js';
import { api, forget } from '../api.js';
import { applySettings, forgetProfile, go, setSession, setState, state, toast, useStore } from '../store.js';
import { signedOut } from '../hooks.js';
import { Avatar, Icon, LargeTitle, PinPad, Segmented, Toggle } from '../ui.js';

const KIND_TAG = { admin: 'Admin', kids: 'Kids · Family titles only', member: 'Member' };
const CELLULAR = [{ value: 'saver', label: 'Data saver' }, { value: 'auto', label: 'Automatic' }, { value: 'best', label: 'Best' }];
const CAPTION_STYLES = [{ value: 'default', label: 'Default' }, { value: 'large', label: 'Large' }, { value: 'high_contrast', label: 'High contrast' }];

export function ProfileScreen() {
  const { me, savingSettings, sessionGeneration } = useStore();
  const [pinOpen, setPinOpen] = useState(false);
  const [pinError, setPinError] = useState('');
  const [pinBusy, setPinBusy] = useState(false);
  if (!me) return null;
  const { profile, settings } = me;
  const kids = profile.kind === 'kids';

  // Change a setting straight away, undo it if the server says no.
  async function set(key, value) {
    if (state.sessionGeneration !== sessionGeneration || state.savingSettings) return;
    const current = state.me;
    const before = current.settings;
    const next = { ...before, [key]: value };
    setState({ me: { ...current, settings: next }, savingSettings: true });
    applySettings(next);
    try {
      await api.saveSettings({ [key]: value });
    } catch (err) {
      if (state.sessionGeneration !== sessionGeneration) return;
      if (err.status === 401) return signedOut();
      setState({ me: current });
      applySettings(before);
      toast(err.offline ? 'Can’t reach homemedia, so that change wasn’t saved.' : err.message, 'error');
    } finally {
      if (state.sessionGeneration === sessionGeneration) setState({ savingSettings: false });
    }
  }

  async function leaveKids(pin) {
    setPinBusy(true);
    setPinError('');
    try {
      await api.switchProfile(pin);
      if (state.sessionGeneration !== sessionGeneration) return;
      setPinOpen(false);
      forget();
      setSession(null);
      forgetProfile(); // tells other open tabs that the Kids login has ended
      go('/who');
    } catch (err) {
      if (err.status === 429) setPinError('Too many tries. Wait a few minutes, then try again.');
      else if (err.status === 401 || err.status === 403) setPinError('That PIN didn’t match. Try again.');
      else setPinError(err.message);
    } finally { setPinBusy(false); }
  }

  const switchProfile = () => (kids ? (setPinError(''), setPinOpen(true)) : go('/who'));

  return html`<main class="screen profile with-navbar">
    <${LargeTitle} title="Profile" />
    <div class="pad">
    <header class="profile-head">
      <${Avatar} profile=${profile} size=${60} />
      <div class="profile-name"><h2>${profile.name}</h2><span class="muted">${KIND_TAG[profile.kind] || ''}</span></div>
      <button class="btn btn-outline btn-small" onClick=${switchProfile}>Switch</button>
    </header>

    <h2 class="section-label">Playback</h2>
    <div class="settings-group">
      <${Toggle} label="Autoplay next episode" sub="Starts the next one after a short countdown" checked=${settings.autoplay} disabled=${savingSettings} onChange=${(v) => set('autoplay', v)} />
      <${Toggle} label="Skip intros automatically" sub="When a show’s intro is known" checked=${settings.auto_skip_intro} disabled=${savingSettings} onChange=${(v) => set('auto_skip_intro', v)} />
      <div class="setting column">
        <span class="setting-text"><span class="setting-label">Quality on cellular</span><span class="setting-sub">Data saver uses less of your plan</span></span>
        <${Segmented} label="Quality on cellular" options=${CELLULAR} value=${settings.cellular_quality || 'auto'} disabled=${savingSettings} onChange=${(v) => set('cellular_quality', v)} class="segmented-dark" />
      </div>
    </div>

    <h2 class="section-label">Captions & accessibility</h2>
    <div class="settings-group">
      <${Toggle} label="Captions" sub="Show captions when a video has them" checked=${settings.captions} disabled=${savingSettings} onChange=${(v) => set('captions', v)} />
      <div class="setting column">
        <span class="setting-text"><span class="setting-label">Caption style</span></span>
        <div class=${'caption-preview ' + ({ large: 'cap-large', high_contrast: 'cap-contrast' }[settings.caption_style] || '')} aria-hidden="true">
          <span class="caption-sample">This is how captions look.</span>
        </div>
        <${Segmented} label="Caption style" options=${CAPTION_STYLES} value=${settings.caption_style || 'default'} disabled=${savingSettings} onChange=${(v) => set('caption_style', v)} class="segmented-dark" />
      </div>
      <${Toggle} label="Audio descriptions" sub="Use the described audio track when there is one" checked=${settings.audio_descriptions} disabled=${savingSettings} onChange=${(v) => set('audio_descriptions', v)} />
      <${Toggle} label="Larger text" sub="Makes text across the app bigger" checked=${settings.larger_text} disabled=${savingSettings} onChange=${(v) => set('larger_text', v)} />
      <${Toggle} label="Reduce motion" sub="Turns off animations" checked=${settings.reduce_motion} disabled=${savingSettings} onChange=${(v) => set('reduce_motion', v)} />
    </div>

    ${kids ? null : html`<h2 class="section-label">Notifications</h2>
    <div class="settings-group">
      <${Toggle} label="Request updates" sub="Shown in the app" checked=${settings.request_alerts} disabled=${savingSettings} onChange=${(v) => set('request_alerts', v)} />
    </div>`}

    <div class="settings-group note">
      <span class="setting-label">Downloads</span>
      <p class="setting-sub">Watching offline comes with the homemedia iPhone app. The web version streams only.</p>
    </div>

    ${profile.kind === 'admin' ? html`<a class="settings-group link-row" href="/status">
      <span class="setting-text"><span class="setting-label">Admin dashboard</span>
      <span class="setting-sub">Coming in a later update. Opens the server status page for now.</span></span>
      <span class="chev" aria-hidden="true"><${Icon} name="chevron" size=${16} stroke=${2.2} /></span>
    </a>` : null}

    <p class="credit">This product uses the TMDB API but is not endorsed or certified by TMDB.</p>
    </div>

    ${pinOpen ? html`<${PinPad} title="Grown-ups only" message="Enter the household PIN to leave the Kids profile."
      error=${pinError} busy=${pinBusy} onSubmit=${leaveKids} onCancel=${() => setPinOpen(false)} />` : null}
  </main>`;
}

export function SoonScreen({ title, text }) {
  return html`<main class="screen pad soon">
    <h1 class="page-title">${title}</h1>
    <div class="notice">
      <h2>Coming in the next update</h2>
      <p>${text}</p>
      <a class="btn btn-accent" href="#/library">Browse the Library</a>
    </div>
  </main>`;
}
