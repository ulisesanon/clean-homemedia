"use client";

// For the single administrator: add people, optional PINs, kids' profiles,
// transfer or revoke admin, remove accounts.

import { PinPad, pinComplete } from "@/components/PinPad";
import { addUser, changeUser, listUsers, makeAdmin, removeUser, revokeAdmin, type User } from "@/lib/api";
import { KeyRound, Shield, ShieldOff, Trash2, UserPlus, X } from "lucide-react";
import { type FormEvent, useCallback, useEffect, useState } from "react";

export const KID_LEVELS: Record<number, string> = {
  1: "Little kids (G, TV-Y, TV-G)",
  2: "Kids (up to PG, TV-PG)",
  3: "Teens (up to PG-13, TV-14)",
  4: "Everything",
};

export function PeopleView({ me, onLostAdmin }: { me: User; onLostAdmin?: () => void }) {
  const [users, setUsers] = useState<User[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [resetting, setResetting] = useState<User | null>(null);
  const [newPin, setNewPin] = useState("");
  const [resetBusy, setResetBusy] = useState(false);
  const [form, setForm] = useState({
    display_name: "",
    pin: "",
    use_pin: false,
    is_kid: false,
    max_rating_level: 2,
  });

  const load = useCallback(async () => {
    try {
      setUsers(await listUsers());
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);

  // One save or removal at a time (the busy flag blocks the other), sent
  // with OK or the 6th digit, never after a pause; the busy flag is always
  // released when it finishes (CodeRabbit).
  async function saveResetPin(change: { pin: string } | { clear_pin: true }) {
    if (!resetting || resetBusy) return;
    if ("pin" in change && !pinComplete(change.pin)) return;
    setResetBusy(true);
    setError(null);
    try {
      await changeUser(resetting.id, change);
      // Other rows' Reset PIN buttons are disabled while this runs, so the
      // panel is still this profile's.
      setResetting(null);
      setNewPin("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setNewPin("");
    } finally {
      setResetBusy(false);
    }
  }

  async function run(action: () => Promise<unknown>) {
    setError(null);
    try {
      await action();
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!form.is_kid && form.use_pin && form.pin.length !== 4 && form.pin.length !== 6) {
      setError("PIN must be 4 or 6 digits, or turn Require PIN off.");
      return;
    }
    await run(() =>
      addUser({
        display_name: form.display_name,
        pin: form.is_kid || !form.use_pin ? null : form.pin,
        is_admin: false,
        is_kid: form.is_kid,
        max_rating_level: form.max_rating_level,
      }),
    );
    setForm({ ...form, display_name: "", pin: "", use_pin: false, is_kid: false });
  }

  const field = "rounded-xl bg-white/5 px-3 py-2 text-white ring-1 ring-white/10";
  return (
    <section aria-label="People" className="space-y-5">
      <div>
        <h2 className="text-2xl font-bold tracking-tight text-white">People</h2>
        <p className="mt-1 text-sm text-white/60">Only one administrator is allowed. You approve admin access by transferring it.</p>
      </div>
      {error && <p role="alert" className="text-rose-300">{error}</p>}

      {resetting && (
        <div className="space-y-4 rounded-2xl bg-surface p-5 ring-1 ring-white/10" data-testid="reset-pin-panel">
          <div className="flex items-start justify-between gap-3">
            <div>
              <h3 className="font-semibold text-white">PIN for {resetting.display_name}</h3>
              <p className="text-sm text-white/60">Enter a new 4- or 6-digit PIN, or remove it.</p>
            </div>
            <button
              type="button"
              aria-label="Cancel"
              disabled={resetBusy}
              className="rounded-full bg-white/10 p-2 text-white disabled:opacity-40"
              onClick={() => {
                setResetting(null);
                setNewPin("");
              }}
            >
              <X size={16} />
            </button>
          </div>
          <PinPad
            value={newPin}
            onChange={setNewPin}
            disabled={resetBusy}
            label={`New PIN for ${resetting.display_name}`}
            onSubmit={(value) => void saveResetPin({ pin: value })}
          />
          {!resetting.is_admin && (
          <button
            type="button"
            disabled={resetBusy}
            className="text-sm text-white/55 hover:text-white disabled:opacity-40"
            onClick={() => void saveResetPin({ clear_pin: true })}
          >
            Remove PIN (tap to enter)
          </button>
          )}
          {resetBusy && <p className="text-sm text-white/60">Saving…</p>}
        </div>
      )}

      <ul className="space-y-2">
        {users.map((u) => (
          <li key={u.id} data-testid="user-row" className="flex flex-wrap items-center gap-3 rounded-2xl bg-surface p-3 ring-1 ring-white/10">
            <span
              className="flex h-10 w-10 items-center justify-center rounded-xl text-lg font-bold text-white"
              style={{ backgroundColor: u.avatar_color ?? "#4C6EF5" }}
            >
              {(u.display_name.trim()[0] || "?").toUpperCase()}
            </span>
            <span className="min-w-40 flex-1">
              <span className="block font-semibold text-white">{u.display_name}</span>
              <span className="block text-xs text-white/60">
                {u.is_admin ? "Administrator" : u.is_kid ? "Kid" : "Adult"}
                {u.password_login ? " · old password" : u.uses_pin ? " · PIN on" : " · no PIN"}
              </span>
            </span>
            {u.is_kid && (
              <select
                aria-label={`Allowed ratings for ${u.display_name}`}
                className={field}
                value={u.max_rating_level}
                onChange={(e) => run(() => changeUser(u.id, { max_rating_level: Number(e.target.value) }))}
              >
                {[1, 2, 3, 4].map((level) => (
                  <option key={level} value={level}>
                    {KID_LEVELS[level]}
                  </option>
                ))}
              </select>
            )}
            {u.is_kid && u.uses_pin && (
              // A kid account from before PINs still has its old password until it's removed.
              <button
                type="button"
                data-testid="remove-kid-password"
                className="flex items-center gap-1.5 rounded-full bg-white/10 px-3 py-1.5 text-sm text-white"
                onClick={() => void run(() => changeUser(u.id, { clear_pin: true }))}
              >
                <KeyRound size={14} aria-hidden="true" /> Remove password (tap to enter)
              </button>
            )}
            {!u.is_kid && u.id !== me.id && (
              // Your own PIN is changed from the profile menu, which asks for the current one.
              <button
                type="button"
                data-testid="reset-pin"
                disabled={resetBusy}
                className="flex items-center gap-1.5 rounded-full bg-white/10 px-3 py-1.5 text-sm text-white disabled:opacity-40"
                onClick={() => {
                  setError(null);
                  setNewPin("");
                  setResetting(u);
                }}
              >
                <KeyRound size={14} aria-hidden="true" /> {u.uses_pin ? "Reset PIN" : "Add PIN"}
              </button>
            )}
            {!u.is_kid && !u.is_admin && !u.uses_pin && (
              // The administrator's profile always has a PIN.
              <span className="text-xs text-white/60">Add a PIN to make them administrator</span>
            )}
            {!u.is_kid && !u.is_admin && u.uses_pin && (
              <button
                type="button"
                data-testid="make-admin"
                className="flex items-center gap-1.5 rounded-full bg-amber-400 px-3 py-1.5 text-sm font-semibold text-black"
                onClick={() => {
                  if (
                    !window.confirm(
                      `Make ${u.display_name} the only administrator? You will lose admin access and need to sign in as them for People and Admin search.`,
                    )
                  ) {
                    return;
                  }
                  void (async () => {
                    setError(null);
                    try {
                      await makeAdmin(u.id);
                      onLostAdmin?.();
                    } catch (err) {
                      setError(err instanceof Error ? err.message : String(err));
                    }
                  })();
                }}
              >
                <Shield size={14} /> Make administrator
              </button>
            )}
            {u.is_admin && u.id !== me.id && (
              <button
                type="button"
                data-testid="revoke-admin"
                className="flex items-center gap-1.5 rounded-full bg-white/10 px-3 py-1.5 text-sm text-white"
                onClick={() => {
                  if (!window.confirm(`Revoke administrator access from ${u.display_name}? You stay the only admin.`)) return;
                  void run(() => revokeAdmin(u.id));
                }}
              >
                <ShieldOff size={14} /> Revoke admin
              </button>
            )}
            {u.id !== me.id && (
              <button
                type="button"
                aria-label={`Remove ${u.display_name}`}
                className="rounded-full bg-rose-600 p-2 text-white"
                onClick={() => {
                  if (window.confirm(`Remove ${u.display_name}? Their watch progress is deleted too.`)) void run(() => removeUser(u.id));
                }}
              >
                <Trash2 size={16} />
              </button>
            )}
          </li>
        ))}
      </ul>

      <form onSubmit={submit} className="grid gap-3 rounded-2xl bg-surface p-4 ring-1 ring-white/10 sm:grid-cols-2" aria-label="Add a person">
        <h3 className="font-semibold text-white sm:col-span-2">Add a person</h3>
        <input
          className={field}
          aria-label="Name shown on the profile"
          placeholder="Name shown on the profile"
          required
          value={form.display_name}
          onChange={(e) => setForm({ ...form, display_name: e.target.value })}
        />
        <div className="flex flex-wrap items-center gap-4 text-sm text-white/70 sm:col-span-2">
          <label className="flex items-center gap-2">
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
            />{" "}
            Kid&apos;s profile
          </label>
        </div>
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
          <input
            className={field}
            inputMode="numeric"
            pattern="\d{4}|\d{6}"
            aria-label="PIN (4 or 6 digits)"
            placeholder="PIN (4 or 6 digits)"
            required
            autoComplete="new-password"
            value={form.pin}
            onChange={(e) => setForm({ ...form, pin: e.target.value.replace(/\D/g, "").slice(0, 6) })}
          />
        )}
        {form.is_kid && <p className="text-xs text-white/60 sm:col-span-2">Kids&apos; profiles don&apos;t use a PIN.</p>}
        {form.is_kid && (
          <select className={field} aria-label="Allowed ratings" value={form.max_rating_level} onChange={(e) => setForm({ ...form, max_rating_level: Number(e.target.value) })}>
            {[1, 2, 3].map((level) => (
              <option key={level} value={level}>
                {KID_LEVELS[level]}
              </option>
            ))}
          </select>
        )}
        <p className="text-xs text-white/60 sm:col-span-2">
          New profiles are never administrators. To give someone admin access, use Make administrator (you will stop being admin).
        </p>
        <button type="submit" className="flex items-center justify-center gap-2 rounded-full bg-white py-2 font-semibold text-black sm:col-span-2">
          <UserPlus size={16} /> Add
        </button>
      </form>
    </section>
  );
}
