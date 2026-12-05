"use client";

// A small form for choosing a new password: labelled, hidden-text fields
// (so password managers and screen readers understand them), typed twice to
// catch typos. Used by "Change my password" (asks for the current one too)
// and by an administrator's "Reset password".

import { type FormEvent, useId, useState } from "react";

export const PASSWORD_MIN_LENGTH = 8;

export function PasswordForm({
  title,
  askCurrent,
  submitLabel,
  note,
  onSubmit,
  onCancel,
}: {
  title: string;
  askCurrent: boolean;
  submitLabel: string;
  note?: string;
  onSubmit: (current: string, next: string) => Promise<void>;
  onCancel: () => void;
}) {
  const id = useId();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (next !== again) {
      setError("The two new passwords don't match.");
      return;
    }
    setError(null);
    setBusy(true);
    try {
      await onSubmit(current, next);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  const field = "w-full rounded-xl bg-white/5 px-3 py-2 text-sm text-white ring-1 ring-white/10";
  const label = "block text-xs text-white/70";
  return (
    <form onSubmit={submit} aria-label={title} className="space-y-2 p-2">
      <p className="text-sm font-semibold text-white">{title}</p>
      {askCurrent && (
        <div className="space-y-1">
          <label htmlFor={`${id}-current`} className={label}>
            Current password
          </label>
          <input id={`${id}-current`} className={field} type="password" required autoComplete="current-password" autoFocus value={current} onChange={(e) => setCurrent(e.target.value)} />
        </div>
      )}
      <div className="space-y-1">
        <label htmlFor={`${id}-new`} className={label}>
          New password ({PASSWORD_MIN_LENGTH}+ characters)
        </label>
        <input id={`${id}-new`} className={field} type="password" required minLength={PASSWORD_MIN_LENGTH} autoComplete="new-password" autoFocus={!askCurrent} value={next} onChange={(e) => setNext(e.target.value)} />
      </div>
      <div className="space-y-1">
        <label htmlFor={`${id}-again`} className={label}>
          New password again
        </label>
        <input id={`${id}-again`} className={field} type="password" required minLength={PASSWORD_MIN_LENGTH} autoComplete="new-password" value={again} onChange={(e) => setAgain(e.target.value)} />
      </div>
      {note && <p className="text-xs text-white/70">{note}</p>}
      {error && (
        <p role="alert" className="text-xs text-rose-300">
          {error}
        </p>
      )}
      <div className="flex gap-2 pt-1">
        <button type="submit" disabled={busy} className="flex-1 rounded-full bg-white py-1.5 text-sm font-semibold text-black disabled:opacity-60">
          {submitLabel}
        </button>
        <button type="button" onClick={onCancel} className="flex-1 rounded-full bg-white/10 py-1.5 text-sm text-white">
          Cancel
        </button>
      </div>
    </form>
  );
}
