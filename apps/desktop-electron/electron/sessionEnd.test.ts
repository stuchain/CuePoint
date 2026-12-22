import { readFileSync } from "node:fs";
import path from "node:path";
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

  it("leaves the marker when a restore is under way, so the next start checks the library (L2 review)", () => {
    const release = vi.fn();
    createSessionEnd({
      stopEngine: () => undefined,
      stopPlayer: () => undefined,
      flushStorage: () => undefined,
      releaseMarker: release,
      isRestoring: () => true,
    })();
    expect(release).not.toHaveBeenCalled();
    const main = readFileSync(path.join(__dirname, "main.ts"), "utf8");
    expect(main.slice(main.indexOf("const endSession"))).toMatch(/isRestoring: \(\) => backups\.isRestoring\(\)/);
  });
});
