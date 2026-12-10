/**
 * Escape while macOS animates a window into full screen (the Party view's full screen).
 *
 * A page that asks for full screen gets it at once, and macOS then takes about half a second to
 * animate the window into its own Space. Electron on macOS mishandles an Escape that arrives during
 * that animation: the window comes back out, but the page is never told, so it stays "in full
 * screen" for 15 seconds to 2 minutes and nothing it does gets it out (measured on an M5 Mac,
 * 2026-12-10). An Escape after the animation always works. So on macOS an Escape that arrives
 * while the window is entering full screen is held, and sent again the moment the animation ends.
 */

/** A window that never animates (macOS skips it for an unfocused window) stops holding after this (ms). */
export const ENTERING_LIMIT_MS = 1500;

interface InputEvent {
  preventDefault(): void;
}

interface KeyInput {
  type: string;
  key: string;
}

/** The parts of a `BrowserWindow` this uses. */
export interface FullScreenWindow {
  on(event: "enter-html-full-screen" | "enter-full-screen" | "leave-html-full-screen" | "leave-full-screen", listener: () => void): unknown;
  webContents: {
    on(event: "before-input-event", listener: (event: InputEvent, input: KeyInput) => void): unknown;
    sendInputEvent(event: { type: "keyDown" | "keyUp"; keyCode: string }): void;
  };
}

/** Holds an Escape that arrives during macOS's animation into full screen; a no-op elsewhere. */
export function holdEscapeWhileEnteringFullScreen(win: FullScreenWindow, platform: NodeJS.Platform): void {
  if (platform !== "darwin") return;
  let entering = false;
  let held = false;
  let limit: ReturnType<typeof setTimeout> | undefined;

  const settle = (send: boolean): void => {
    clearTimeout(limit);
    limit = undefined;
    entering = false;
    const resend = send && held;
    held = false;
    if (!resend) return;
    win.webContents.sendInputEvent({ type: "keyDown", keyCode: "Escape" });
    win.webContents.sendInputEvent({ type: "keyUp", keyCode: "Escape" });
  };

  win.on("enter-html-full-screen", () => {
    entering = true;
    held = false;
    clearTimeout(limit);
    limit = setTimeout(() => settle(true), ENTERING_LIMIT_MS);
  });
  win.on("enter-full-screen", () => settle(true));
  // Full screen ended some other way: nothing left to send.
  win.on("leave-html-full-screen", () => settle(false));
  win.on("leave-full-screen", () => settle(false));

  win.webContents.on("before-input-event", (event, input) => {
    if (!entering || input.key !== "Escape" || input.type !== "keyDown") return;
    event.preventDefault();
    held = true;
  });
}
