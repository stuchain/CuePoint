import { EventEmitter } from "node:events";
import { readFileSync } from "node:fs";
import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";

import { EngineSupervisor } from "./engineSupervisor";

/**
 * L3 review: on Windows `performance.now()` may count through sleep, so a start the computer slept
 * over would be given up at once. The wait starts again when the computer wakes.
 */
afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

interface Internals {
  port: number;
  child: object;
  pollHealth(timeoutMs: number, delayMs: number): Promise<boolean>;
}

function starting() {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "performance"] });
  let answering = false;
  vi.stubGlobal("fetch", async () => {
    if (!answering) throw new Error("refused");
    return { ok: true, json: async () => ({ version: "1" }) };
  });
  const supervisor = new EngineSupervisor();
  const inner = supervisor as never as Internals;
  inner.port = 51234;
  inner.child = {};
  const monitor = new EventEmitter();
  supervisor.watchPower(monitor);
  let result: boolean | null = null;
  void inner.pollHealth(10_000, 250).then((ok) => {
    result = ok;
  });
  return { monitor, result: () => result, answer: () => (answering = true) };
}

/** The steady clock leaps as it may over a sleep on Windows. */
function sleepFor(ms: number): void {
  const real = performance.now.bind(performance);
  vi.spyOn(performance, "now").mockImplementation(() => real() + ms);
}

describe("a start the computer slept through (L3 review)", () => {
  it("waits the whole budget again after waking", async () => {
    const t = starting();
    await vi.advanceTimersByTimeAsync(5_000);
    sleepFor(60_000);
    t.monitor.emit("resume");
    await vi.advanceTimersByTimeAsync(8_000);
    expect(t.result()).toBeNull();
    t.answer();
    await vi.advanceTimersByTimeAsync(1_000);
    expect(t.result()).toBe(true);
  });

  it("still does so when the wake is told just after the wait saw its time was up", async () => {
    const t = starting();
    await vi.advanceTimersByTimeAsync(5_000);
    sleepFor(60_000);
    await vi.advanceTimersByTimeAsync(300);
    t.monitor.emit("resume");
    await vi.advanceTimersByTimeAsync(3_000);
    expect(t.result()).toBeNull();
  });

  it("gives up as before without a sleep", async () => {
    const t = starting();
    await vi.advanceTimersByTimeAsync(13_000);
    expect(t.result()).toBe(false);
  });

  it("main tells the supervisor about wakes", () => {
    const main = readFileSync(path.join(__dirname, "main.ts"), "utf8");
    expect(main).toContain("engine.watchPower(powerMonitor)");
  });
});
