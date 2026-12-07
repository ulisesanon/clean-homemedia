"use client";

// TV-friendly numeric PIN pad. Accepts 4 or 6 digits. With onSubmit, a 6th
// digit submits at once and a 4-digit PIN is sent with the OK key: never on a
// pause, or a pause after "1234" would send part of "123456" (CodeRabbit).

import { Check, Delete } from "lucide-react";
import { useState } from "react";

type Props = {
  value: string;
  onChange: (next: string) => void;
  maxLength?: 4 | 6;
  disabled?: boolean;
  label?: string;
  onSubmit?: (pin: string) => void;
};

export const pinComplete = (pin: string) => pin.length === 4 || pin.length === 6;

export function PinPad({ value, onChange, maxLength = 6, disabled = false, label = "PIN", onSubmit }: Props) {
  const slots = value.length > 4 ? 6 : 4;

  function press(digit: string) {
    if (disabled) return;
    if (value.length >= maxLength) return;
    const next = value + digit;
    onChange(next);
    if (onSubmit && next.length === maxLength) onSubmit(next);
  }

  function backspace() {
    if (disabled) return;
    onChange(value.slice(0, -1));
  }

  const keys = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "", "0", "back"];

  return (
    <div className="mx-auto w-full max-w-xs space-y-6" aria-label={label}>
      <div className="flex justify-center gap-3" aria-live="polite">
        {Array.from({ length: slots }, (_, i) => (
          <span
            key={i}
            className={`h-3 w-3 rounded-full ring-2 ring-white/40 ${i < value.length ? "bg-white" : "bg-transparent"}`}
          />
        ))}
      </div>
      <p className="text-center text-xs text-white/45">{onSubmit && value.length === 4 ? "Press ✓, or keep going for 6 digits" : slots === 4 ? "4 or 6 digits" : "6 digits"}</p>
      <div className="grid grid-cols-3 gap-2">
        {keys.map((key, index) => {
          if (key === "") {
            if (!onSubmit) return <span key={`empty-${index}`} />;
            return (
              <button
                key="ok"
                type="button"
                aria-label="OK"
                data-testid="pin-ok"
                disabled={disabled || !pinComplete(value)}
                onClick={() => onSubmit(value)}
                className="flex h-14 items-center justify-center rounded-2xl bg-white/15 text-white ring-1 ring-white/20 hover:bg-white/25 disabled:opacity-40"
              >
                <Check size={20} />
              </button>
            );
          }
          if (key === "back") {
            return (
              <button
                key="back"
                type="button"
                aria-label="Delete"
                disabled={disabled || value.length === 0}
                onClick={backspace}
                className="flex h-14 items-center justify-center rounded-2xl bg-white/5 text-white ring-1 ring-white/10 hover:bg-white/10 disabled:opacity-40"
              >
                <Delete size={20} />
              </button>
            );
          }
          return (
            <button
              key={key}
              type="button"
              disabled={disabled || value.length >= maxLength}
              onClick={() => press(key)}
              className="h-14 rounded-2xl bg-white/5 text-xl font-semibold text-white ring-1 ring-white/10 hover:bg-white/10 disabled:opacity-40"
            >
              {key}
            </button>
          );
        })}
      </div>
    </div>
  );
}

// For accounts from before PINs: they keep signing in with their old password
// until someone sets a PIN, so upgrading never leaves an account open.
export function OldPasswordForm({
  onSubmit,
  disabled = false,
  label = "Password",
}: {
  onSubmit: (password: string) => void;
  disabled?: boolean;
  label?: string;
}) {
  const [password, setPassword] = useState("");
  return (
    <form
      className="space-y-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (password) onSubmit(password);
      }}
    >
      <label className="block space-y-1.5 text-sm font-medium text-white/80">
        <span>{label}</span>
        <input
          className="w-full rounded-xl bg-white/5 px-4 py-3 text-white ring-1 ring-white/10 outline-none focus:ring-2 focus:ring-accent"
          type="password"
          autoComplete="current-password"
          data-testid="old-password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          disabled={disabled}
          required
        />
      </label>
      <p className="text-xs text-white/60">This profile still uses its password from before PINs. Set a PIN in your profile menu to use the keypad instead.</p>
      <button
        type="submit"
        disabled={disabled || !password}
        className="w-full rounded-xl bg-white px-4 py-3 font-semibold text-black disabled:opacity-50"
      >
        Continue
      </button>
    </form>
  );
}
