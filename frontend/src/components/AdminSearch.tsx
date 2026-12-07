"use client";

// On a kids' profile: Admin search unlock. Admin PIN only if that admin uses one.

import { OldPasswordForm, PinPad } from "@/components/PinPad";
import { SearchBar } from "@/components/SearchBar";
import {
  listAdmins,
  lockAdminSearch,
  type LibraryHit,
  type PublicProfile,
  unlockAdminSearch,
} from "@/lib/api";
import { ArrowLeft, Shield, ShieldOff } from "lucide-react";
import { useEffect, useState } from "react";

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

  useEffect(() => {
    if (!open || unlocked) return;
    listAdmins()
      .then((data) => setAdmins(data.admins))
      .catch((err: unknown) => setError(err instanceof Error ? err.message : String(err)));
  }, [open, unlocked]);

  async function chooseAdmin(admin: PublicProfile) {
    setError(null);
    if (admin.uses_pin) {
      setPicked(admin);
      setPin("");
      return;
    }
    setBusy(true);
    try {
      await unlockAdminSearch(admin.id);
      onUnlockedChange(true);
      setPicked(null);
      setOpen(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    if (!picked?.uses_pin) return;
    // An old password is sent by its form's button (see OldPasswordForm), a PIN once it's complete.
    if (!picked.password_login && pin.length !== 4 && pin.length !== 6) return;
    if (picked.password_login && !pin) return;
    const delay = picked.password_login ? 0 : pin.length === 4 ? 700 : 0;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      void (async () => {
        setBusy(true);
        setError(null);
        try {
          await unlockAdminSearch(picked.id, pin);
          if (!cancelled) {
            onUnlockedChange(true);
            setPicked(null);
            setPin("");
            setOpen(true);
          }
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
  }, [pin, picked, onUnlockedChange]);

  async function logout() {
    await lockAdminSearch().catch(() => undefined);
    onUnlockedChange(false);
    setOpen(false);
    setPicked(null);
    setPin("");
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
        <button type="button" onClick={() => { setOpen(false); setPicked(null); setPin(""); }} className="flex items-center gap-2 text-sm text-white/60 hover:text-white">
          <ArrowLeft size={16} /> Back
        </button>
        <h3 className="text-xl font-semibold text-white">Admin search</h3>
        <p className="text-sm text-white/55">Only an Administrator can unlock this. Pick a profile{picked?.uses_pin ? " and enter their PIN" : ""}.</p>
        {error && <p className="text-sm text-rose-300">{error}</p>}
        {!picked ? (
          <ul className="flex flex-wrap gap-4">
            {admins.map((admin) => (
              <li key={admin.id}>
                <button type="button" disabled={busy} onClick={() => void chooseAdmin(admin)} className="flex w-24 flex-col items-center gap-2 disabled:opacity-50">
                  <span
                    className="flex h-16 w-16 items-center justify-center rounded-2xl text-2xl font-bold text-white"
                    style={{ backgroundColor: admin.avatar_color }}
                  >
                    {(admin.display_name.trim()[0] || "?").toUpperCase()}
                  </span>
                  <span className="text-center text-sm text-white/80">{admin.display_name}</span>
                  <span className="text-xs text-white/40">{admin.uses_pin ? "PIN" : ""}</span>
                </button>
              </li>
            ))}
            {admins.length === 0 && <p className="text-sm text-white/50">No administrator profiles yet.</p>}
          </ul>
        ) : (
          <div className="space-y-4">
            <button type="button" onClick={() => { setPicked(null); setPin(""); }} className="text-sm text-white/60 hover:text-white">
              Choose a different admin
            </button>
            <p className="text-center font-medium text-white">
              {picked.display_name}&apos;s {picked.password_login ? "password" : "PIN"}
            </p>
            {picked.password_login ? (
              <OldPasswordForm disabled={busy} label="Administrator password" onSubmit={setPin} />
            ) : (
              <PinPad value={pin} onChange={setPin} disabled={busy} />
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
          onClick={() => void logout()}
          className="flex items-center gap-2 rounded-full bg-white/10 px-3 py-1.5 text-sm text-white"
        >
          <ShieldOff size={14} /> Log out
        </button>
      </div>
      <SearchBar onOpenLibraryHit={onOpenLibraryHit} autoFocus />
    </div>
  );
}
