"use client";

// Who is signed in, with "change my password" and "sign out".

import { KeyRound, LogOut, UserCircle } from "lucide-react";
import { useState } from "react";
import { changeOwnPassword, signOut, type User } from "@/lib/api";

export function ProfileMenu({ user, onSignedOut }: { user: User; onSignedOut: () => void }) {
  const [open, setOpen] = useState(false);
  const item = "flex w-full items-center gap-2 rounded-xl px-3 py-2 text-left text-sm text-white hover:bg-white/10";
  return (
    <div className="relative">
      <button type="button" data-testid="profile-button" onClick={() => setOpen(!open)} className="flex items-center gap-2 rounded-full bg-white/5 px-3 py-2 text-sm text-white ring-1 ring-white/10">
        <UserCircle size={18} /> {user.display_name}
        {user.is_kid && <span className="rounded-full bg-emerald-400/20 px-2 text-xs text-emerald-200">Kid</span>}
      </button>
      {open && (
        <div className="menu-surface absolute right-0 z-40 mt-2 w-56 rounded-2xl p-2 shadow-2xl ring-1 ring-white/10">
          <button
            type="button"
            className={item}
            onClick={async () => {
              const password = window.prompt("New password (at least 8 characters). You'll be signed out everywhere and asked to sign in again.");
              if (!password) return;
              try {
                await changeOwnPassword(password);
                onSignedOut();
              } catch (err) {
                window.alert(err instanceof Error ? err.message : String(err));
              }
            }}
          >
            <KeyRound size={16} /> Change my password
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
