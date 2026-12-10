import { EventEmitter } from "node:events";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ENTERING_LIMIT_MS, createWindowFullScreen } from "./windowFullScreen";

/**
 * The Party view's full screen on macOS goes through the window, not the page (2026-12-10): leaving
 * during the system's animation in stranded the page in full screen for up to 2 minutes.
 */
function fakeWindow() {
  let full = false;
  const setFullScreen = vi.fn<(on: boolean) => void>();
  const win = Object.assign(new EventEmitter(), {
    isFullScreen: () => full,
    isDestroyed: () => false,
    setFullScreen,
    /** The system finished the animation in or out. */
    finish(on: boolean) {
      full = on;
      win.emit(on ? "enter-full-screen" : "leave-full-screen");
    },
  });
  return win;
}

describe("the window's full screen", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("goes in and out on request, and tells the page each change", () => {
    const win = fakeWindow();
    const changed = vi.fn();
    const fullScreen = createWindowFullScreen(win, changed);
    fullScreen.set(true);
    expect(win.setFullScreen).toHaveBeenLastCalledWith(true);
    win.finish(true);
    expect(changed).toHaveBeenLastCalledWith(true);
    fullScreen.set(false);
    expect(win.setFullScreen).toHaveBeenLastCalledWith(false);
    win.finish(false);
    expect(changed).toHaveBeenLastCalledWith(false);
  });

  it("waits for the animation in to end before leaving (an Escape pressed at once)", () => {
    const win = fakeWindow();
    const fullScreen = createWindowFullScreen(win, () => undefined);
    fullScreen.set(true);
    fullScreen.set(false);
    expect(win.setFullScreen.mock.calls).toEqual([[true]]);
    win.finish(true);
    expect(win.setFullScreen.mock.calls).toEqual([[true], [false]]);
  });

  it("leaves after a limit when the animation never ends (an unfocused window)", () => {
    const win = fakeWindow();
    const fullScreen = createWindowFullScreen(win, () => undefined);
    fullScreen.set(true);
    fullScreen.set(false);
    vi.advanceTimersByTime(ENTERING_LIMIT_MS);
    expect(win.setFullScreen.mock.calls).toEqual([[true], [false]]);
  });

  it("tells the page it is out when the window never goes in (a locked or unfocused screen)", () => {
    const win = fakeWindow();
    const changed = vi.fn();
    const fullScreen = createWindowFullScreen(win, changed);
    fullScreen.set(true);
    vi.advanceTimersByTime(ENTERING_LIMIT_MS);
    expect(changed.mock.calls).toEqual([[false]]);
  });

  it("keeps full screen when asked in again before the animation ends", () => {
    const win = fakeWindow();
    const fullScreen = createWindowFullScreen(win, () => undefined);
    fullScreen.set(true);
    fullScreen.set(false);
    fullScreen.set(true);
    win.finish(true);
    expect(win.setFullScreen.mock.calls).toEqual([[true]]);
  });

  it("tells the page when the system takes the window out (the green button, Ctrl+Cmd+F)", () => {
    const win = fakeWindow();
    const changed = vi.fn();
    createWindowFullScreen(win, changed);
    win.finish(true);
    win.finish(false);
    expect(changed.mock.calls).toEqual([[true], [false]]);
  });
});
