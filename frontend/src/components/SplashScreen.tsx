"use client";

// Boot splash: big Fluker wordmark, soft light sweep, cinematic sting — then the app opens.

import { useEffect } from "react";
import { playFlukerBootSting } from "@/lib/boot-sting";

type Props = {
  /** Shown under the logo while we wait on the backend. */
  status?: string;
};

export function SplashScreen({ status = "Loading…" }: Props) {
  useEffect(() => playFlukerBootSting(), []);

  return (
    <main className="fluker-splash" aria-busy="true" aria-label="Fluker is loading">
      <div className="fluker-splash__glow fluker-splash__glow--a" />
      <div className="fluker-splash__glow fluker-splash__glow--b" />
      <div className="fluker-splash__beam" />
      <div className="fluker-splash__mark">
        <p className="fluker-splash__word">Fluker</p>
        <p className="fluker-splash__tag">Your living room, streaming</p>
      </div>
      <div className="fluker-splash__footer">
        <p className="fluker-splash__status">{status}</p>
        <p className="fluker-splash__credit">Powered by FlukerNet</p>
      </div>
    </main>
  );
}
