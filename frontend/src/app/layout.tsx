import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import { DaySky } from "@/components/DaySky";
import "./globals.css";

// The outer frame shared by every page: sets the browser tab title and the
// site-wide styles (globals.css). Each page's content goes where {children} is.
//
// The manifest and icon make it installable on phones and tablets: in
// Safari use Share -> "Add to Home Screen", in Chrome "Install app". It then
// opens full-screen like an app.
export const metadata: Metadata = {
  title: "Media Server",
  description: "Self-hosted media server",
  manifest: "/manifest.webmanifest",
  icons: { icon: "/icon.svg", apple: "/icon.svg" },
  appleWebApp: { capable: true, title: "Media", statusBarStyle: "black-translucent" },
};

export const viewport: Viewport = {
  themeColor: "#07080b",
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className="dark">
      <body className="min-h-screen font-sans text-white antialiased">
        <DaySky />
        {children}
      </body>
    </html>
  );
}
