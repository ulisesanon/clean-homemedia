import type { NextConfig } from "next";

// Next.js settings.
const nextConfig: NextConfig = {
  // The development server only serves its live-reload files to pages opened
  // at "localhost" unless other names are allowed (PUBLIC_HOSTNAMES in .env).
  allowedDevOrigins: (process.env.PUBLIC_HOSTNAMES ?? "")
    .split(",")
    .map((name) => name.trim())
    .filter(Boolean),
  // Security headers on every page:
  //  - frame-ancestors 'none' / X-Frame-Options DENY: no other website may
  //    show this page inside a frame. Otherwise a hostile page could lay
  //    invisible buttons over it and trick you into clicking "Request title" or
  //    controls you can't see ("clickjacking").
  //  - nosniff: the browser must use the file types the server states.
  // (A full Content-Security-Policy isn't set: Next.js's development mode
  // needs inline scripts, so it would have to be loosened anyway.)
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "Content-Security-Policy", value: "frame-ancestors 'none'" },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "X-Content-Type-Options", value: "nosniff" },
        ],
      },
    ];
  },
};

export default nextConfig;
