import { EventEmitter } from "node:events";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ENTERING_LIMIT_MS, holdEscapeWhileEnteringFullScreen } from "./macFullScreenEscape";

/**
 * Escape during macOS's animation into full screen (Party view).
 *
 * Electron on macOS leaves page full screen at once when Escape arrives while the window is still
 * animating into it, then never tells the page: the page stays "in full screen" for 15 s to 2 min
 * (measured on an M5 Mac, 2026-12-10). An Escape after the animation always works, so main holds
 * one that comes early and sends it again when the animation ends.
 */
function fakeWindow() {
  const win = new EventEmitter() as EventEmitter & { webContents: EventEmitter & { sendInputEvent: ReturnType<typeof vi.fn> } };
  const contents = new EventEmitter() as EventEmitter & { sendInputEvent: ReturnType<typeof vi.fn> };
  contents.sendInputEvent = vi.fn();
  win.webContents = contents;
  return win;
}

function press(win: ReturnType<typeof fakeWindow>, key = "Escape", type = "keyDown") {
  const event = { preventDefault: vi.fn() };
  win.webContents.emit("before-input-event", event, { type, key });
  return event;
}

describe("Escape while macOS animates into full screen", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("is held during the animation and sent again once the window is full screen", () => {
    const win = fakeWindow();
    holdEscapeWhileEnteringFullScreen(win, "darwin");
    win.emit("enter-html-full-screen");
    const early = press(win);
    expect(early.preventDefault).toHaveBeenCalled();
    expect(win.webContents.sendInputEvent).not.toHaveBeenCalled();
    win.emit("enter-full-screen");
    expect(win.webContents.sendInputEvent.mock.calls.map(([e]) => [e.type, e.keyCode])).toEqual([
      ["keyDown", "Escape"],
      ["keyUp", "Escape"],
    ]);
  });

  it("passes Escape through once the window is full screen, and other keys always", () => {
    const win = fakeWindow();
    holdEscapeWhileEnteringFullScreen(win, "darwin");
    win.emit("enter-html-full-screen");
    expect(press(win, "a").preventDefault).not.toHaveBeenCalled();
    expect(press(win, "Escape", "keyUp").preventDefault).not.toHaveBeenCalled();
    win.emit("enter-full-screen");
    expect(press(win).preventDefault).not.toHaveBeenCalled();
    expect(win.webContents.sendInputEvent).not.toHaveBeenCalled();
  });

  it("sends a held Escape after a limit when the window never animates (it was not focused)", () => {
    const win = fakeWindow();
    holdEscapeWhileEnteringFullScreen(win, "darwin");
    win.emit("enter-html-full-screen");
    press(win);
    vi.advanceTimersByTime(ENTERING_LIMIT_MS);
    expect(win.webContents.sendInputEvent).toHaveBeenCalledTimes(2);
    // And no longer holds Escape.
    expect(press(win).preventDefault).not.toHaveBeenCalled();
  });

  it("drops a held Escape when full screen ends some other way", () => {
    const win = fakeWindow();
    holdEscapeWhileEnteringFullScreen(win, "darwin");
    win.emit("enter-html-full-screen");
    press(win);
    win.emit("leave-html-full-screen");
    win.emit("enter-full-screen");
    vi.advanceTimersByTime(ENTERING_LIMIT_MS);
    expect(win.webContents.sendInputEvent).not.toHaveBeenCalled();
  });

  it("does nothing on Windows and Linux", () => {
    for (const platform of ["win32", "linux"] as const) {
      const win = fakeWindow();
      holdEscapeWhileEnteringFullScreen(win, platform);
      win.emit("enter-html-full-screen");
      expect(press(win).preventDefault).not.toHaveBeenCalled();
    }
  });
});
