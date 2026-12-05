"use client";

// TV-friendly numeric PIN pad. Accepts 4 or 6 digits; parent submits when ready.

import { Delete } from "lucide-react";

type Props = {
  value: string;
  onChange: (next: string) => void;
  maxLength?: 4 | 6;
  disabled?: boolean;
  label?: string;
};

export function PinPad({ value, onChange, maxLength = 6, disabled = false, label = "PIN" }: Props) {
  const slots = value.length > 4 ? 6 : 4;

  function press(digit: string) {
    if (disabled) return;
    if (value.length >= maxLength) return;
    onChange(value + digit);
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
      <p className="text-center text-xs text-white/45">{slots === 4 ? "4 or 6 digits" : "6 digits"}</p>
      <div className="grid grid-cols-3 gap-2">
        {keys.map((key, index) => {
          if (key === "") return <span key={`empty-${index}`} />;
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
