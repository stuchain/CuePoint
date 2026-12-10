/**
 * The window's own full screen, for the Party view on macOS.
 *
 * The page's full screen (`requestFullscreen`) breaks on macOS when it is left during the half
 * second the system animates the window into its own Space: Electron takes the window out, but the
 * page is never told and stays "in full screen" for 15 seconds to 2 minutes, and an Escape cannot be
 * held back because the page leaves full screen before main sees the key (measured on an M5 Mac,
 * 2026-12-10). So on macOS the view asks for the window's full screen instead, which main fully
 * controls: a request to leave that arrives while the window is still animating in waits for the
 * animation to end, and the page hears every change.
 */

/** A window that never finishes animating in (macOS skips it for an unfocused window) stops waiting after this (ms). */
export const ENTERING_LIMIT_MS = 1500;

/** The parts of a `BrowserWindow` this uses. */
export interface FullScreenWindow {
  isFullScreen(): boolean;
  setFullScreen(on: boolean): void;
  isDestroyed(): boolean;
  on(event: "enter-full-screen" | "leave-full-screen", listener: () => void): unknown;
}

export interface WindowFullScreen {
  /** Asks for full screen on or off; a leave during the animation in waits for it to end. */
  set(on: boolean): void;
}

/** Drives `win`'s full screen; `changed` hears each change (true: full screen). */
export function createWindowFullScreen(win: FullScreenWindow, changed: (on: boolean) => void): WindowFullScreen {
  let entering = false;
  let wantOut = false;
  let limit: ReturnType<typeof setTimeout> | undefined;

  const leaveNow = (): void => {
    if (!win.isDestroyed()) win.setFullScreen(false);
  };
  const settled = (): void => {
    clearTimeout(limit);
    limit = undefined;
    entering = false;
    if (wantOut) {
      wantOut = false;
      leaveNow();
    }
  };
  // The window never went in (macOS skips it for an unfocused or locked screen): the page, which
  // counted itself in from its request, hears that it is out.
  const gaveUp = (): void => {
    const wasEntering = entering;
    settled();
    if (wasEntering && !win.isDestroyed() && !win.isFullScreen()) changed(false);
  };

  win.on("enter-full-screen", () => {
    changed(true);
    settled();
  });
  win.on("leave-full-screen", () => {
    clearTimeout(limit);
    limit = undefined;
    entering = false;
    wantOut = false;
    changed(false);
  });

  return {
    set(on) {
      if (win.isDestroyed()) return;
      if (on) {
        wantOut = false;
        if (win.isFullScreen() || entering) return;
        entering = true;
        clearTimeout(limit);
        limit = setTimeout(gaveUp, ENTERING_LIMIT_MS);
        win.setFullScreen(true);
        return;
      }
      if (entering) {
        wantOut = true;
        return;
      }
      leaveNow();
    },
  };
}
