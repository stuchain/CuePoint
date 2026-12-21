/**
 * The Windows taskbar identity (V2).
 *
 * The installer's shortcuts carry the id `com.cuepoint.desktop` (electron-builder's `appId`), but
 * Electron's default id for the running process differs, so a pinned shortcut and the open window
 * could show as two taskbar buttons. Setting the same id on Windows, early, joins them. Nothing
 * else changes: this is not the app's name and does not move any user data.
 */
export const APP_USER_MODEL_ID = "com.cuepoint.desktop";

/** Set the id on Windows; a no-op elsewhere. */
export function applyAppUserModelId(
  app: { setAppUserModelId: (id: string) => void },
  platform: NodeJS.Platform = process.platform,
): void {
  if (platform === "win32") app.setAppUserModelId(APP_USER_MODEL_ID);
}
