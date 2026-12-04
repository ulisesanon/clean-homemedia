"use client";

// Sets the time-of-day phase on the page root, then keeps it current.
// The colors themselves live in globals.css.

import { useLayoutEffect } from "react";
import { phaseAt, phaseColorScheme } from "@/lib/day-sky";

const THEME_COLOR: Record<ReturnType<typeof phaseAt>, string> = {
  day: "#eef1f5",
  dusk: "#171520",
  night: "#0b0e14",
};

function paint(date: Date) {
  const phase = phaseAt(date);
  const root = document.documentElement;
  root.dataset.dayphase = phase;
  root.style.colorScheme = phaseColorScheme(phase);
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", THEME_COLOR[phase]);
}

export function DaySky() {
  useLayoutEffect(() => {
    paint(new Date());
    const timer = window.setInterval(() => paint(new Date()), 60_000);
    const onWake = () => {
      if (document.visibilityState === "visible") paint(new Date());
    };
    document.addEventListener("visibilitychange", onWake);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onWake);
    };
  }, []);

  return null;
}
