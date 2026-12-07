// Cinematic boot sting for the Fluker splash (deep-note style, synthesized —
// not a recording of any trademarked logo sound).

const TARGETS = [73.42, 110.0, 146.83, 185.0, 220.0, 293.66]; // D2 … D4-ish chord
const VOICES = 28;
const DURATION = 4.6;

function preferSilent(): boolean {
  if (typeof window === "undefined") return true;
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** Play the splash sting once. Returns a stop function. No-ops if muted by preference or autoplay blocks. */
export function playFlukerBootSting(): () => void {
  if (preferSilent()) return () => {};

  let ctx: AudioContext | null = null;
  let stopped = false;

  const stop = () => {
    if (stopped) return;
    stopped = true;
    try {
      void ctx?.close();
    } catch {
      // already closed
    }
    ctx = null;
  };

  const run = async () => {
    try {
      const AC = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      ctx = new AC();
      if (ctx.state === "suspended") await ctx.resume();
      if (stopped || !ctx) return;

      const now = ctx.currentTime;
      const master = ctx.createGain();
      master.gain.setValueAtTime(0.0001, now);
      master.gain.exponentialRampToValueAtTime(0.55, now + 0.9);
      master.gain.setValueAtTime(0.55, now + DURATION - 1.1);
      master.gain.exponentialRampToValueAtTime(0.0001, now + DURATION);
      master.connect(ctx.destination);

      const filter = ctx.createBiquadFilter();
      filter.type = "lowpass";
      filter.Q.value = 0.7;
      filter.frequency.setValueAtTime(180, now);
      filter.frequency.exponentialRampToValueAtTime(4200, now + 2.8);
      filter.frequency.exponentialRampToValueAtTime(1800, now + DURATION);
      filter.connect(master);

      // Soft sub rumble under the chord.
      const sub = ctx.createOscillator();
      sub.type = "sine";
      sub.frequency.setValueAtTime(36, now);
      sub.frequency.exponentialRampToValueAtTime(55, now + 2.2);
      const subGain = ctx.createGain();
      subGain.gain.setValueAtTime(0.0001, now);
      subGain.gain.exponentialRampToValueAtTime(0.35, now + 1.2);
      subGain.gain.exponentialRampToValueAtTime(0.0001, now + DURATION);
      sub.connect(subGain);
      subGain.connect(filter);
      sub.start(now);
      sub.stop(now + DURATION + 0.05);

      for (let i = 0; i < VOICES; i++) {
        const osc = ctx.createOscillator();
        osc.type = i % 3 === 0 ? "sawtooth" : i % 3 === 1 ? "triangle" : "sine";
        // Start scattered and dissonant, then converge on the chord.
        const startHz = 40 + Math.random() * 520 + (i % 7) * 18;
        const target = TARGETS[i % TARGETS.length] * (i % 5 === 0 ? 0.5 : 1);
        osc.frequency.setValueAtTime(startHz, now);
        osc.frequency.exponentialRampToValueAtTime(Math.max(30, target), now + 2.4 + (i % 5) * 0.08);

        const g = ctx.createGain();
        const peak = 0.045 + (i % 4) * 0.008;
        g.gain.setValueAtTime(0.0001, now);
        g.gain.exponentialRampToValueAtTime(peak, now + 0.35 + Math.random() * 0.5);
        g.gain.setValueAtTime(peak, now + DURATION - 0.9);
        g.gain.exponentialRampToValueAtTime(0.0001, now + DURATION);

        osc.connect(g);
        g.connect(filter);
        osc.start(now);
        osc.stop(now + DURATION + 0.05);
      }

      window.setTimeout(stop, (DURATION + 0.2) * 1000);
    } catch {
      stop();
    }
  };

  void run();

  // If the browser blocked autoplay, resume on tap/key. Don't use { once: true }:
  // a tap before AudioContext exists would burn the only chance.
  const unlock = () => {
    if (stopped || !ctx) return;
    void ctx.resume();
    window.removeEventListener("pointerdown", unlock);
    window.removeEventListener("keydown", unlock);
  };
  window.addEventListener("pointerdown", unlock);
  window.addEventListener("keydown", unlock);

  return () => {
    window.removeEventListener("pointerdown", unlock);
    window.removeEventListener("keydown", unlock);
    stop();
  };
}
