"use client";

// The white pill for a screen's main action (e.g. "Play channel"). Same shape
// as a focused Apple TV row: white fill, dark label, obvious keyboard ring.

import type { ComponentProps } from "react";
import { cn } from "@/lib/utils";

type Props = ComponentProps<"button">;

export function ActionButton({ className, type = "button", ...props }: Props) {
  return (
    <button
      type={type}
      className={cn(
        "inline-flex items-center gap-2 rounded-full bg-white px-5 py-2.5 text-sm font-semibold text-black",
        "transition hover:scale-[1.02] focus-visible:scale-[1.02] focus-visible:ring-2 focus-visible:ring-white focus-visible:ring-offset-2 focus-visible:ring-offset-canvas focus-visible:outline-none",
        "disabled:cursor-wait disabled:bg-white/20 disabled:text-white/70 disabled:hover:scale-100 disabled:focus-visible:scale-100",
        className,
      )}
      {...props}
    />
  );
}
