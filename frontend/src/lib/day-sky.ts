// One smooth gradient for the page, blended from the local time.
// Night stays blue-black, midday is a clearer blue, dawn and sunset warm up.
// Every color stays dark enough for the white titles.

type RGB = { r: number; g: number; b: number };

export type Sky = {
  top: string;
  mid: string;
  bottom: string;
  angle: number;
};

type Stop = {
  hour: number;
  top: RGB;
  mid: RGB;
  bottom: RGB;
  angle: number;
};

const color = (r: number, g: number, b: number): RGB => ({ r, g, b });

const stops: Stop[] = [
  { hour: 0, top: color(8, 10, 16), mid: color(12, 16, 24), bottom: color(16, 22, 32), angle: 180 },
  { hour: 5.5, top: color(22, 20, 36), mid: color(62, 36, 40), bottom: color(112, 58, 36), angle: 155 },
  { hour: 8.5, top: color(16, 28, 42), mid: color(22, 48, 66), bottom: color(28, 72, 92), angle: 168 },
  { hour: 12.5, top: color(14, 36, 56), mid: color(20, 58, 82), bottom: color(28, 78, 104), angle: 180 },
  { hour: 16, top: color(22, 32, 36), mid: color(48, 44, 32), bottom: color(86, 62, 36), angle: 192 },
  { hour: 18.75, top: color(32, 20, 28), mid: color(92, 42, 32), bottom: color(140, 68, 36), angle: 205 },
  { hour: 21, top: color(14, 14, 26), mid: color(22, 20, 38), bottom: color(32, 26, 52), angle: 188 },
  { hour: 24, top: color(8, 10, 16), mid: color(12, 16, 24), bottom: color(16, 22, 32), angle: 180 },
];

function mix(a: RGB, b: RGB, t: number): RGB {
  return {
    r: a.r + (b.r - a.r) * t,
    g: a.g + (b.g - a.g) * t,
    b: a.b + (b.b - a.b) * t,
  };
}

function css(c: RGB): string {
  return `rgb(${Math.round(c.r)} ${Math.round(c.g)} ${Math.round(c.b)})`;
}

export function skyAt(date: Date): Sky {
  const hour = date.getHours() + date.getMinutes() / 60 + date.getSeconds() / 3600;
  let index = 0;
  for (let i = 0; i < stops.length - 1; i += 1) {
    if (hour >= stops[i].hour) index = i;
  }
  const from = stops[index];
  const to = stops[index + 1] ?? stops[0];
  const span = to.hour - from.hour || 1;
  const raw = Math.min(1, Math.max(0, (hour - from.hour) / span));
  const t = raw * raw * (3 - 2 * raw);

  return {
    top: css(mix(from.top, to.top, t)),
    mid: css(mix(from.mid, to.mid, t)),
    bottom: css(mix(from.bottom, to.bottom, t)),
    angle: from.angle + (to.angle - from.angle) * t,
  };
}
