"use client";

// A picture (usually from TMDB) that simply disappears if it can't be loaded,
// instead of showing the browser's broken-image icon.

import { useState } from "react";

export function SafeImage({ src, className }: { src: string | null; className?: string }) {
  const [broken, setBroken] = useState(false);
  if (!src || broken) return null;
  // eslint-disable-next-line @next/next/no-img-element
  return <img src={src} alt="" loading="lazy" referrerPolicy="no-referrer" onError={() => setBroken(true)} className={className} />;
}
