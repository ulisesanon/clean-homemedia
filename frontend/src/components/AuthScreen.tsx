"use client";

// Who's watching (HBO Max–style tiles). PIN is optional: open profiles unlock
// on tap; profiles with a PIN show the pad. First start creates the admin.

import { OldPasswordForm, PinPad } from "@/components/PinPad";
import { KID_LEVELS } from "@/components/PeopleView";
import {
  addHouseholdProfile,
  listProfiles,
  type PublicProfile,
  resetPinWithAdmin,
  setAdminPinWithSetupCode,
  setupFirstAccount,
  signInProfile,
  type User,
} from "@/lib/api";
import { ArrowLeft, Plus, UserPlus } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";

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
      setError("Choose a 4- or 6-digit PIN. The administrator's profile always has one.");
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

  // Every box has a visible label: a placeholder disappears while you type
  // and isn't a label for screen readers (WCAG 1.3.1, 3.3.2).
  const label = "block space-y-1.5 text-sm font-medium text-white/80";
  return (
    <main className="room flex min-h-screen items-center justify-center px-4 py-10">
      <form onSubmit={submit} className="w-full max-w-md space-y-5 rounded-3xl bg-surface p-8 ring-1 ring-white/10" aria-label="Create the first profile">
        <h1 className="text-3xl font-bold tracking-tight text-white">Who&apos;s watching?</h1>
        <p className="text-sm text-white/60">Create the first profile. It becomes the administrator, who can add family and friends.</p>
        <label className={label}>
          <span>Setup code</span>
          <input
            className={field}
            autoComplete="off"
            spellCheck={false}
            value={setupCode}
            onChange={(e) => setSetupCode(e.target.value)}
            required
          />
        </label>
        <p className="text-xs text-white/60">
          The setup code is in the server&apos;s log, so only whoever runs the server can create the first profile.
          On the server, run <code className="text-white/70">docker compose logs backend</code> and look for
          &ldquo;setup code&rdquo;.
        </p>
        <label className={label}>
          <span>Your name</span>
          <input className={field} value={displayName} onChange={(e) => setDisplayName(e.target.value)} required />
        </label>
        <p className="text-sm text-white/70">Choose a PIN. The administrator&apos;s profile always needs one.</p>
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

const ADMIN_HOLD_MS = 2000;

function ProfilePicker({ onSignedIn }: { onSignedIn: (user: User) => void }) {
  const [profiles, setProfiles] = useState<PublicProfile[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [selected, setSelected] = useState<PublicProfile | null>(null);
  const [adding, setAdding] = useState(false);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [tapError, setTapError] = useState<string | null>(null);
  // Admin tiles stay hidden until someone holds "Who's watching?" for ~2s.
  const [showAdmins, setShowAdmins] = useState(false);
  const [holding, setHolding] = useState(false);
  const holdTimer = useRef<number | null>(null);

  function reloadProfiles() {
    return listProfiles()
      .then((data) => {
        setProfiles(data.profiles);
        setLoadError(null);
      })
      .catch((err: unknown) => setLoadError(err instanceof Error ? err.message : String(err)));
  }

  useEffect(() => {
    void reloadProfiles();
  }, []);

  useEffect(() => {
    return () => {
      if (holdTimer.current != null) window.clearTimeout(holdTimer.current);
    };
  }, []);

  function startHold() {
    if (showAdmins) return;
    setHolding(true);
    if (holdTimer.current != null) window.clearTimeout(holdTimer.current);
    holdTimer.current = window.setTimeout(() => {
      setShowAdmins(true);
      setHolding(false);
      holdTimer.current = null;
    }, ADMIN_HOLD_MS);
  }

  function endHold() {
    setHolding(false);
    if (holdTimer.current != null) {
      window.clearTimeout(holdTimer.current);
      holdTimer.current = null;
    }
  }

  async function openProfile(profile: PublicProfile) {
    setTapError(null);
    // An admin tile never opens with a tap: one without a PIN sets one first.
    if (profile.uses_pin || profile.is_admin) {
      setSelected(profile);
      return;
    }
    setBusyId(profile.id);
    try {
      const { user } = await signInProfile(profile.id);
      onSignedIn(user);
    } catch (err) {
      setTapError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyId(null);
    }
  }

  if (selected) {
    return (
      <UnlockProfile
        profile={selected}
        onBack={() => setSelected(null)}
        onSignedIn={(user) => onSignedIn(user)}
      />
    );
  }

  if (adding) {
    return (
      <AddProfileFlow
        onBack={() => setAdding(false)}
        onDone={() => {
          setAdding(false);
          void reloadProfiles();
        }}
      />
    );
  }

  const household = (profiles ?? []).filter((p) => !p.is_admin);
  const admins = (profiles ?? []).filter((p) => p.is_admin);
  const visible = showAdmins ? [...household, ...admins] : household;

  return (
    <main className="room flex min-h-screen flex-col items-center justify-center px-4 py-16">
      <p className="mb-6 font-[family-name:var(--font-display)] text-sm font-semibold tracking-[0.35em] text-white/50 uppercase">
        Fluker
      </p>
      <h1
        className="mb-3 touch-none select-none text-center text-4xl font-bold tracking-tight text-white sm:text-5xl"
        data-testid="whos-watching"
        aria-label="Who's watching? Hold to show administrator profiles."
        onPointerDown={startHold}
        onPointerUp={endHold}
        onPointerLeave={endHold}
        onPointerCancel={endHold}
        onContextMenu={(e) => e.preventDefault()}
      >
        Who&apos;s watching?
      </h1>
      <p className="mb-12 text-center text-white/50">
        {holding
          ? "Keep holding…"
          : showAdmins
            ? "Administrator profiles are visible. Tap one to continue."
            : "Tap a profile to continue, or Add profile for someone new."}
      </p>
      {loadError && <p className="mb-6 text-rose-300">{loadError}</p>}
      {tapError && <p className="mb-6 text-rose-300">{tapError}</p>}
      {!profiles && !loadError && <p className="text-white/50">Loading profiles…</p>}
      {profiles && visible.length === 0 && (
        <p className="mb-6 max-w-sm text-center text-white/50">
          No family profiles yet. Tap <span className="text-white/80">Add profile</span> to create one.
        </p>
      )}
      <ul className="flex flex-wrap items-start justify-center gap-8 sm:gap-10">
        {visible.map((profile) => (
          <li key={profile.id}>
            <button
              type="button"
              data-testid="profile-tile"
              data-admin={profile.is_admin ? "true" : "false"}
              disabled={busyId === profile.id}
              onClick={() => void openProfile(profile)}
              className="group flex w-28 flex-col items-center gap-3 sm:w-36 disabled:opacity-60"
            >
              <span
                className="flex h-24 w-24 items-center justify-center rounded-2xl text-4xl font-bold text-white shadow-lg transition group-hover:scale-105 group-focus-visible:ring-2 group-focus-visible:ring-white sm:h-32 sm:w-32 sm:text-5xl"
                style={{ backgroundColor: profile.avatar_color }}
              >
                {(profile.display_name.trim()[0] || "?").toUpperCase()}
              </span>
              <span className="text-center text-base font-medium text-white/90 sm:text-lg">{profile.display_name}</span>
              <span className="text-xs text-white/40">
                {busyId === profile.id
                  ? "Opening…"
                  : profile.uses_pin
                    ? "PIN"
                    : profile.is_kid
                      ? "Kids"
                      : profile.is_admin
                        ? "Admin"
                        : ""}
              </span>
            </button>
          </li>
        ))}
        <li>
          <button
            type="button"
            data-testid="add-profile-tile"
            onClick={() => setAdding(true)}
            className="group flex w-28 flex-col items-center gap-3 sm:w-36"
            aria-label="Add profile"
          >
            <span className="flex h-24 w-24 items-center justify-center rounded-2xl bg-white text-black shadow-lg transition group-hover:scale-105 group-focus-visible:ring-2 group-focus-visible:ring-white sm:h-32 sm:w-32">
              <Plus size={40} strokeWidth={2} aria-hidden />
            </span>
            <span className="text-center text-base font-medium text-white sm:text-lg">Add profile</span>
            <span className="text-xs text-white/40">New</span>
          </button>
        </li>
      </ul>
    </main>
  );
}

function AddProfileFlow({ onBack, onDone }: { onBack: () => void; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState({
    display_name: "",
    pin: "",
    use_pin: false,
    is_kid: false,
    max_rating_level: 2,
  });
  const field = "w-full rounded-xl bg-white/5 px-4 py-3 text-white ring-1 ring-white/10 outline-none focus:ring-2 focus:ring-accent";

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!form.display_name.trim()) {
      setError("Enter a name for the profile.");
      return;
    }
    if (!form.is_kid && form.use_pin && form.pin.length !== 4 && form.pin.length !== 6) {
      setError("PIN must be 4 or 6 digits, or turn Require a PIN off.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await addHouseholdProfile({
        display_name: form.display_name.trim(),
        pin: form.is_kid || !form.use_pin ? null : form.pin,
        is_kid: form.is_kid,
        max_rating_level: form.is_kid ? form.max_rating_level : 4,
      });
      onDone();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="room flex min-h-screen flex-col items-center justify-center px-4 py-10">
      <button type="button" onClick={onBack} className="mb-8 flex items-center gap-2 text-sm text-white/60 hover:text-white">
        <ArrowLeft size={16} /> Back
      </button>
      <h2 className="mb-2 text-2xl font-semibold text-white">Add a profile</h2>
      <p className="mb-8 max-w-sm text-center text-sm text-white/55">Choose a name. Kids open with a tap; adults can use an optional PIN.</p>
      {error && (
        <p role="alert" className="mb-4 text-sm text-rose-300">
          {error}
        </p>
      )}
      <form onSubmit={submit} className="w-full max-w-md space-y-4 rounded-3xl bg-surface p-6 ring-1 ring-white/10" aria-label="New profile">
        <input
          className={field}
          placeholder="Name shown on the profile"
          required
          value={form.display_name}
          onChange={(e) => setForm({ ...form, display_name: e.target.value })}
        />
        <label className="flex items-center gap-2 text-sm text-white/70">
          <input
            type="checkbox"
            checked={form.is_kid}
            onChange={(e) =>
              setForm({
                ...form,
                is_kid: e.target.checked,
                use_pin: e.target.checked ? false : form.use_pin,
                pin: e.target.checked ? "" : form.pin,
              })
            }
          />
          Kid&apos;s profile
        </label>
        {!form.is_kid && (
          <label className="flex items-center gap-2 text-sm text-white/70">
            <input
              type="checkbox"
              checked={form.use_pin}
              onChange={(e) => setForm({ ...form, use_pin: e.target.checked, pin: e.target.checked ? form.pin : "" })}
            />
            Require a PIN
          </label>
        )}
        {!form.is_kid && form.use_pin && (
          <PinPad value={form.pin} onChange={(pin) => setForm({ ...form, pin })} disabled={busy} label="New profile PIN" />
        )}
        {form.is_kid && <p className="text-xs text-white/45">Kids&apos; profiles don&apos;t use a PIN — tap the tile to open.</p>}
        {form.is_kid && (
          <select
            className={field}
            value={form.max_rating_level}
            onChange={(e) => setForm({ ...form, max_rating_level: Number(e.target.value) })}
            aria-label="Allowed ratings"
          >
            {[1, 2, 3].map((level) => (
              <option key={level} value={level}>
                {KID_LEVELS[level]}
              </option>
            ))}
          </select>
        )}
        <button type="submit" disabled={busy} className="flex w-full items-center justify-center gap-2 rounded-full bg-white py-3 font-semibold text-black disabled:opacity-50">
          <UserPlus size={18} />
          {busy ? "Saving…" : "Add profile"}
        </button>
      </form>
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
  onSignedIn: (user: User) => void;
}) {
  const [pin, setPin] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resetting, setResetting] = useState(false);

  async function signInWithPassword(password: string) {
    setBusy(true);
    setError(null);
    try {
      const { user } = await signInProfile(profile.id, undefined, password);
      onSignedIn(user);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    if (resetting || profile.password_login) return;
    if (pin.length !== 4 && pin.length !== 6) return;
    const delay = pin.length === 4 ? 700 : 0;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      void (async () => {
        setBusy(true);
        setError(null);
        try {
          const { user } = await signInProfile(profile.id, pin);
          if (!cancelled) onSignedIn(user);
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
  }, [pin, profile.id, profile.password_login, resetting, onSignedIn]);

  if (profile.is_admin && !profile.uses_pin) {
    return <AdminPinWithSetupCode profile={profile} onBack={onBack} onSignedIn={onSignedIn} />;
  }

  if (resetting) {
    return (
      <ResetPinFlow
        profile={profile}
        onBack={() => {
          setResetting(false);
          setError(null);
          setPin("");
        }}
        onDone={() => {
          setResetting(false);
          setError(null);
          setPin("");
        }}
      />
    );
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
      <div className="w-full max-w-sm space-y-4">
        {profile.password_login ? (
          <OldPasswordForm disabled={busy} onSubmit={(password) => void signInWithPassword(password)} />
        ) : (
          <PinPad value={pin} onChange={setPin} disabled={busy} />
        )}
        {error && (
          <p role="alert" data-testid="auth-error" className="text-center text-sm text-rose-300">
            {error}
          </p>
        )}
        {busy && <p className="text-center text-sm text-white/50">Signing in…</p>}
        <button
          type="button"
          data-testid="forgot-pin"
          onClick={() => setResetting(true)}
          className="w-full text-center text-sm text-white/55 hover:text-white"
        >
          Forgot PIN? Reset with an administrator
        </button>
      </div>
    </main>
  );
}

function ResetPinFlow({ profile, onBack, onDone }: { profile: PublicProfile; onBack: () => void; onDone: () => void }) {
  const [admins, setAdmins] = useState<PublicProfile[]>([]);
  const [admin, setAdmin] = useState<PublicProfile | null>(null);
  const [adminPin, setAdminPin] = useState("");
  const [newPin, setNewPin] = useState("");
  const [step, setStep] = useState<"pick" | "admin-pin" | "new-pin">("pick");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    listProfiles()
      .then((data) => setAdmins(data.profiles.filter((p) => p.is_admin)))
      .catch((err: unknown) => setLoadError(err instanceof Error ? err.message : String(err)));
  }, []);

  async function pickAdmin(person: PublicProfile) {
    setAdmin(person);
    setAdminPin("");
    setError(null);
    if (person.uses_pin) {
      setStep("admin-pin");
      return;
    }
    setStep("new-pin");
  }

  useEffect(() => {
    if (step !== "admin-pin" || !admin || admin.password_login) return;
    if (adminPin.length !== 4 && adminPin.length !== 6) return;
    const delay = adminPin.length === 4 ? 700 : 0;
    const timer = window.setTimeout(() => setStep("new-pin"), delay);
    return () => window.clearTimeout(timer);
  }, [adminPin, admin, step]);

  useEffect(() => {
    if (step !== "new-pin" || !admin) return;
    if (newPin.length !== 4 && newPin.length !== 6) return;
    const delay = newPin.length === 4 ? 700 : 0;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      void (async () => {
        setBusy(true);
        setError(null);
        try {
          await resetPinWithAdmin(profile.id, admin.id, admin.uses_pin ? adminPin : null, newPin);
          if (!cancelled) onDone();
        } catch (err) {
          if (!cancelled) {
            setError(err instanceof Error ? err.message : String(err));
            setNewPin("");
            if (admin.uses_pin) {
              setAdminPin("");
              setStep("admin-pin");
            }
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
  }, [newPin, step, admin, adminPin, profile.id, onDone]);

  return (
    <main className="room flex min-h-screen flex-col items-center justify-center px-4 py-10">
      <button type="button" onClick={onBack} className="mb-8 flex items-center gap-2 text-sm text-white/60 hover:text-white">
        <ArrowLeft size={16} /> Back
      </button>
      <h2 className="mb-2 text-2xl font-semibold text-white">Reset PIN</h2>
      <p className="mb-8 max-w-sm text-center text-sm text-white/55">
        An administrator can set a new PIN for <span className="text-white/80">{profile.display_name}</span>.
      </p>
      {loadError && <p className="mb-4 text-sm text-rose-300">{loadError}</p>}
      {error && (
        <p role="alert" className="mb-4 text-sm text-rose-300">
          {error}
        </p>
      )}

      {step === "pick" && (
        <ul className="flex flex-wrap justify-center gap-6">
          {admins.map((person) => (
            <li key={person.id}>
              <button type="button" onClick={() => void pickAdmin(person)} className="flex w-28 flex-col items-center gap-2">
                <span
                  className="flex h-20 w-20 items-center justify-center rounded-2xl text-3xl font-bold text-white"
                  style={{ backgroundColor: person.avatar_color }}
                >
                  {(person.display_name.trim()[0] || "?").toUpperCase()}
                </span>
                <span className="text-sm text-white/80">{person.display_name}</span>
              </button>
            </li>
          ))}
          {admins.length === 0 && !loadError && <p className="text-sm text-white/50">No administrator profiles yet.</p>}
        </ul>
      )}

      {step === "admin-pin" && admin && (
        <div className="w-full max-w-sm space-y-4">
          <p className="text-center text-white/70">{admin.display_name}&apos;s {admin.password_login ? "password" : "PIN"}</p>
          {admin.password_login ? (
            <OldPasswordForm
              disabled={busy}
              label="Administrator password"
              onSubmit={(password) => {
                setAdminPin(password);
                setStep("new-pin");
              }}
            />
          ) : (
            <PinPad value={adminPin} onChange={setAdminPin} disabled={busy} label="Administrator PIN" />
          )}
        </div>
      )}

      {step === "new-pin" && (
        <div className="w-full max-w-sm space-y-4">
          <p className="text-center text-white/70">New PIN for {profile.display_name}</p>
          <PinPad value={newPin} onChange={setNewPin} disabled={busy} label="New PIN" />
          {!profile.is_admin && (
          <button
            type="button"
            disabled={busy || !admin}
            className="w-full text-center text-sm text-white/55 hover:text-white disabled:opacity-40"
            onClick={() => {
              if (!admin) return;
              setBusy(true);
              void resetPinWithAdmin(profile.id, admin.id, admin.uses_pin ? adminPin : null, null, true)
                .then(() => onDone())
                .catch((err: unknown) => setError(err instanceof Error ? err.message : String(err)))
                .finally(() => setBusy(false));
            }}
          >
            Remove PIN instead (tap to enter)
          </button>
          )}
          {busy && <p className="text-center text-sm text-white/50">Saving…</p>}
        </div>
      )}
    </main>
  );
}

// An administrator left without a PIN by an early test version: the admin
// tile never opens with a tap, so a PIN is set with the setup code from the
// server's log (only whoever runs the server can read it).
function AdminPinWithSetupCode({
  profile,
  onBack,
  onSignedIn,
}: {
  profile: PublicProfile;
  onBack: () => void;
  onSignedIn: (user: User) => void;
}) {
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
      const { user } = await setAdminPinWithSetupCode(profile.id, setupCode, pin);
      onSignedIn(user);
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
      <form onSubmit={submit} className="w-full max-w-sm space-y-4" aria-label="Set the administrator's PIN" data-testid="admin-pin-setup">
        <h2 className="text-2xl font-semibold text-white">{profile.display_name} needs a PIN</h2>
        <p className="text-sm text-white/60">
          The administrator&apos;s profile always has a PIN. To set it, enter the setup code from the server&apos;s log
          (run <code className="text-white/70">docker compose logs backend</code> on the server and look for &ldquo;setup code&rdquo;).
        </p>
        <label className="block space-y-1.5 text-sm font-medium text-white/80">
          <span>Setup code</span>
          <input className={field} autoComplete="off" spellCheck={false} value={setupCode} onChange={(e) => setSetupCode(e.target.value)} required />
        </label>
        <PinPad value={pin} onChange={setPin} disabled={busy} label="Choose a PIN" />
        {error && (
          <p role="alert" className="text-sm text-rose-300">
            {error}
          </p>
        )}
        <button type="submit" disabled={busy} className="w-full rounded-xl bg-white px-4 py-3 font-semibold text-black disabled:opacity-50">
          {busy ? "Saving…" : "Set PIN and continue"}
        </button>
      </form>
    </main>
  );
}
