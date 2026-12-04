// The living-room light follows the local clock.
// Day is bright, dusk covers dawn and evening, and night is the dark room.
// The same cutoffs are in phaseBootScript so the first paint matches.

export type DayPhase = "day" | "dusk" | "night";

const DAWN = 5.5;
const DAY = 7.5;
const EVENING = 17;
const NIGHT = 20.5;

export function phaseAt(date: Date): DayPhase {
  const hour = date.getHours() + date.getMinutes() / 60;
  if (hour >= DAY && hour < EVENING) return "day";
  if ((hour >= DAWN && hour < DAY) || (hour >= EVENING && hour < NIGHT)) return "dusk";
  return "night";
}

export function phaseColorScheme(phase: DayPhase): "light" | "dark" {
  return phase === "day" ? "light" : "dark";
}

// Runs before the page paints so a daytime visit does not flash the night theme.
export const phaseBootScript = `(function(){try{var d=new Date();var h=d.getHours()+d.getMinutes()/60;var p=(h>=${DAY}&&h<${EVENING})?"day":((h>=${DAWN}&&h<${DAY})||(h>=${EVENING}&&h<${NIGHT}))?"dusk":"night";var root=document.documentElement;root.dataset.dayphase=p;root.style.colorScheme=p==="day"?"light":"dark";}catch(e){}})();`;
