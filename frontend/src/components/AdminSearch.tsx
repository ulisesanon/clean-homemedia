"use client";

// On a kids' profile: Admin search unlock, with the administrator's PIN.

import { OldPasswordForm, PinPad, pinComplete } from "@/components/PinPad";
import { SearchBar } from "@/components/SearchBar";
import {
  listAdmins,
  lockAdminSearch,
  type LibraryHit,
  type PublicProfile,
  unlockAdminSearch,
} from "@/lib/api";
import { ArrowLeft, Shield, ShieldOff } from "lucide-react";
import { useEffect, useRef, useState } from "react";

type Props = {
  unlocked: boolean;
  onUnlockedChange: (unlocked: boolean) => void;
  onOpenLibraryHit: (hit: LibraryHit) => void;
};

export function AdminSearch({ unlocked, onUnlockedChange, onOpenLibraryHit }: Props) {
  const [open, setOpen] = useState(false);
  const [admins, setAdmins] = useState<PublicProfile[]>([]);
  const [picked, setPicked] = useState<PublicProfile | null>(null);
  const [pin, setPin] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // A reply that arrives after this profile's page is gone (say, someone
  // switched profile meanwhile) must not unlock the next profile's panel.
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  useEffect(() => {
    if (!open || unlocked) return;
    listAdmins()
      .then((data) => setAdmins(data.admins))
      .catch((err: unknown) => setError(err instanceof Error ? err.message : String(err)));
  }, [open, unlocked]);

  function chooseAdmin(admin: PublicProfile) {
    // The administrator always has a PIN (or an old password), so it's always asked.
    setError(null);
    setPicked(admin);
    setPin("");
  }

  // Sent with OK / the 6th digit (or the password form's button), never after
  // a pause. While it's being checked, Back and "Choose a different admin" are
  // disabled, so an unlock can't land after the panel looks locked (CodeRabbit).
  async function unlock(secret: string) {
    if (!picked || busy) return;
    if (!picked.password_login && !pinComplete(secret)) return;
    setBusy(true);
    setError(null);
    try {
      await unlockAdminSearch(picked.id, secret);
      if (!mounted.current) return;
      onUnlockedChange(true);
      setPicked(null);
      setPin("");
      setOpen(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setPin("");
    } finally {
      setBusy(false);
    }
  }

  // Locked only once the server agrees: if that fails, the panel stays
  // unlocked with a message, so it never looks locked while it isn't.
  async function logout() {
    setBusy(true);
    setError(null);
    try {
      await lockAdminSearch();
      onUnlockedChange(false);
      setOpen(false);
      setPicked(null);
      setPin("");
    } catch (err) {
      setError(`Couldn't lock Admin search: ${err instanceof Error ? err.message : String(err)}. Try again.`);
    } finally {
      setBusy(false);
    }
  }

  if (!unlocked && !open) {
    return (
      <button
        type="button"
        data-testid="admin-search-open"
        onClick={() => setOpen(true)}
        className="flex items-center gap-2 rounded-full bg-white/10 px-4 py-2 text-sm text-white ring-1 ring-white/10 hover:bg-white/15"
      >
        <Shield size={16} /> Admin search
      </button>
    );
  }

  if (!unlocked && open) {
    return (
      <div className="w-full max-w-lg space-y-4 rounded-3xl bg-surface p-6 ring-1 ring-white/10" data-testid="admin-search-lock">
        <button type="button" disabled={busy} onClick={() => { setOpen(false); setPicked(null); setPin(""); }} className="flex items-center gap-2 text-sm text-white/60 hover:text-white disabled:opacity-40">
          <ArrowLeft size={16} /> Back
        </button>
        <h3 className="text-xl font-semibold text-white">Admin search</h3>
        <p className="text-sm text-white/60">Only an Administrator can unlock this. Pick a profile and enter their PIN.</p>
        {error && <p className="text-sm text-rose-300">{error}</p>}
        {!picked ? (
          <ul className="flex flex-wrap gap-4">
            {admins.map((admin) => (
              <li key={admin.id}>
                <button type="button" disabled={busy} onClick={() => chooseAdmin(admin)} className="flex w-24 flex-col items-center gap-2 disabled:opacity-50">
                  <span
                    className="flex h-16 w-16 items-center justify-center rounded-2xl text-2xl font-bold text-white"
                    style={{ backgroundColor: admin.avatar_color }}
                  >
                    {(admin.display_name.trim()[0] || "?").toUpperCase()}
                  </span>
                  <span className="text-center text-sm text-white/80">{admin.display_name}</span>
                  <span className="text-xs text-white/60">PIN</span>
                </button>
              </li>
            ))}
            {admins.length === 0 && <p className="text-sm text-white/50">No administrator profiles yet.</p>}
          </ul>
        ) : (
          <div className="space-y-4">
            <button type="button" disabled={busy} onClick={() => { setPicked(null); setPin(""); }} className="text-sm text-white/60 hover:text-white disabled:opacity-40">
              Choose a different admin
            </button>
            <p className="text-center font-medium text-white">
              {picked.display_name}&apos;s {picked.password_login ? "password" : "PIN"}
            </p>
            {picked.password_login ? (
              <OldPasswordForm disabled={busy} label="Administrator password" onSubmit={(password) => void unlock(password)} />
            ) : (
              <PinPad value={pin} onChange={setPin} disabled={busy} onSubmit={(value) => void unlock(value)} />
            )}
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-4 rounded-3xl bg-surface p-5 ring-1 ring-white/10" data-testid="admin-search-panel">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-lg font-semibold text-white">Admin search</h3>
          <p className="text-sm text-white/50">Search the library and request titles that aren&apos;t here yet.</p>
        </div>
        <button
          type="button"
          data-testid="admin-search-logout"
          disabled={busy}
          onClick={() => void logout()}
          className="flex items-center gap-2 rounded-full bg-white/10 px-3 py-1.5 text-sm text-white disabled:opacity-40"
        >
          <ShieldOff size={14} /> Log out
        </button>
      </div>
      {error && (
        <p role="alert" className="text-sm text-rose-300">
          {error}
        </p>
      )}
      <SearchBar onOpenLibraryHit={onOpenLibraryHit} autoFocus />
    </div>
  );
}
