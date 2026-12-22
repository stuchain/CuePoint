/**
 * Starting without graphics acceleration after the graphics process keeps crashing (ELECTRON-G).
 *
 * On a computer whose graphics driver cannot run Chromium's GPU process (a virtual machine with
 * only Windows' "Microsoft Basic Render Driver", a broken driver), that process crashes again and
 * again from the first seconds, and takes the page down with it. Two such crashes in one run are
 * remembered, with the app's version, and the next launch of that version starts with
 * `app.disableHardwareAcceleration()`, which has to be called before the app is ready. A newer
 * version tries the graphics card again, since an update or a new driver may have fixed it.
 *
 * Kept apart from `main.ts`, which cannot be imported without starting the app, so it can be tested.
 */

/** Graphics process crashes in one run before the next launch starts without acceleration. */
export const GPU_CRASH_LIMIT = 2;

/** What `child-process-gone` says about the process that ended. */
export interface ChildGoneDetails {
  type: string;
  reason: string;
  exitCode?: number;
}

/** Chromium ends its graphics process on purpose with this code after a device loss (sleep, a driver update, a remote desktop connect). */
export const GPU_EXIT_ON_CONTEXT_LOST = 34;

/** Only a crash this soon after the start counts: a driver that cannot run Chromium fails from the first seconds. */
export const GPU_CRASH_WINDOW_MS = 60_000;

/** A launch that ran this long without acceleration forgets the remembered fallback, so the next launch tries again. */
export const GPU_FALLBACK_FORGET_MS = 10 * 60_000;

/** A crash of the graphics process: not a clean exit, a kill or the planned restart (exit code 34). */
function isGpuCrash(details: ChildGoneDetails): boolean {
  if (details.type !== "GPU") return false;
  if (details.reason === "clean-exit" || details.reason === "killed") return false;
  return details.exitCode !== GPU_EXIT_ON_CONTEXT_LOST;
}

/**
 * For a launch without acceleration: calls `forget` once it has run `GPU_FALLBACK_FORGET_MS`, so
 * the next one tries the graphics card again, unless the graphics process crashed meanwhile. The
 * returned function is told of each child process that went.
 */
export function createSoftwareLaunchForget(forget: () => void): (details: ChildGoneDetails) => void {
  const timer: ReturnType<typeof setTimeout> = setTimeout(forget, GPU_FALLBACK_FORGET_MS);
  timer.unref?.();
  return (details) => {
    if (isGpuCrash(details)) clearTimeout(timer);
  };
}

/**
 * Counts the graphics process's crashes in this run and calls `onLimit` once, at the
 * `GPU_CRASH_LIMIT`th. A clean exit or a kill (the OS, a quit) is not a crash, nor is the
 * planned restart after a device loss (exit code 34, whatever reason the platform gives it),
 * nor a crash later than `windowMs` after the start (`now` is a clock that does not jump).
 */
export function createGpuCrashWatch(
  onLimit: () => void,
  limit = GPU_CRASH_LIMIT,
  now: () => number = () => performance.now(),
  windowMs = GPU_CRASH_WINDOW_MS,
): (details: ChildGoneDetails) => void {
  let crashes = 0;
  const startedAt = now();
  return (details) => {
    if (!isGpuCrash(details)) return;
    if (now() - startedAt > windowMs) return;
    crashes += 1;
    if (crashes === limit) onLimit();
  };
}

/** Whether this launch starts without acceleration: only the version that crashed does. */
export function startsWithoutAcceleration(rememberedFor: string | null, appVersion: string): boolean {
  return rememberedFor !== null && rememberedFor === appVersion;
}
