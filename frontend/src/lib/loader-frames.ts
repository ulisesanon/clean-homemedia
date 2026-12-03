// The animation for the DotLoader: a short bright "comet" that circles the
// edge of the 7×7 grid while the center dot pulses.

// The outer ring of the grid, in clockwise order (dot numbers 0–48).
const RING = [
  0, 1, 2, 3, 4, 5, 6, // top row, left to right
  13, 20, 27, 34, 41, 48, // right column, downward
  47, 46, 45, 44, 43, 42, // bottom row, right to left
  35, 28, 21, 14, 7, // left column, upward
];
const CENTER = 24;
const TAIL_LENGTH = 5;

export const orbitFrames: number[][] = RING.map((_, step) => {
  const lit = Array.from({ length: TAIL_LENGTH }, (_, t) => RING[(step - t + RING.length) % RING.length]);
  return step % 6 < 3 ? [...lit, CENTER] : lit;
});
