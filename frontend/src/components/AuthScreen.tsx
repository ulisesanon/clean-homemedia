"use client";

// The sign-in screen. On the very first start (no accounts yet) it asks for
// the first account instead, which becomes the administrator.

import { LogIn, UserPlus } from "lucide-react";
import { type FormEvent, useState } from "react";
import { setupFirstAccount, signIn, type User } from "@/lib/api";

type Props = { needsSetup: boolean; onSignedIn: (user: User) => void };

export function AuthScreen({ needsSetup, onSignedIn }: Props) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [setupCode, setSetupCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const { user } = needsSetup
        ? await setupFirstAccount(username, password, displayName || username, setupCode)
        : await signIn(username, password);
      onSignedIn(user);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  const field = "w-full rounded-xl bg-white/5 px-4 py-3 text-white ring-1 ring-white/10 outline-none focus:ring-2 focus:ring-accent";
  // Every box has a visible label: a placeholder disappears while you type
  // and isn't a label for screen readers (WCAG 1.3.1, 3.3.2).
  const label = "block space-y-1.5 text-sm font-medium text-white/80";
  return (
    <main className="flex min-h-screen items-center justify-center px-4">
      <form onSubmit={submit} className="w-full max-w-sm space-y-4 rounded-3xl bg-surface p-8 ring-1 ring-white/10" aria-label={needsSetup ? "Create the first account" : "Sign in"}>
        <h1 className="text-3xl font-bold tracking-tight text-white">Media Server</h1>
        <p className="text-sm text-white/60">
          {needsSetup
            ? "Welcome! Create the first account. It becomes the administrator, who can add everyone else (including kids' profiles)."
            : "Sign in to watch."}
        </p>
        {needsSetup && (
          <>
            <label className={label}>
              <span>Setup code</span>
              <input
                className={field}
                autoComplete="off"
                spellCheck={false}
                value={setupCode}
                onChange={(e) => setSetupCode(e.target.value)}
                required
              />
            </label>
            <p className="text-xs text-white/60">
              The setup code is in the server&apos;s log, so only whoever runs the server can create the first account.
              On the server, run <code className="text-white/70">docker compose logs backend</code> and look for
              &ldquo;setup code&rdquo;.
            </p>
          </>
        )}
        <label className={label}>
          <span>Username</span>
          <input className={field} autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required />
        </label>
        {needsSetup && (
          <label className={label}>
            <span>Your name (shown to others)</span>
            <input className={field} placeholder="Optional" value={displayName} onChange={(e) => setDisplayName(e.target.value)} />
          </label>
        )}
        <label className={label}>
          <span>{needsSetup ? "Password (at least 8 characters)" : "Password"}</span>
          <input
            className={field}
            type="password"
            autoComplete={needsSetup ? "new-password" : "current-password"}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            minLength={needsSetup ? 8 : 1}
          />
        </label>
        {error && (
          <p role="alert" data-testid="auth-error" className="text-sm text-rose-300">
            {error}
          </p>
        )}
        <button type="submit" disabled={busy} className="flex w-full items-center justify-center gap-2 rounded-full bg-white py-3 font-semibold text-black disabled:opacity-50">
          {needsSetup ? <UserPlus size={18} /> : <LogIn size={18} />}
          {busy ? "One moment…" : needsSetup ? "Create account" : "Sign in"}
        </button>
      </form>
    </main>
  );
}
