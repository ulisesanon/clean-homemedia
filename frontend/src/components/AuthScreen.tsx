"use client";

// Who's watching (HBO Max–style tiles), then a PIN pad. First start creates
// the administrator with a setup code from the server log and a PIN.

import { PinPad } from "@/components/PinPad";
import {
  changeOwnPin,
  listProfiles,
  type PublicProfile,
  setupFirstAccount,
  signInWithLegacyPassword,
  signInWithPin,
  type User,
} from "@/lib/api";
import { ArrowLeft, LogIn, UserPlus } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";

type Props = { needsSetup: boolean; onSignedIn: (user: User) => void };

export function AuthScreen({ needsSetup, onSignedIn }: Props) {
  if (needsSetup) return <FirstSetup onSignedIn={onSignedIn} />;
  return <ProfilePicker onSignedIn={onSignedIn} />;
}

function FirstSetup({ onSignedIn }: { onSignedIn: (user: User) => void }) {
  const [displayName, setDisplayName] = useState("");
  const [setupCode, setSetupCode] = useState("");
  const [pin, setPin] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const field = "w-full rounded-xl bg-white/5 px-4 py-3 text-white ring-1 ring-white/10 outline-none focus:ring-2 focus:ring-accent";

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (pin.length !== 4 && pin.length !== 6) {
      setError("Choose a 4- or 6-digit PIN.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const { user } = await setupFirstAccount(displayName || "Admin", pin, setupCode);
      onSignedIn(user);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="room flex min-h-screen items-center justify-center px-4 py-10">
      <form onSubmit={submit} className="w-full max-w-md space-y-5 rounded-3xl bg-surface p-8 ring-1 ring-white/10" aria-label="Create the first profile">
        <h1 className="text-3xl font-bold tracking-tight text-white">Who&apos;s watching?</h1>
        <p className="text-sm text-white/60">Create the first profile. It becomes the administrator, who can add family and friends.</p>
        <input
          className={field}
          placeholder="Setup code"
          aria-label="Setup code"
          autoComplete="off"
          spellCheck={false}
          value={setupCode}
          onChange={(e) => setSetupCode(e.target.value)}
          required
        />
        <p className="text-xs text-white/50">
          Find the setup code in the server log: <code className="text-white/70">docker compose logs backend</code>
        </p>
        <input className={field} placeholder="Your name" value={displayName} onChange={(e) => setDisplayName(e.target.value)} required />
        <PinPad value={pin} onChange={setPin} disabled={busy} label="Choose a PIN" />
        {error && (
          <p role="alert" data-testid="auth-error" className="text-sm text-rose-300">
            {error}
          </p>
        )}
        <button type="submit" disabled={busy} className="flex w-full items-center justify-center gap-2 rounded-full bg-white py-3 font-semibold text-black disabled:opacity-50">
          <UserPlus size={18} />
          {busy ? "One moment…" : "Create profile"}
        </button>
      </form>
    </main>
  );
}

function ProfilePicker({ onSignedIn }: { onSignedIn: (user: User) => void }) {
  const [profiles, setProfiles] = useState<PublicProfile[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [selected, setSelected] = useState<PublicProfile | null>(null);
  const [mustSetPin, setMustSetPin] = useState(false);
  const [pendingUser, setPendingUser] = useState<User | null>(null);

  useEffect(() => {
    listProfiles()
      .then((data) => setProfiles(data.profiles))
      .catch((err: unknown) => setLoadError(err instanceof Error ? err.message : String(err)));
  }, []);

  if (mustSetPin && pendingUser) {
    return (
      <SetPinAfterLegacy
        user={pendingUser}
        onDone={() => onSignedIn(pendingUser)}
      />
    );
  }

  if (selected) {
    return (
      <UnlockProfile
        profile={selected}
        onBack={() => setSelected(null)}
        onSignedIn={(user, needsPin) => {
          if (needsPin) {
            setPendingUser(user);
            setMustSetPin(true);
          } else {
            onSignedIn(user);
          }
        }}
      />
    );
  }

  return (
    <main className="room flex min-h-screen flex-col items-center justify-center px-4 py-16">
      <h1 className="mb-3 text-center text-4xl font-bold tracking-tight text-white sm:text-5xl">Who&apos;s watching?</h1>
      <p className="mb-12 text-center text-white/50">Tap a profile, then enter the PIN.</p>
      {loadError && <p className="mb-6 text-rose-300">{loadError}</p>}
      {!profiles && !loadError && <p className="text-white/50">Loading profiles…</p>}
      {profiles && profiles.length === 0 && <p className="text-white/50">No profiles yet.</p>}
      <ul className="flex flex-wrap items-start justify-center gap-8 sm:gap-10">
        {(profiles ?? []).map((profile) => (
          <li key={profile.id}>
            <button
              type="button"
              data-testid="profile-tile"
              onClick={() => setSelected(profile)}
              className="group flex w-28 flex-col items-center gap-3 sm:w-36"
            >
              <span
                className="flex h-24 w-24 items-center justify-center rounded-2xl text-4xl font-bold text-white shadow-lg transition group-hover:scale-105 group-focus-visible:ring-2 group-focus-visible:ring-white sm:h-32 sm:w-32 sm:text-5xl"
                style={{ backgroundColor: profile.avatar_color }}
              >
                {(profile.display_name.trim()[0] || "?").toUpperCase()}
              </span>
              <span className="text-center text-base font-medium text-white/90 sm:text-lg">{profile.display_name}</span>
              <span className="text-xs text-white/40">
                {profile.needs_pin ? "Set PIN" : profile.is_kid ? "Kids" : profile.is_admin ? "Admin" : ""}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </main>
  );
}

function UnlockProfile({
  profile,
  onBack,
  onSignedIn,
}: {
  profile: PublicProfile;
  onBack: () => void;
  onSignedIn: (user: User, mustSetPin: boolean) => void;
}) {
  const [pin, setPin] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (profile.needs_pin) return;
    if (pin.length !== 4 && pin.length !== 6) return;
    // At 4 digits wait briefly so a 6-digit PIN can still be finished.
    const delay = pin.length === 4 ? 700 : 0;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      void (async () => {
        setBusy(true);
        setError(null);
        try {
          const { user, must_set_pin } = await signInWithPin(profile.id, pin);
          if (!cancelled) onSignedIn(user, must_set_pin);
        } catch (err) {
          if (!cancelled) {
            setError(err instanceof Error ? err.message : String(err));
            setPin("");
          }
        } finally {
          if (!cancelled) setBusy(false);
        }
      })();
    }, delay);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [pin, profile.id, profile.needs_pin, onSignedIn]);

  async function submitLegacy(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const { user, must_set_pin } = await signInWithLegacyPassword(profile.id, password);
      onSignedIn(user, must_set_pin);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="room flex min-h-screen flex-col items-center justify-center px-4 py-10">
      <button type="button" onClick={onBack} className="mb-8 flex items-center gap-2 text-sm text-white/60 hover:text-white">
        <ArrowLeft size={16} /> Profiles
      </button>
      <div
        className="mb-4 flex h-24 w-24 items-center justify-center rounded-2xl text-4xl font-bold text-white"
        style={{ backgroundColor: profile.avatar_color }}
      >
        {(profile.display_name.trim()[0] || "?").toUpperCase()}
      </div>
      <h2 className="mb-8 text-2xl font-semibold text-white">{profile.display_name}</h2>

      {profile.needs_pin ? (
        <form onSubmit={submitLegacy} className="w-full max-w-sm space-y-4">
          <p className="text-center text-sm text-white/55">Enter the old password once, then you&apos;ll choose a PIN.</p>
          <input
            type="password"
            className="w-full rounded-xl bg-white/5 px-4 py-3 text-white ring-1 ring-white/10 outline-none focus:ring-2 focus:ring-accent"
            placeholder="Old password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
          {error && (
            <p role="alert" data-testid="auth-error" className="text-sm text-rose-300">
              {error}
            </p>
          )}
          <button type="submit" disabled={busy} className="flex w-full items-center justify-center gap-2 rounded-full bg-white py-3 font-semibold text-black disabled:opacity-50">
            <LogIn size={18} />
            {busy ? "One moment…" : "Continue"}
          </button>
        </form>
      ) : (
        <div className="w-full max-w-sm space-y-4">
          <PinPad value={pin} onChange={setPin} disabled={busy} />
          {error && (
            <p role="alert" data-testid="auth-error" className="text-center text-sm text-rose-300">
              {error}
            </p>
          )}
          {busy && <p className="text-center text-sm text-white/50">Signing in…</p>}
        </div>
      )}
    </main>
  );
}

function SetPinAfterLegacy({ user, onDone }: { user: User; onDone: () => void }) {
  const [pin, setPin] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (pin.length !== 4 && pin.length !== 6) return;
    const delay = pin.length === 4 ? 700 : 0;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      void (async () => {
        setBusy(true);
        setError(null);
        try {
          await changeOwnPin(pin);
          if (!cancelled) onDone();
        } catch (err) {
          if (!cancelled) {
            setError(err instanceof Error ? err.message : String(err));
            setPin("");
          }
        } finally {
          if (!cancelled) setBusy(false);
        }
      })();
    }, delay);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [pin, onDone]);

  return (
    <main className="room flex min-h-screen flex-col items-center justify-center px-4 py-10">
      <h1 className="mb-2 text-3xl font-bold text-white">Choose a PIN</h1>
      <p className="mb-8 text-sm text-white/55">Hi {user.display_name}. Pick a 4- or 6-digit PIN for this profile.</p>
      <div className="w-full max-w-sm space-y-4">
        <PinPad value={pin} onChange={setPin} disabled={busy} />
        {error && (
          <p role="alert" className="text-center text-sm text-rose-300">
            {error}
          </p>
        )}
      </div>
    </main>
  );
}
