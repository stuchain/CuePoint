import { EventEmitter } from "node:events";
import { PassThrough } from "node:stream";
import { afterEach, describe, expect, it, vi } from "vitest";

/**
 * M2: `killChild()` arms a 2 s force-kill timer and never clears it. When the
 * engine exits at once (the normal case), the timer still fires 2 s later and runs
 * `stopProcessTree(proc, { force: true })` on a PID that no longer belongs to the
 * engine: on Windows that is `taskkill /T /F /PID <old pid>`, which kills whatever
 * process has been given that PID since, with its whole tree.
 */

class FakeChild extends EventEmitter {
  readonly stdout = new PassThrough();
  readonly stderr = new PassThrough();
  exited = false;
  constructor(readonly pid: number) {
    super();
  }
  kill(): boolean {
    this.finish();
    return true;
  }
  finish(): void {
    if (this.exited) return;
    this.exited = true;
    queueMicrotask(() => {
      this.emit("exit", 0, null);
      this.emit("close", 0, null);
    });
  }
}

const spawned: FakeChild[] = [];
vi.mock("node:child_process", async (importOriginal) => ({
  ...(await importOriginal<typeof import("node:child_process")>()),
  spawn: vi.fn(() => {
    const child = new FakeChild(4000 + spawned.length);
    spawned.push(child);
    return child;
  }),
}));

const stops: Array<{ pid: number; force: boolean; exitedAlready: boolean }> = [];
vi.mock("./processTree", () => ({
  stopProcessTree: (proc: FakeChild, options?: { force?: boolean }) => {
    stops.push({ pid: proc.pid, force: options?.force === true, exitedAlready: proc.exited });
    proc.finish();
  },
}));

vi.mock("./engineLaunch", () => ({
  shouldUseBundledEngine: () => false,
  getBundledEnginePath: () => "/nonexistent",
}));

import { EngineSupervisor } from "./engineSupervisor";

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("killChild: the force-kill fallback after a clean exit", () => {
  it("does not force-kill a PID whose process already exited", async () => {
    vi.useFakeTimers();
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({ ok: true, json: async () => ({ version: "fake" }), body: null })),
    );
    const sup = new EngineSupervisor({ healthTimeoutMs: 1000 });
    const started = sup.start();
    await vi.advanceTimersByTimeAsync(1000);
    await started;
    expect(spawned).toHaveLength(1);

    const stopped = sup.stop();
    await vi.advanceTimersByTimeAsync(0);
    await stopped; // the engine exited at once
    expect(spawned[0]!.exited).toBe(true);

    await vi.advanceTimersByTimeAsync(2500);
    const lateForceKills = stops.filter((s) => s.force && s.exitedAlready);
    expect(lateForceKills).toEqual([]);
  });
});


describe("the start deadline and a jumping wall clock (L3)", () => {
  it("keeps waiting for a slow engine after the wall clock leaps over a sleep", async () => {
    vi.useFakeTimers();
    spawned.length = 0;
    let answer = false;
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        if (!answer) throw Object.assign(new Error("refused"), { cause: { code: "ECONNREFUSED" } });
        return { ok: true, json: async () => ({ version: "fake" }), body: null };
      }),
    );
    const sup = new EngineSupervisor({ healthTimeoutMs: 1000, slowStartTotalMs: 10_000 });
    const started = sup.start();
    await vi.advanceTimersByTimeAsync(500);
    // The computer sleeps for ten minutes: only the wall clock moves.
    vi.setSystemTime(Date.now() + 10 * 60_000);
    await vi.advanceTimersByTimeAsync(2000);
    answer = true;
    await vi.advanceTimersByTimeAsync(2000);
    await started;
    expect(spawned).toHaveLength(1);
    expect(sup.getStatus().connected).toBe(true);
    await sup.stop();
  });
});
