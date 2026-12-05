import { describe, expect, it } from "vitest";
import { cn, formatDuration, plainError, resolutionLabel } from "@/lib/utils";

describe("formatDuration", () => {
  it("shows minutes and seconds, and hours when needed", () => {
    expect(formatDuration(125.4)).toBe("2:05");
    expect(formatDuration(3725)).toBe("1:02:05");
    expect(formatDuration(0)).toBe("0:00");
    expect(formatDuration(59.6)).toBe("1:00");
  });
  it("shows --:-- when the length is unknown", () => {
    expect(formatDuration(null)).toBe("--:--");
    expect(formatDuration(undefined)).toBe("--:--");
    expect(formatDuration(Number.NaN)).toBe("--:--");
    expect(formatDuration(-5)).toBe("0:00");
  });
});

describe("plainError", () => {
  it("passes ordinary messages through and shortens long ones", () => {
    expect(plainError(new Error("The backend answered with HTTP 409"))).toBe("The backend answered with HTTP 409");
    expect(plainError("not an error")).toBe("Something went wrong.");
    expect(plainError(new Error("x".repeat(300)))).toHaveLength(278); // 277 characters plus "…";
  });
  it("never shows stack traces or secrets", () => {
    expect(plainError(new Error("Traceback (most recent call last) ..."))).toMatch(/server logs/);
    expect(plainError(new Error("bad api_key=abc"))).toBe("The server sent a response that couldn't be shown.");
    expect(plainError(new Error("token=abc"))).toBe("The server sent a response that couldn't be shown.");
  });
  it("is silent for a cancelled request", () => {
    const abort = new Error("aborted");
    abort.name = "AbortError";
    expect(plainError(abort)).toBe("");
  });
});

describe("resolutionLabel", () => {
  it("names common picture sizes", () => {
    expect(resolutionLabel(3840, 2160)).toBe("4K");
    expect(resolutionLabel(1920, 1080)).toBe("1080p");
    expect(resolutionLabel(1920, 800)).toBe("1080p"); // a wide film, letterboxed
    expect(resolutionLabel(1280, 720)).toBe("720p");
    expect(resolutionLabel(720, 480)).toBe("480p");
    expect(resolutionLabel(320, 240)).toBe("320×240");
    expect(resolutionLabel(null, 720)).toBe("Unknown size");
  });
});

describe("cn", () => {
  it("merges class names and resolves Tailwind conflicts", () => {
    expect(cn("p-2", undefined, false, "p-4")).toBe("p-4");
    expect(cn("text-sm", { hidden: true, flex: false })).toBe("text-sm hidden");
  });
});
