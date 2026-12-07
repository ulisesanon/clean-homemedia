"use client";

// Boot splash: big Fluker wordmark, soft light sweep, cinematic sting — then the app opens.

import { VolumeX } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { playFlukerBootSting } from "@/lib/boot-sting";

type Props = {
  /** Shown under the logo while we wait on the backend. */
  status?: string;
};

export function SplashScreen({ status = "Loading…" }: Props) {
  const stopSound = useRef<() => void>(() => undefined);
  const [muted, setMuted] = useState(false);
  useEffect(() => {
    const stop = playFlukerBootSting();
    stopSound.current = stop;
    return stop;
  }, []);

  return (
    <main className="fluker-splash" aria-label="Fluker is loading">
      <div className="fluker-splash__glow fluker-splash__glow--a" />
      <div className="fluker-splash__glow fluker-splash__glow--b" />
      <div className="fluker-splash__beam" />
      <div className="fluker-splash__mark" aria-busy="true">
        <p className="fluker-splash__word">Fluker</p>
        <p className="fluker-splash__tag">Your living room, streaming</p>
      </div>
      <div className="fluker-splash__footer">
        {/* A live region outside the busy part, so "Can't reach the server" is read out (CodeRabbit). */}
        <p className="fluker-splash__status" role="status">
          {status}
        </p>
        <p className="fluker-splash__credit">Powered by FlukerNet</p>
        {/* The startup sound lasts over 3 seconds, so it can be stopped (WCAG 1.4.2). */}
        {!muted && (
          <button
            type="button"
            onClick={() => {
              stopSound.current();
              setMuted(true);
            }}
            className="mt-3 inline-flex items-center gap-1.5 rounded-full bg-white/10 px-3 py-1 text-xs text-white/80 ring-1 ring-white/20 hover:bg-white/20"
          >
            <VolumeX size={14} aria-hidden="true" /> Stop sound
          </button>
        )}
      </div>
    </main>
  );
}
