import { describe, expect, it, vi, afterEach } from "vitest";

import {
  GPU_CRASH_LIMIT,
  createGpuCrashWatch,
  startsWithoutAcceleration,
  createSoftwareLaunchForget,
  GPU_FALLBACK_FORGET_MS,
} from "./gpuFallback";

describe("the graphics crash watch (ELECTRON-G)", () => {
  it("calls back once, at the second graphics crash", () => {
    const onLimit = vi.fn();
    const note = createGpuCrashWatch(onLimit);
    note({ type: "GPU", reason: "crashed" });
    expect(onLimit).not.toHaveBeenCalled();
    note({ type: "GPU", reason: "crashed" });
    expect(onLimit).toHaveBeenCalledTimes(1);
    for (let i = 0; i < 6; i += 1) note({ type: "GPU", reason: "crashed" });
    expect(onLimit).toHaveBeenCalledTimes(1);
    expect(GPU_CRASH_LIMIT).toBe(2);
  });

  it("counts a failed launch, but not a clean exit, a kill or another process", () => {
    const onLimit = vi.fn();
    const note = createGpuCrashWatch(onLimit);
    note({ type: "GPU", reason: "clean-exit" });
    note({ type: "GPU", reason: "killed" });
    note({ type: "Utility", reason: "crashed" });
    note({ type: "GPU", reason: "launch-failed" });
    expect(onLimit).not.toHaveBeenCalled();
    note({ type: "GPU", reason: "oom" });
    expect(onLimit).toHaveBeenCalledTimes(1);
  });

  it("starts without acceleration only on the version that crashed", () => {
    expect(startsWithoutAcceleration(null, "1.0.5")).toBe(false);
    expect(startsWithoutAcceleration("1.0.5", "1.0.5")).toBe(true);
    expect(startsWithoutAcceleration("1.0.5", "1.0.6")).toBe(false);
  });
});

describe("the graphics crash watch: planned restarts and late crashes (H1)", () => {
  it("ignores exit code 34 whatever the reason, so sleep or a driver update never counts", () => {
    const onLimit = vi.fn();
    const note = createGpuCrashWatch(onLimit);
    for (const reason of ["crashed", "abnormal-exit"]) {
      note({ type: "GPU", reason, exitCode: 34 });
      note({ type: "GPU", reason, exitCode: 34 });
    }
    expect(onLimit).not.toHaveBeenCalled();
  });

  it("counts only crashes in the first minute after the start", () => {
    const onLimit = vi.fn();
    let clock = 0;
    const note = createGpuCrashWatch(onLimit, 2, () => clock);
    note({ type: "GPU", reason: "crashed" });
    clock = 61_000;
    note({ type: "GPU", reason: "crashed" });
    note({ type: "GPU", reason: "crashed" });
    expect(onLimit).not.toHaveBeenCalled();
  });
});

describe("forgetting the fallback after a launch without acceleration (H1 review)", () => {
  afterEach(() => vi.useRealTimers());

  it("forgets once the launch has run long enough", () => {
    vi.useFakeTimers();
    const forget = vi.fn();
    createSoftwareLaunchForget(forget);
    vi.advanceTimersByTime(GPU_FALLBACK_FORGET_MS);
    expect(forget).toHaveBeenCalledTimes(1);
  });

  it("keeps it when the graphics process crashed during that launch", () => {
    vi.useFakeTimers();
    const forget = vi.fn();
    const noteChildGone = createSoftwareLaunchForget(forget);
    noteChildGone({ type: "GPU", reason: "crashed", exitCode: 1 });
    vi.advanceTimersByTime(GPU_FALLBACK_FORGET_MS * 2);
    expect(forget).not.toHaveBeenCalled();
  });

  it("is not stopped by another process or a clean exit", () => {
    vi.useFakeTimers();
    const forget = vi.fn();
    const noteChildGone = createSoftwareLaunchForget(forget);
    noteChildGone({ type: "Utility", reason: "crashed", exitCode: 1 });
    noteChildGone({ type: "GPU", reason: "clean-exit", exitCode: 0 });
    vi.advanceTimersByTime(GPU_FALLBACK_FORGET_MS);
    expect(forget).toHaveBeenCalledTimes(1);
  });
});
