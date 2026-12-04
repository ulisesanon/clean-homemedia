"use client";

// Paints the sky gradient for the current local time, then keeps it
// moving while the tab is open. The paint itself lives in globals.css.

import { useLayoutEffect } from "react";
import { skyAt } from "@/lib/day-sky";

function paint(date: Date) {
  const sky = skyAt(date);
  const root = document.documentElement;
  root.style.setProperty("--sky-top", sky.top);
  root.style.setProperty("--sky-mid", sky.mid);
  root.style.setProperty("--sky-bottom", sky.bottom);
  root.style.setProperty("--sky-angle", `${sky.angle}deg`);
}

export function DaySky() {
  useLayoutEffect(() => {
    paint(new Date());
    const timer = window.setInterval(() => paint(new Date()), 30_000);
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
