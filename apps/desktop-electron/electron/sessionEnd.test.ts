import { describe, expect, it, vi } from "vitest";

import { createSessionEnd } from "./sessionEnd";

describe("Windows ending the session (L2)", () => {
  it("stops the engine and player, flushes storage, then releases the marker", () => {
    const order: string[] = [];
    const end = createSessionEnd({
      stopEngine: () => order.push("engine"),
      stopPlayer: () => order.push("player"),
      flushStorage: () => order.push("flush"),
      releaseMarker: () => order.push("marker"),
    });
    end();
    expect(order).toEqual(["engine", "player", "flush", "marker"]);
  });

  it("still releases the marker when a step throws or rejects, and runs only once", async () => {
    const release = vi.fn();
    const end = createSessionEnd({
      stopEngine: () => {
        throw new Error("taskkill missing");
      },
      stopPlayer: () => Promise.reject(new Error("later")),
      flushStorage: () => undefined,
      releaseMarker: release,
    });
    end();
    end();
    await Promise.resolve();
    expect(release).toHaveBeenCalledTimes(1);
  });
});
