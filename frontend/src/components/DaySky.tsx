"use client";

// Living-room sky: day/dusk/night tokens, plus an iPhone-style live wallpaper
// (layered depth, drifting haze, motes, night stars, soft parallax).

import { useLayoutEffect, useRef, useState } from "react";
import { hourOfDay, phaseAt, phaseColorScheme, skyHighlight, type DayPhase } from "@/lib/day-sky";

const THEME_COLOR: Record<DayPhase, string> = {
  day: "#eef1f5",
  dusk: "#171520",
  night: "#0b0e14",
};

// Stable pseudo-random layout so stars/motes don't jump on re-render.
function field(count: number, seed: number) {
  const items: { left: string; top: string; size: string; delay: string; duration: string; opacity: number }[] = [];
  let s = seed;
  const next = () => {
    s = (s * 16807) % 2147483647;
    return (s - 1) / 2147483646;
  };
  for (let i = 0; i < count; i++) {
    items.push({
      left: `${(next() * 100).toFixed(2)}%`,
      top: `${(next() * 100).toFixed(2)}%`,
      size: `${(next() * 2.4 + 0.6).toFixed(2)}px`,
      delay: `${(next() * -20).toFixed(2)}s`,
      duration: `${(12 + next() * 18).toFixed(2)}s`,
      opacity: 0.25 + next() * 0.75,
    });
  }
  return items;
}

const STARS = field(48, 42);
const MOTES = field(22, 99);

function paint(date: Date) {
  const phase = phaseAt(date);
  const root = document.documentElement;
  root.dataset.dayphase = phase;
  root.style.colorScheme = phaseColorScheme(phase);
  const { x, y } = skyHighlight(date);
  root.style.setProperty("--sky-x", `${(x * 100).toFixed(2)}%`);
  root.style.setProperty("--sky-y", `${(y * 100).toFixed(2)}%`);
  root.style.setProperty("--sky-hour", hourOfDay(date).toFixed(4));
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", THEME_COLOR[phase]);
  return phase;
}

export function DaySky() {
  const [phase, setPhase] = useState<DayPhase>("night");
  const rootRef = useRef<HTMLDivElement>(null);
  const target = useRef({ x: 0, y: 0 });
  const current = useRef({ x: 0, y: 0 });
  const raf = useRef(0);

  useLayoutEffect(() => {
    setPhase(paint(new Date()));
    const timer = window.setInterval(() => setPhase(paint(new Date())), 30_000);
    const onWake = () => {
      if (document.visibilityState === "visible") setPhase(paint(new Date()));
    };
    document.addEventListener("visibilitychange", onWake);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onWake);
    };
  }, []);

  useLayoutEffect(() => {
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)");
    if (reduce.matches) return;

    const tick = () => {
      current.current.x += (target.current.x - current.current.x) * 0.06;
      current.current.y += (target.current.y - current.current.y) * 0.06;
      const el = rootRef.current;
      if (el) {
        el.style.setProperty("--parallax-x", `${current.current.x.toFixed(3)}`);
        el.style.setProperty("--parallax-y", `${current.current.y.toFixed(3)}`);
      }
      raf.current = window.requestAnimationFrame(tick);
    };
    raf.current = window.requestAnimationFrame(tick);

    const onMove = (event: PointerEvent) => {
      const nx = (event.clientX / window.innerWidth) * 2 - 1;
      const ny = (event.clientY / window.innerHeight) * 2 - 1;
      target.current = { x: nx, y: ny };
    };
    const onLeave = () => {
      target.current = { x: 0, y: 0 };
    };

    window.addEventListener("pointermove", onMove, { passive: true });
    window.addEventListener("pointerleave", onLeave);
    return () => {
      window.cancelAnimationFrame(raf.current);
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerleave", onLeave);
    };
  }, []);

  return (
    <div ref={rootRef} className="day-sky" data-sky={phase} aria-hidden="true">
      <div className="day-sky__base" />

      <div className="day-sky__layer day-sky__layer--far">
        <span className="day-sky__blob day-sky__blob--a" />
        <span className="day-sky__blob day-sky__blob--b" />
      </div>

      <div className="day-sky__layer day-sky__layer--mid">
        <span className="day-sky__blob day-sky__blob--c" />
        <span className="day-sky__blob day-sky__blob--d" />
        <div className="day-sky__glow day-sky__glow--sun" />
      </div>

      <div className="day-sky__layer day-sky__layer--near">
        <span className="day-sky__blob day-sky__blob--e" />
        <div className="day-sky__glow day-sky__glow--haze" />
      </div>

      <div className="day-sky__stars">
        {STARS.map((star, i) => (
          <span
            key={`s${i}`}
            className="day-sky__star"
            style={{
              left: star.left,
              top: star.top,
              width: star.size,
              height: star.size,
              opacity: star.opacity,
              animationDelay: star.delay,
              animationDuration: star.duration,
            }}
          />
        ))}
      </div>

      <div className="day-sky__motes">
        {MOTES.map((mote, i) => (
          <span
            key={`m${i}`}
            className="day-sky__mote"
            style={{
              left: mote.left,
              top: mote.top,
              width: mote.size,
              height: mote.size,
              animationDelay: mote.delay,
              animationDuration: mote.duration,
            }}
          />
        ))}
      </div>

      <div className="day-sky__play" aria-hidden="true">
        <span className="day-sky__bubble day-sky__bubble--1" />
        <span className="day-sky__bubble day-sky__bubble--2" />
        <span className="day-sky__bubble day-sky__bubble--3" />
        <span className="day-sky__bubble day-sky__bubble--4" />
        <span className="day-sky__hill" />
      </div>

      <div className="day-sky__sheen" />
      <div className="day-sky__veil" />
      <div className="day-sky__grain" />
    </div>
  );
}
