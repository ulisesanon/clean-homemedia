import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

// Combines CSS class names, dropping empty ones and resolving Tailwind
// conflicts (e.g. "p-2" then "p-4" keeps only "p-4"). Standard shadcn helper.
export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

// Turns 125.4 seconds into "2:05", or 3725 into "1:02:05".
export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return "--:--";
  const total = Math.max(0, Math.round(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}

// A friendly name for a picture size: 1920x1080 -> "1080p", 3840x2160 -> "4K".
export function resolutionLabel(width: number | null, height: number | null): string {
  if (!width || !height) return "Unknown size";
  if (width >= 3800 || height >= 2100) return "4K";
  if (height >= 1000 || width >= 1900) return "1080p";
  if (height >= 700 || width >= 1260) return "720p";
  if (height >= 470) return "480p";
  return `${width}×${height}`;
}
