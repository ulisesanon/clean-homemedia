"use client";

// Who is signed in, with "change my PIN", switch profile, and admin-search log out.

import { KeyRound, LogOut, ShieldOff, Users } from "lucide-react";
import { useState } from "react";
import { changeOwnPin, lockAdminSearch, signOut, type User } from "@/lib/api";

type Props = {
  user: User;
  onSignedOut: () => void;
  adminSearchUnlocked?: boolean;
  onAdminSearchLocked?: () => void;
};

export function ProfileMenu({ user, onSignedOut, adminSearchUnlocked = false, onAdminSearchLocked }: Props) {
  const [open, setOpen] = useState(false);
  const item = "flex w-full items-center gap-2 rounded-xl px-3 py-2 text-left text-sm text-white hover:bg-white/10";
  const color = user.avatar_color ?? "#4C6EF5";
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
      {open && (
        <div className="menu-surface absolute right-0 z-40 mt-2 w-56 rounded-2xl p-2 shadow-2xl ring-1 ring-white/10">
          <button
            type="button"
            className={item}
            onClick={async () => {
              const pin = window.prompt("New PIN (4 or 6 digits). You'll be asked to pick a profile again.");
              if (!pin) return;
              try {
                await changeOwnPin(pin);
                await signOut().catch(() => undefined);
                onSignedOut();
              } catch (err) {
                window.alert(err instanceof Error ? err.message : String(err));
              }
            }}
          >
            <KeyRound size={16} /> Change my PIN
          </button>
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
    </div>
  );
}
