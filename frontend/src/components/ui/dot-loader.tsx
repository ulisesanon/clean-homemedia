"use client";

// A small 7×7 grid of dots that plays a simple animation, used as a
// "working on it" indicator. Each frame is a list of which dots (0–48,
// left to right, top to bottom) are lit. Lit dots get the "active" class,
// which the [&.active]:... styles below make bright.

import { useCallback, useEffect, useRef, type ComponentProps } from "react";
import { cn } from "@/lib/utils";

type DotLoaderProps = {
  /** The animation: one list of lit dot numbers per frame. */
  frames: number[][];
  /** Play or pause the animation. */
  isPlaying?: boolean;
  /** Milliseconds per frame. */
  duration?: number;
  /** Extra classes for each dot. */
  dotClassName?: string;
  /** How many times to play (-1 = forever). */
  repeatCount?: number;
  onComplete?: () => void;
} & ComponentProps<"div">;

export function DotLoader({
  frames,
  isPlaying = true,
  duration = 100,
  dotClassName,
  className,
  repeatCount = -1,
  onComplete,
  ...props
}: DotLoaderProps) {
  const gridRef = useRef<HTMLDivElement>(null);
  const currentIndex = useRef(0);
  const repeats = useRef(0);
  const interval = useRef<ReturnType<typeof setInterval> | null>(null);

  // Light up the dots that are in this frame, darken the rest.
  const applyFrame = useCallback(
    (dots: Element[], frameIndex: number) => {
      const frame = frames[frameIndex];
      if (!frame) return;
      dots.forEach((dot, index) => dot.classList.toggle("active", frame.includes(index)));
    },
    [frames],
  );

  // Start over when a new animation is given.
  useEffect(() => {
    currentIndex.current = 0;
    repeats.current = 0;
  }, [frames]);

  useEffect(() => {
    const stop = () => {
      if (interval.current !== null) {
        clearInterval(interval.current);
        interval.current = null;
      }
    };
    if (!isPlaying || frames.length === 0) return stop;

    if (currentIndex.current >= frames.length) currentIndex.current = 0;
    const dots = Array.from(gridRef.current?.children ?? []);

    interval.current = setInterval(() => {
      applyFrame(dots, currentIndex.current);
      if (currentIndex.current + 1 >= frames.length) {
        repeats.current += 1;
        if (repeatCount !== -1 && repeats.current >= repeatCount) {
          stop();
          onComplete?.();
          return;
        }
      }
      currentIndex.current = (currentIndex.current + 1) % frames.length;
    }, duration);

    return stop;
  }, [frames, isPlaying, applyFrame, duration, repeatCount, onComplete]);

  return (
    <div {...props} ref={gridRef} className={cn("grid w-fit grid-cols-7 gap-0.5", className)}>
      {Array.from({ length: 49 }).map((_, i) => (
        <div
          key={i}
          className={cn(
            "h-1.5 w-1.5 rounded-[2px] bg-current opacity-25 transition-opacity duration-150 [&.active]:opacity-100",
            dotClassName,
          )}
        />
      ))}
    </div>
  );
}
