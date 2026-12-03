import type { Metadata } from "next";
import type { ReactNode } from "react";
import "./globals.css";

// The outer frame shared by every page: sets the browser tab title and the
// site-wide styles (globals.css). Each page's content goes where {children} is.
export const metadata: Metadata = {
  title: "Media Server",
  description: "Self-hosted media server",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen font-sans text-white antialiased">{children}</body>
    </html>
  );
}
