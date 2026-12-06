"use client";

// Who is signed in, with "change my password" (adults) and "sign out".

import { KeyRound, LogOut, UserCircle } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { changeOwnPassword, signOut, type User } from "@/lib/api";
import { PasswordForm } from "./PasswordForm";

export function ProfileMenu({ user, onSignedOut }: { user: User; onSignedOut: () => void }) {
  const [open, setOpen] = useState(false);
  const [changingPassword, setChangingPassword] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const menuId = useId();
  const wrapper = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);

  // Close on Escape (focus back on the button) and on a click outside the menu.
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
        setChangingPassword(false);
        button.current?.focus();
      }
    };
    const onPointer = (event: PointerEvent) => {
      if (wrapper.current && !wrapper.current.contains(event.target as Node)) {
        setOpen(false);
        setChangingPassword(false);
      }
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPointer);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPointer);
    };
  }, [open]);

  const item = "flex w-full items-center gap-2 rounded-xl px-3 py-2 text-left text-sm text-white hover:bg-white/10";
  return (
    <div className="relative" ref={wrapper}>
      <button
        ref={button}
        type="button"
        data-testid="profile-button"
        aria-haspopup="true"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        onClick={() => {
          setOpen(!open);
          setChangingPassword(false);
          setNotice(null);
        }}
        className="flex items-center gap-2 rounded-full bg-white/5 px-3 py-2 text-sm text-white ring-1 ring-white/10"
      >
        <UserCircle size={18} aria-hidden="true" /> {user.display_name}
        {user.is_kid && <span className="rounded-full bg-emerald-400/20 px-2 text-xs text-emerald-200">Kid</span>}
      </button>
      {open && (
        <div id={menuId} className="absolute right-0 z-40 mt-2 w-72 rounded-2xl bg-[#111318] p-2 shadow-2xl ring-1 ring-white/10">
          {notice && (
            <p role="status" className="px-3 py-2 text-sm text-emerald-200">
              {notice}
            </p>
          )}
          {changingPassword ? (
            <PasswordForm
              title="Change my password"
              askCurrent
              submitLabel="Change"
              note="Your other devices will be signed out. This one stays signed in."
              onSubmit={async (current, next) => {
                await changeOwnPassword(current, next);
                setChangingPassword(false);
                setNotice("Password changed. Your other devices are signed out.");
              }}
              onCancel={() => setChangingPassword(false)}
            />
          ) : (
            // Kids' passwords are set by an adult on the People page.
            !user.is_kid && (
              <button type="button" className={item} onClick={() => setChangingPassword(true)}>
                <KeyRound size={16} aria-hidden="true" /> Change my password
              </button>
            )
          )}
          <button
            type="button"
            data-testid="sign-out"
            className={item}
            onClick={async () => {
              await signOut().catch(() => undefined);
              onSignedOut();
            }}
          >
            <LogOut size={16} aria-hidden="true" /> Sign out
          </button>
        </div>
      )}
    </div>
  );
}
