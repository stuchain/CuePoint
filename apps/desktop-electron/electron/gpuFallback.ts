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
}

/**
 * Counts the graphics process's crashes in this run and calls `onLimit` once, at the
 * `GPU_CRASH_LIMIT`th. A clean exit or a kill (the OS, a quit) is not a crash.
 */
export function createGpuCrashWatch(onLimit: () => void, limit = GPU_CRASH_LIMIT): (details: ChildGoneDetails) => void {
  let crashes = 0;
  return (details) => {
    if (details.type !== "GPU") return;
    if (details.reason === "clean-exit" || details.reason === "killed") return;
    crashes += 1;
    if (crashes === limit) onLimit();
  };
}

/** Whether this launch starts without acceleration: only the version that crashed does. */
export function startsWithoutAcceleration(rememberedFor: string | null, appVersion: string): boolean {
  return rememberedFor !== null && rememberedFor === appVersion;
}
