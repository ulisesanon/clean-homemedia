"use client";

// Who is signed in: change/remove PIN, switch profile, admin-search log out.

import { PinPad } from "@/components/PinPad";
import { changeOwnPin, clearOwnPin, lockAdminSearch, signOut, type User } from "@/lib/api";
import { KeyRound, LogOut, ShieldOff, Users, X } from "lucide-react";
import { useEffect, useState } from "react";

type Props = {
  user: User;
  onSignedOut: () => void;
  adminSearchUnlocked?: boolean;
  onAdminSearchLocked?: () => void;
};

export function ProfileMenu({ user, onSignedOut, adminSearchUnlocked = false, onAdminSearchLocked }: Props) {
  const [open, setOpen] = useState(false);
  const [changingPin, setChangingPin] = useState(false);
  const [pin, setPin] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const item = "flex w-full items-center gap-2 rounded-xl px-3 py-2 text-left text-sm text-white hover:bg-white/10";
  const color = user.avatar_color ?? "#4C6EF5";

  useEffect(() => {
    if (!changingPin) return;
    if (pin.length !== 4 && pin.length !== 6) return;
    const delay = pin.length === 4 ? 700 : 0;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      void (async () => {
        setBusy(true);
        setError(null);
        try {
          await changeOwnPin(pin);
          await signOut().catch(() => undefined);
          if (!cancelled) onSignedOut();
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
  }, [pin, changingPin, onSignedOut]);

  return (
    <div className="relative">
      <button
        type="button"
        data-testid="profile-button"
        onClick={() => setOpen(!open)}
        className="flex items-center gap-2 rounded-full bg-white/5 px-3 py-2 text-sm text-white ring-1 ring-white/10"
      >
        <span className="flex h-7 w-7 items-center justify-center rounded-lg text-sm font-bold text-white" style={{ backgroundColor: color }}>
          {(user.display_name.trim()[0] || "?").toUpperCase()}
        </span>
        {user.display_name}
        {user.is_kid && <span className="rounded-full bg-emerald-400/20 px-2 text-xs text-emerald-200">Kid</span>}
        {adminSearchUnlocked && <span className="rounded-full bg-amber-400/20 px-2 text-xs text-amber-100">Admin search</span>}
      </button>
      {open && !changingPin && (
        <div className="menu-surface absolute right-0 z-40 mt-2 w-56 rounded-2xl p-2 shadow-2xl ring-1 ring-white/10">
          <button
            type="button"
            data-testid="change-pin"
            className={item}
            onClick={() => {
              setChangingPin(true);
              setPin("");
              setError(null);
              setOpen(false);
            }}
          >
            <KeyRound size={16} /> {user.uses_pin ? "Change my PIN" : "Add a PIN"}
          </button>
          {user.uses_pin && (
            <button
              type="button"
              className={item}
              onClick={async () => {
                try {
                  await clearOwnPin();
                  await signOut().catch(() => undefined);
                  onSignedOut();
                } catch (err) {
                  window.alert(err instanceof Error ? err.message : String(err));
                }
              }}
            >
              <KeyRound size={16} /> Remove my PIN
            </button>
          )}
          {adminSearchUnlocked && (
            <button
              type="button"
              data-testid="admin-search-logout"
              className={item}
              onClick={async () => {
                await lockAdminSearch().catch(() => undefined);
                onAdminSearchLocked?.();
                setOpen(false);
              }}
            >
              <ShieldOff size={16} /> Log out Admin search
            </button>
          )}
          <button
            type="button"
            data-testid="switch-profile"
            className={item}
            onClick={async () => {
              await signOut().catch(() => undefined);
              onSignedOut();
            }}
          >
            <Users size={16} /> Switch profile
          </button>
          <button
            type="button"
            data-testid="sign-out"
            className={item}
            onClick={async () => {
              await signOut().catch(() => undefined);
              onSignedOut();
            }}
          >
            <LogOut size={16} /> Sign out
          </button>
        </div>
      )}
      {changingPin && (
        <div className="menu-surface absolute right-0 z-40 mt-2 w-72 space-y-3 rounded-2xl p-4 shadow-2xl ring-1 ring-white/10" data-testid="change-pin-panel">
          <div className="flex items-center justify-between gap-2">
            <p className="text-sm font-medium text-white">{user.uses_pin ? "New PIN" : "Add a PIN"}</p>
            <button
              type="button"
              aria-label="Cancel"
              className="rounded-full bg-white/10 p-1.5 text-white"
              onClick={() => {
                setChangingPin(false);
                setPin("");
                setError(null);
              }}
            >
              <X size={14} />
            </button>
          </div>
          <p className="text-xs text-white/50">After saving, you&apos;ll pick a profile again.</p>
          <PinPad value={pin} onChange={setPin} disabled={busy} />
          {error && <p className="text-sm text-rose-300">{error}</p>}
          {busy && <p className="text-xs text-white/50">Saving…</p>}
        </div>
      )}
    </div>
  );
}
