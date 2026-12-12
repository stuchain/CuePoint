import { describe, expect, it, vi } from "vitest";

import { GPU_CRASH_LIMIT, createGpuCrashWatch, startsWithoutAcceleration } from "./gpuFallback";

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
