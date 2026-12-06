"use client";

// Boot splash: big Fluker wordmark, soft light sweep — then the app opens.

type Props = {
  /** Shown under the logo while we wait on the backend. */
  status?: string;
};

export function SplashScreen({ status = "Loading…" }: Props) {
  return (
    <main className="fluker-splash" aria-busy="true" aria-label="Fluker is loading">
      <div className="fluker-splash__glow fluker-splash__glow--a" />
      <div className="fluker-splash__glow fluker-splash__glow--b" />
      <div className="fluker-splash__beam" />
      <div className="fluker-splash__mark">
        <p className="fluker-splash__word">Fluker</p>
        <p className="fluker-splash__tag">Your living room, streaming</p>
      </div>
      <p className="fluker-splash__status">{status}</p>
    </main>
  );
}
