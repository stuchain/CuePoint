import { describe, expect, it } from "vitest";

import { singleFlight } from "./singleFlight";

describe("singleFlight (Y4: Reload pressed twice)", () => {
  it("ignores a call while one is running, and accepts the next after it ends", async () => {
    let runs = 0;
    let release: () => void = () => undefined;
    const reload = singleFlight(async () => {
      runs += 1;
      await new Promise<void>((resolve) => (release = resolve));
      return true;
    }, false);
    const first = reload();
    expect(await reload()).toBe(false);
    release();
    expect(await first).toBe(true);
    const third = reload();
    release();
    await third;
    expect(runs).toBe(2);
  });

  it("lets a call through again after the action throws", async () => {
    const reload = singleFlight(async () => {
      throw new Error("no window");
    }, false);
    await expect(reload()).rejects.toThrow();
    await expect(reload()).rejects.toThrow();
  });
});
