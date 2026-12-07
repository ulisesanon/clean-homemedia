"use client";

// Who is signed in: change/remove PIN (adults), switch profile, admin-search log out.

import { OldPasswordForm, PinPad, pinComplete } from "@/components/PinPad";
import { changeOwnPin, clearOwnPin, lockAdminSearch, signOut, type User } from "@/lib/api";
import { KeyRound, LogOut, ShieldOff, Users, X } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";

type Props = {
  user: User;
  onSignedOut: () => void;
  adminSearchUnlocked?: boolean;
  onAdminSearchLocked?: () => void;
};

// Changing or removing your PIN first asks for the current one (or the old
// password), so a TV someone left signed in can't be used to take a profile over.
type PinTask = { mode: "change" | "remove"; step: "current" | "new" };

export function ProfileMenu({ user, onSignedOut, adminSearchUnlocked = false, onAdminSearchLocked }: Props) {
  const [open, setOpen] = useState(false);
  const [task, setTask] = useState<PinTask | null>(null);
  const [currentPin, setCurrentPin] = useState("");
  const [pin, setPin] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const menuId = useId();
  const wrapper = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const item = "flex w-full items-center gap-2 rounded-xl px-3 py-2 text-left text-sm text-white hover:bg-white/10";
  const color = user.avatar_color ?? "#4C6EF5";
  const hasSecret = Boolean(user.uses_pin);

  function closeTask() {
    setTask(null);
    setCurrentPin("");
    setPin("");
    setError(null);
  }

  function startTask(mode: PinTask["mode"]) {
    closeTask();
    setOpen(false);
    setTask({ mode, step: hasSecret ? "current" : "new" });
  }

  // Close on Escape (focus back on the button) and on a click outside the menu.
  useEffect(() => {
    if (!open && !task) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
        closeTask();
        button.current?.focus();
      }
    };
    const onPointer = (event: PointerEvent) => {
      if (wrapper.current && !wrapper.current.contains(event.target as Node)) {
        setOpen(false);
        closeTask();
      }
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPointer);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPointer);
    };
  }, [open, task]);

  async function save(current: string | null, next: string | null) {
    setBusy(true);
    setError(null);
    try {
      if (next) await changeOwnPin(current, next);
      else await clearOwnPin(current);
      await signOut().catch(() => undefined);
      onSignedOut();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      // Start again from the current PIN: it may be what was wrong.
      setCurrentPin("");
      setPin("");
      setTask((t) => (t ? { ...t, step: hasSecret ? "current" : "new" } : t));
    } finally {
      setBusy(false);
    }
  }

  function currentDone(value: string) {
    if (!task) return;
    if (task.mode === "remove") void save(value, null);
    else setTask({ ...task, step: "new" });
  }

  // A keypad moves on with OK (or at the 6th digit), never after a pause:
  // a pause after "1234" used to send part of "123456" (CodeRabbit).
  function keypadDone(value: string) {
    if (!task || busy || !pinComplete(value)) return;
    if (task.step === "current") currentDone(value);
    else void save(hasSecret ? currentPin : null, value);
  }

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
          closeTask();
        }}
        className="flex items-center gap-2 rounded-full bg-white/5 px-3 py-2 text-sm text-white ring-1 ring-white/10"
      >
        <span
          className="flex h-7 w-7 items-center justify-center rounded-lg text-sm font-bold text-white"
          style={{ backgroundColor: color }}
          aria-hidden="true"
        >
          {(user.display_name.trim()[0] || "?").toUpperCase()}
        </span>
        {user.display_name}
        {user.is_kid && <span className="rounded-full bg-emerald-400/20 px-2 text-xs text-emerald-200">Kid</span>}
        {adminSearchUnlocked && <span className="rounded-full bg-amber-400/20 px-2 text-xs text-amber-100">Admin search</span>}
      </button>
      {open && !task && (
        <div id={menuId} className="menu-surface absolute right-0 z-40 mt-2 w-56 rounded-2xl p-2 shadow-2xl ring-1 ring-white/10">
          {/* Kids' profiles are managed by an adult on the People page. */}
          {!user.is_kid && (
            <button type="button" data-testid="change-pin" className={item} onClick={() => startTask("change")}>
              <KeyRound size={16} aria-hidden="true" /> {hasSecret && !user.password_login ? "Change my PIN" : "Set a PIN"}
            </button>
          )}
          {/* The administrator's PIN can be changed, never removed. */}
          {!user.is_kid && !user.is_admin && hasSecret && (
            <button type="button" data-testid="remove-pin" className={item} onClick={() => startTask("remove")}>
              <KeyRound size={16} aria-hidden="true" /> {user.password_login ? "Remove my password" : "Remove my PIN"}
            </button>
          )}
          {adminSearchUnlocked && (
            <button
              type="button"
              data-testid="admin-search-logout"
              className={item}
              disabled={busy}
              onClick={async () => {
                // Shown as locked only once the server agrees (CodeRabbit).
                setBusy(true);
                setError(null);
                try {
                  await lockAdminSearch();
                  onAdminSearchLocked?.();
                  setOpen(false);
                } catch (err) {
                  setError(`Couldn't lock Admin search: ${err instanceof Error ? err.message : String(err)}. Try again.`);
                } finally {
                  setBusy(false);
                }
              }}
            >
              <ShieldOff size={16} aria-hidden="true" /> Log out Admin search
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
            <Users size={16} aria-hidden="true" /> Switch profile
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
            <LogOut size={16} aria-hidden="true" /> Sign out
          </button>
          {error && !task && (
            <p role="alert" className="px-3 py-2 text-sm text-rose-300">
              {error}
            </p>
          )}
        </div>
      )}
      {task && (
        <div
          className="menu-surface absolute right-0 z-40 mt-2 w-72 space-y-3 rounded-2xl p-4 shadow-2xl ring-1 ring-white/10"
          data-testid="change-pin-panel"
        >
          <div className="flex items-center justify-between gap-2">
            <p className="text-sm font-medium text-white">
              {task.step === "current"
                ? user.password_login
                  ? "Your current password"
                  : "Your current PIN"
                : hasSecret && !user.password_login
                  ? "New PIN"
                  : "Choose a PIN"}
            </p>
            <button type="button" aria-label="Cancel" className="rounded-full bg-white/10 p-1.5 text-white" onClick={closeTask}>
              <X size={14} aria-hidden="true" />
            </button>
          </div>
          <p className="text-xs text-white/60">Your other devices will be signed out, and you&apos;ll pick a profile again here.</p>
          {task.step === "current" && user.password_login ? (
            <OldPasswordForm disabled={busy} label="Current password" onSubmit={(value) => {
              setCurrentPin(value);
              currentDone(value);
            }} />
          ) : task.step === "current" ? (
            <PinPad value={currentPin} onChange={setCurrentPin} disabled={busy} label="Current PIN" onSubmit={keypadDone} />
          ) : (
            <PinPad value={pin} onChange={setPin} disabled={busy} label="New PIN" onSubmit={keypadDone} />
          )}
          {error && (
            <p role="alert" className="text-sm text-rose-300">
              {error}
            </p>
          )}
          {busy && <p className="text-xs text-white/60">Saving…</p>}
        </div>
      )}
    </div>
  );
}
