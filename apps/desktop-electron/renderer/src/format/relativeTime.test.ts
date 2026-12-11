/** "3 days ago": how long ago something was, in the app's plain words. */
import { describe, expect, it } from "vitest";

import { formatAgo } from "./relativeTime";

const NOW = new Date("2026-10-15T12:00:00Z");
const ago = (ms: number) => new Date(NOW.getTime() - ms).toISOString();
const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

describe("formatAgo", () => {
  it("says just now under a minute", () => {
    expect(formatAgo(ago(20_000), { now: NOW })).toBe("just now");
  });

  it("counts minutes, hours and days, singular and plural", () => {
    expect(formatAgo(ago(MINUTE), { now: NOW })).toBe("1 minute ago");
    expect(formatAgo(ago(5 * MINUTE), { now: NOW })).toBe("5 minutes ago");
    expect(formatAgo(ago(HOUR), { now: NOW })).toBe("1 hour ago");
    expect(formatAgo(ago(3 * HOUR), { now: NOW })).toBe("3 hours ago");
    expect(formatAgo(ago(DAY), { now: NOW })).toBe("1 day ago");
    expect(formatAgo(ago(3 * DAY), { now: NOW })).toBe("3 days ago");
  });

  it("falls back to the date after a month", () => {
    expect(formatAgo(ago(60 * DAY), { now: NOW, locale: "en-US" })).toBe("Aug 16");
  });

  it("treats a moment in the future as just now", () => {
    expect(formatAgo(new Date(NOW.getTime() + HOUR).toISOString(), { now: NOW })).toBe("just now");
  });

  it("is empty for something that is not a date", () => {
    expect(formatAgo(null, { now: NOW })).toBe("");
    expect(formatAgo("soon", { now: NOW })).toBe("");
  });
});
