import type { Metadata } from "next";
import type { ReactNode } from "react";

// The outer frame shared by every page: sets the browser tab title and
// basic page styling. Each page's content is placed where {children} is.
export const metadata: Metadata = {
  title: "Media Server",
  description: "Self-hosted media server",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body
        style={{
          margin: 0,
          fontFamily: "system-ui, -apple-system, sans-serif",
          background: "#111",
          color: "#eee",
        }}
      >
        {children}
      </body>
    </html>
  );
}
