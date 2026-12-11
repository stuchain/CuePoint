import { afterEach, describe, expect, it, vi } from "vitest";
import { act, renderHook } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import type { ReactNode } from "react";

import { useStartBeatportSignIn } from "./useStartBeatportSignIn";

function wrapper({ children }: { children: ReactNode }) {
  return <MemoryRouter initialEntries={["/clean"]}>{children}</MemoryRouter>;
}

function setup() {
  return renderHook(
    () => ({ sign: useStartBeatportSignIn(), location: useLocation() }),
    { wrapper },
  );
}

afterEach(() => {
  delete (window as { cuepoint?: unknown }).cuepoint;
});

describe("useStartBeatportSignIn", () => {
  it("opens Settings on the token field when there is no bridge", async () => {
    const { result } = setup();
    await act(() => result.current.sign.start());
    expect(result.current.location.pathname).toBe("/settings");
    expect(result.current.location.state).toMatchObject({ settingsFocus: "beatport-token" });
  });

  it("opens Settings when the token comes from the environment", async () => {
    const beatportSignIn = vi.fn();
    (window as { cuepoint?: unknown }).cuepoint = {
      beatportSignIn,
      getBeatportAuth: vi.fn().mockResolvedValue({ state: "env" }),
    };
    const { result } = setup();
    await act(() => result.current.sign.start());
    expect(beatportSignIn).not.toHaveBeenCalled();
    expect(result.current.location.pathname).toBe("/settings");
  });

  it("opens the sign-in window and is busy while it is open", async () => {
    let finish: () => void = () => undefined;
    const beatportSignIn = vi.fn(() => new Promise<void>((resolve) => (finish = resolve)));
    (window as { cuepoint?: unknown }).cuepoint = {
      beatportSignIn,
      getBeatportAuth: vi.fn().mockResolvedValue({ state: "signed_out" }),
    };
    const { result } = setup();
    let pending: Promise<void> = Promise.resolve();
    act(() => {
      pending = result.current.sign.start();
    });
    await vi.waitFor(() => expect(result.current.sign.busy).toBe(true));
    await vi.waitFor(() => expect(beatportSignIn).toHaveBeenCalledTimes(1));
    await act(async () => {
      finish();
      await pending;
    });
    expect(result.current.sign.busy).toBe(false);
    expect(result.current.sign.problem).toBeNull();
    expect(result.current.location.pathname).toBe("/clean");
  });

  it("says it could not open the window when the bridge fails", async () => {
    (window as { cuepoint?: unknown }).cuepoint = {
      beatportSignIn: vi.fn().mockRejectedValue(new Error("no")),
      getBeatportAuth: vi.fn().mockResolvedValue({ state: "signed_out" }),
    };
    const { result } = setup();
    await act(() => result.current.sign.start());
    expect(result.current.sign.problem).toMatch(/Could not open the Beatport sign-in/);
    expect(result.current.sign.busy).toBe(false);
  });

  it("shares one busy state between callers, so a second start while the window is open does nothing", async () => {
    let finish: () => void = () => undefined;
    const beatportSignIn = vi.fn(() => new Promise<void>((resolve) => (finish = resolve)));
    (window as { cuepoint?: unknown }).cuepoint = {
      beatportSignIn,
      getBeatportAuth: vi.fn().mockResolvedValue({ state: "signed_out" }),
    };
    const strip = setup();
    const clean = setup();
    let pending: Promise<void> = Promise.resolve();
    act(() => {
      pending = strip.result.current.sign.start();
    });
    await vi.waitFor(() => expect(clean.result.current.sign.busy).toBe(true));
    await act(() => clean.result.current.sign.start());
    expect(beatportSignIn).toHaveBeenCalledTimes(1);
    await act(async () => {
      finish();
      await pending;
    });
    expect(clean.result.current.sign.busy).toBe(false);
    expect(strip.result.current.sign.busy).toBe(false);
  });
});
