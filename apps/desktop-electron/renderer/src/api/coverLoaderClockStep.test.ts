import { afterEach, describe, expect, it, vi } from "vitest";

import { createCoverLoader } from "./coverLoader";

/**
 * the cover pacing (`minIntervalMs`, used by `entityCovers` for Discover's
 * artist/label pictures) computes its wait from the wall clock. A clock stepped back an hour after
 * a request makes the next wait about an hour, so every later cover sits unrequested.
 */
afterEach(() => vi.useRealTimers());

describe("cover pacing after the wall clock steps back", () => {
  it("still sends the next cover within a second", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date", "performance"] });
    const loader = createCoverLoader({ minIntervalMs: 120, release: () => undefined });
    const sent: string[] = [];
    const fetchFor = (key: string) => () => {
      sent.push(key);
      return Promise.resolve(`blob:${key}`);
    };
    loader.request("a", fetchFor("a"), () => undefined);
    await vi.advanceTimersByTimeAsync(10);
    expect(sent).toEqual(["a"]);

    vi.setSystemTime(Date.now() - 60 * 60 * 1000);
    loader.request("b", fetchFor("b"), () => undefined);
    await vi.advanceTimersByTimeAsync(1000);
    expect(sent).toEqual(["a", "b"]);
  });
});
