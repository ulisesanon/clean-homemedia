import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import { Syne } from "next/font/google";
import { DaySky } from "@/components/DaySky";
import { phaseBootScript } from "@/lib/day-sky";
import "./globals.css";

const syne = Syne({
  subsets: ["latin"],
  variable: "--font-display",
  weight: ["500", "600", "700", "800"],
});

// The outer frame shared by every page: sets the browser tab title and the
// site-wide styles (globals.css). Each page's content goes where {children} is.
//
// The manifest and icon make it installable on phones and tablets: in
// Safari use Share -> "Add to Home Screen", in Chrome "Install app". It then
// opens full-screen like an app.
export const metadata: Metadata = {
  title: "Fluker",
  description: "Your living room, streaming — movies, shows, and live TV",
  manifest: "/manifest.webmanifest",
  icons: { icon: "/icon.svg", apple: "/icon.svg" },
  appleWebApp: { capable: true, title: "Fluker", statusBarStyle: "black-translucent" },
};

export const viewport: Viewport = {
  themeColor: "#07080b",
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning className={syne.variable}>
      <body className="min-h-screen font-sans antialiased">
        <script dangerouslySetInnerHTML={{ __html: phaseBootScript }} />
        <DaySky />
        {children}
      </body>
    </html>
  );
}
