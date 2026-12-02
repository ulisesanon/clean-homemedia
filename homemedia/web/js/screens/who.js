// "Who's watching?" — pick a profile, then a password or PIN if it needs one.
import { html, useEffect, useState } from '../../vendor/preact-htm.js';
import { api, demo, forget } from '../api.js';
import { applySettings, go, rememberProfile, setSession, toast, useStore } from '../store.js';
import { Avatar, Logo, PinPad, Problem, Sheet } from '../ui.js';
import { plural } from '../format.js';

const TAGS = { admin: 'Admin', kids: 'Family titles only' };

function tooManyTries(err) {
  const mins = err.retryAfter ? Math.max(1, Math.ceil(err.retryAfter / 60)) : null;
  return `Too many tries. Wait ${mins ? plural(mins, 'minute') : 'a few minutes'}, then try again.`;
}

export function WhoScreen() {
  const { me } = useStore();
  const [profiles, setProfiles] = useState(null);
  const [error, setError] = useState(null);
  const [asking, setAsking] = useState(null);   // profile waiting for password/PIN
  const [askError, setAskError] = useState('');
  const [busy, setBusy] = useState(false);

  const load = () => {
    setError(null);
    api.profiles().then((d) => setProfiles(d.profiles)).catch(setError);
  };
  useEffect(load, []);

  async function login(profile, secret = {}) {
    setBusy(true);
    setAskError('');
    try {
      const meBody = await api.login(profile.id, secret);
      forget(); // drop anything cached for the previous profile
      rememberProfile(profile.id);
      applySettings(meBody.settings);
      setSession(meBody);
      setAsking(null);
      go('/', { replace: true });
    } catch (err) {
      if (profile.needs === 'nothing') { // no sheet is open, so say it on screen
        if (err.offline) setError(err);
        else toast(err.status === 429 ? tooManyTries(err) : `Couldn’t open ${profile.name}. ${err.message} Try again.`, 'error');
        return;
      }
      if (err.status === 429) setAskError(tooManyTries(err));
      else if (err.status === 401 || err.status === 403) setAskError(profile.needs === 'pin' ? 'That PIN didn’t match. Try again.' : 'That password didn’t match. Try again.');
      else if (err.offline) { setAsking(null); setError(err); }
      else if (profile.needs !== 'nothing') setAskError(err.message);
      else toast(err.message, 'error');
    } finally {
      setBusy(false);
    }
  }

  function choose(p) {
    if (p.needs === 'nothing') login(p);
    else { setAskError(''); setAsking(p); }
  }

  if (error) return html`<main class="screen who"><${Problem} error=${error} onRetry=${load} /></main>`;

  return html`<main class="screen who">
    <${Logo} size="lg" />
    <h1>Who’s watching?</h1>
    <div class="who-grid">
      ${profiles ? profiles.map((p) => html`<button class="who-card" onClick=${() => choose(p)} disabled=${busy}
          aria-label=${`${p.name}${TAGS[p.kind] ? ', ' + TAGS[p.kind] : ''}${p.needs !== 'nothing' ? ', needs a ' + p.needs : ''}`}>
          <${Avatar} profile=${p} size=${112} />
          <span class="who-name">${p.name}</span>
          <span class="who-tag">${TAGS[p.kind] || ''}</span>
        </button>`)
      : [1, 2, 3, 4].map(() => html`<div class="who-card" aria-hidden="true"><div class="skeleton" style="width:112px;height:112px;border-radius:28px"></div><div class="skeleton line" style="width:60px"></div></div>`)}
    </div>
    ${me && me.profile.kind === 'admin' ? html`<button class="btn btn-outline who-manage"
      onClick=${() => toast('Managing profiles comes with the admin dashboard in a later update.', 'info')}>Manage profiles</button>` : null}

    ${asking && asking.needs === 'pin' ? html`<${PinPad} title=${`Hi, ${asking.name}`} message="Enter your PIN."
        error=${askError} busy=${busy} onSubmit=${(pin) => login(asking, { pin })} onCancel=${() => setAsking(null)} />` : null}
    ${asking && asking.needs === 'password' ? html`<${PasswordSheet} profile=${asking} error=${askError} busy=${busy}
        onSubmit=${(password) => login(asking, { password })} onCancel=${() => setAsking(null)} />` : null}
  </main>`;
}

function PasswordSheet({ profile, error, busy, onSubmit, onCancel }) {
  const [password, setPassword] = useState('');
  return html`<${Sheet} label=${`Password for ${profile.name}`} onClose=${onCancel}>
    <div class="sheet-who"><${Avatar} profile=${profile} size=${56} /><div><h2 class="sheet-title">${profile.name}</h2><p class="sheet-text">Enter your password to continue.</p></div></div>
    <form onSubmit=${(e) => { e.preventDefault(); if (password) onSubmit(password); }}>
      <input type="text" name="username" autocomplete="username" value=${profile.name} hidden readonly />
      <label class="field">
        <span class="field-label">Password</span>
        <input type="password" autocomplete="current-password" value=${password} required
          onInput=${(e) => setPassword(e.currentTarget.value)} aria-invalid=${error ? 'true' : 'false'} aria-describedby="pw-error" />
      </label>
      <p id="pw-error" class="field-error" role=${error ? 'alert' : undefined}>${error}</p>
      ${demo ? html`<p class="sheet-text small">Demo: any password works except “wrong”.</p>` : null}
      <button class="btn btn-accent btn-block" type="submit" disabled=${busy || !password}>${busy ? 'Checking…' : 'Continue'}</button>
      <button class="btn btn-ghost btn-block" type="button" onClick=${onCancel}>Cancel</button>
    </form>
  </${Sheet}>`;
}
