"use client";

// The info bar along the bottom of a playing video, like a TV's: a small
// picture on the left (poster, or the channel's logo and number), then "Now",
// a large title, one line of details and a short description, over a dark
// fade so it reads on any picture.
//
// When it shows (useInfoBar): when a video or channel opens (it stays a few
// seconds after playback starts, then fades), and whenever you pause. Pressing
// play hides it. It never takes clicks or focus: the video's own controls,
// Skip intro and Next episode stay usable underneath and beside it, with the
// mouse, the keyboard or a remote.

import { type ReactNode, type RefObject, useEffect, useState } from "react";
import { SafeImage } from "@/components/SafeImage";
import { cn } from "@/lib/utils";

// How long the bar stays after a video starts playing by itself.
export const INFO_BAR_OPEN_MS = 5000;

/**
 * Whether the info bar is showing for the video in `videoRef`. `key` names
 * what is playing (a video or channel id): a new key shows the bar again.
 */
export function useInfoBar(videoRef: RefObject<HTMLVideoElement | null>, key: string | number): boolean {
  // Stored with the key it belongs to (updated while rendering, the React
  // way to reset state when a prop changes, not inside an effect).
  const [state, setState] = useState<{ key: string | number; visible: boolean }>({ key, visible: true });
  // A new video or channel: start shown, and remember that (so going back to
  // an earlier one doesn't bring back its old "hidden").
  if (state.key !== key) setState({ key, visible: true });

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    const set = (visible: boolean) => setState({ key, visible });
    let opening = true; // still in the first few seconds after opening
    let timer: number | undefined;
    const onPlaying = () => {
      if (!opening || timer !== undefined) return;
      timer = window.setTimeout(() => {
        opening = false;
        if (!video.paused) set(false);
      }, INFO_BAR_OPEN_MS);
    };
    // Play hides it, except the very first start: then it stays a few seconds.
    const onPlay = () => {
      if (!opening || timer !== undefined) set(false);
    };
    // At the end, Next episode takes the space instead.
    const onPause = () => {
      if (!video.ended) set(true);
    };
    const onEnded = () => set(false);
    video.addEventListener("playing", onPlaying);
    video.addEventListener("play", onPlay);
    video.addEventListener("pause", onPause);
    video.addEventListener("ended", onEnded);
    return () => {
      window.clearTimeout(timer);
      video.removeEventListener("playing", onPlaying);
      video.removeEventListener("play", onPlay);
      video.removeEventListener("pause", onPause);
      video.removeEventListener("ended", onEnded);
    };
  }, [videoRef, key]);

  return state.key === key ? state.visible : true;
}

type Props = {
  visible: boolean;
  /** Left column: a poster, or a channel logo. */
  picture?: string | null;
  /** Under the picture, e.g. "26 AMC". */
  pictureLabel?: string | null;
  /** Small word above the title. */
  label?: string;
  title: string;
  /** One line of details, e.g. "S1 E5 · Pilot" or "2023 · PG-13 · 1:52:00". */
  details?: ReactNode;
  description?: string | null;
  testId?: string;
};

export function InfoBar({ visible, picture, pictureLabel, label = "Now", title, details, description, testId = "info-bar" }: Props) {
  return (
    <div
      data-testid={testId}
      data-visible={visible}
      // Shown text only: nothing in it can be clicked or focused.
      aria-hidden={!visible}
      className={cn(
        "pointer-events-none absolute inset-x-0 bottom-0 z-10 bg-gradient-to-t from-black/90 via-black/60 to-transparent",
        // Bottom space keeps the browser's own controls clear.
        "px-5 pt-16 pb-14 sm:px-10 sm:pt-24 sm:pb-16",
        "motion-safe:transition-opacity motion-safe:duration-500",
        visible ? "opacity-100" : "opacity-0",
      )}
    >
      <div className="flex items-end gap-5 sm:gap-8">
        {(picture || pictureLabel) && (
          <div className="hidden w-24 shrink-0 flex-col items-start gap-2 sm:flex">
            <SafeImage key={picture ?? ""} src={picture ?? null} className="max-h-16 max-w-24 rounded-md object-contain" />
            {pictureLabel && <span className="text-sm font-semibold text-white/80">{pictureLabel}</span>}
          </div>
        )}
        <div className="min-w-0 max-w-3xl">
          <p className="text-xs font-semibold tracking-widest text-white/70 uppercase">{label}</p>
          <p
            className="truncate text-2xl leading-tight font-extrabold text-white sm:text-4xl"
            style={{ fontFamily: 'var(--font-display), "Syne", sans-serif', textShadow: "0 0 28px rgb(77 163 255 / 0.35)" }}
          >
            {title}
          </p>
          {details && <p className="mt-1 truncate text-sm font-medium text-white/80">{details}</p>}
          {description && <p className="mt-1 line-clamp-2 text-sm text-white/70 sm:text-base">{description}</p>}
        </div>
      </div>
    </div>
  );
}
