// The living-room light follows the local clock.
// Day is bright, dusk covers dawn and evening, and night is the dark room.
// The same cutoffs are in phaseBootScript so the first paint matches.

export type DayPhase = "day" | "dusk" | "night";

const DAWN = 5.5;
const DAY = 7.5;
const EVENING = 17;
const NIGHT = 20.5;

export function hourOfDay(date: Date): number {
  return date.getHours() + date.getMinutes() / 60 + date.getSeconds() / 3600;
}

export function phaseAt(date: Date): DayPhase {
  const hour = hourOfDay(date);
  if (hour >= DAY && hour < EVENING) return "day";
  if ((hour >= DAWN && hour < DAY) || (hour >= EVENING && hour < NIGHT)) return "dusk";
  return "night";
}

export function phaseColorScheme(phase: DayPhase): "light" | "dark" {
  return phase === "day" ? "light" : "dark";
}

/** Where the soft highlight sits: 0 left → 1 right, tracking the sun across the day. */
export function skyHighlight(date: Date): { x: number; y: number } {
  const hour = hourOfDay(date);
  // Map 5.5 → 20.5 onto a daytime arc; outside that, park the glow low/dim.
  const start = DAWN;
  const end = NIGHT;
  const t = Math.min(1, Math.max(0, (hour - start) / (end - start)));
  const x = 0.12 + t * 0.76;
  const y = 0.18 + Math.sin(Math.PI * t) * 0.22;
  return { x, y };
}

// Runs before the page paints so a daytime visit does not flash the night theme.
export const phaseBootScript = `(function(){try{var d=new Date();var h=d.getHours()+d.getMinutes()/60;var p=(h>=${DAY}&&h<${EVENING})?"day":((h>=${DAWN}&&h<${DAY})||(h>=${EVENING}&&h<${NIGHT}))?"dusk":"night";var root=document.documentElement;root.dataset.dayphase=p;root.style.colorScheme=p==="day"?"light":"dark";}catch(e){}})();`;
