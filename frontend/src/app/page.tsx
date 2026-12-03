"use client";

// The home page. For Slice 1 it only checks that the backend is reachable
// and shows what it reports. The catalog and player come in later steps.
//
// "use client" (above) means this code runs in your browser, so it calls the
// backend at the same address you would type yourself: http://localhost:8000.

import { useEffect, useState } from "react";

// Where the backend lives. Set in docker-compose.yml; defaults to port 8000.
const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

// The shape of the backend's /health answer.
type Health = {
  status: string;
  transcode_hw_accel: string;
  media_dir: string;
};

export default function HomePage() {
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Ask the backend "are you alive?" once, when the page opens.
  useEffect(() => {
    fetch(`${API_URL}/health`)
      .then((res) => {
        if (!res.ok) throw new Error(`Backend answered with HTTP ${res.status}`);
        return res.json() as Promise<Health>;
      })
      .then(setHealth)
      .catch((err: unknown) =>
        setError(err instanceof Error ? err.message : String(err)),
      );
  }, []);

  return (
    <main style={{ maxWidth: 640, margin: "0 auto", padding: "48px 16px" }}>
      <h1 style={{ marginTop: 0 }}>Media Server</h1>

      {!health && !error && <p>Checking backend at {API_URL}…</p>}

      {error && (
        <p data-testid="backend-status" style={{ color: "#ff6b6b" }}>
          Backend unreachable at {API_URL}: {error}
        </p>
      )}

      {health && (
        <dl style={{ display: "grid", gridTemplateColumns: "auto 1fr", gap: "8px 16px" }}>
          <dt>Backend</dt>
          <dd data-testid="backend-status" style={{ margin: 0, color: "#51cf66" }}>
            Reachable ({health.status})
          </dd>
          <dt>Hardware transcoding</dt>
          <dd style={{ margin: 0 }}>{health.transcode_hw_accel}</dd>
          <dt>Media folder</dt>
          <dd style={{ margin: 0 }}>{health.media_dir}</dd>
        </dl>
      )}
    </main>
  );
}
