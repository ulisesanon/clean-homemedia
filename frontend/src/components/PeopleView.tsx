"use client";

// For administrators: add people, set up kids' profiles, reset passwords, remove accounts.

import { Trash2, UserPlus } from "lucide-react";
import { type FormEvent, useCallback, useEffect, useState } from "react";
import { addUser, changeUser, listUsers, removeUser, type User } from "@/lib/api";
import { PasswordForm } from "./PasswordForm";

export const KID_LEVELS: Record<number, string> = {
  1: "Little kids (G, TV-Y, TV-G)",
  2: "Kids (up to PG, TV-PG)",
  3: "Teens (up to PG-13, TV-14)",
  4: "Everything",
};

export function PeopleView({ me }: { me: User }) {
  const [users, setUsers] = useState<User[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [resetting, setResetting] = useState<number | null>(null); // whose password form is open
  const [form, setForm] = useState({ username: "", display_name: "", password: "", is_admin: false, is_kid: false, max_rating_level: 2 });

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
    await run(() => addUser({ ...form, display_name: form.display_name || form.username }));
    setForm({ ...form, username: "", display_name: "", password: "" });
  }

  const field = "rounded-xl bg-white/5 px-3 py-2 text-white ring-1 ring-white/10";
  return (
    <section aria-label="People" className="space-y-5">
      <h2 className="text-2xl font-bold tracking-tight text-white">People</h2>
      {error && <p role="alert" className="text-rose-300">{error}</p>}
      <ul className="space-y-2">
        {users.map((u) => (
          <li key={u.id} data-testid="user-row" className="flex flex-wrap items-center gap-3 rounded-2xl bg-surface p-3 ring-1 ring-white/10">
            <span className="min-w-40 flex-1">
              <span className="block font-semibold text-white">{u.display_name}</span>
              <span className="block text-xs text-white/60">
                @{u.username} · {u.is_admin ? "Administrator" : u.is_kid ? "Kid" : "Adult"}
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
            {u.id !== me.id && (
              // Your own password is changed from the profile menu, which asks for the current one.
              <button
                type="button"
                aria-expanded={resetting === u.id}
                className="rounded-full bg-white/10 px-3 py-1.5 text-sm text-white"
                onClick={() => setResetting(resetting === u.id ? null : u.id)}
              >
                Reset password
              </button>
            )}
            {u.id !== me.id && (
              <button
                type="button"
                aria-label={`Remove ${u.display_name}`}
                className="rounded-full bg-rose-500/20 p-2 text-rose-200"
                onClick={() => {
                  if (window.confirm(`Remove ${u.display_name}? Their watch progress is deleted too.`)) void run(() => removeUser(u.id));
                }}
              >
                <Trash2 size={16} />
              </button>
            )}
            {resetting === u.id && (
              <div className="basis-full">
                <div className="max-w-sm">
                  <PasswordForm
                    title={`New password for ${u.display_name}`}
                    askCurrent={false}
                    submitLabel="Set password"
                    note="They'll be signed out everywhere."
                    onSubmit={async (_current, next) => {
                      await changeUser(u.id, { password: next });
                      setResetting(null);
                    }}
                    onCancel={() => setResetting(null)}
                  />
                </div>
              </div>
            )}
          </li>
        ))}
      </ul>

      <form onSubmit={submit} className="grid gap-3 rounded-2xl bg-surface p-4 ring-1 ring-white/10 sm:grid-cols-2" aria-label="Add a person">
        <h3 className="font-semibold text-white sm:col-span-2">Add a person</h3>
        <input className={field} aria-label="Username" placeholder="Username" required value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} />
        <input className={field} aria-label="Name shown to others" placeholder="Name shown to others" value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} />
        <input className={field} type="password" aria-label="Password (8+ characters)" placeholder="Password (8+ characters)" required minLength={8} autoComplete="new-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
        <div className="flex flex-wrap items-center gap-4 text-sm text-white/70">
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={form.is_kid} onChange={(e) => setForm({ ...form, is_kid: e.target.checked, is_admin: false })} /> Kid&apos;s profile
          </label>
          {!form.is_kid && (
            <label className="flex items-center gap-2">
              <input type="checkbox" checked={form.is_admin} onChange={(e) => setForm({ ...form, is_admin: e.target.checked })} /> Administrator
            </label>
          )}
        </div>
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
          Kids only see titles with a known age rating at or below their level (ratings come from TMDB), can&apos;t use Live TV and can&apos;t request titles.
        </p>
        <button type="submit" className="flex items-center justify-center gap-2 rounded-full bg-white py-2 font-semibold text-black sm:col-span-2">
          <UserPlus size={16} /> Add
        </button>
      </form>
    </section>
  );
}
