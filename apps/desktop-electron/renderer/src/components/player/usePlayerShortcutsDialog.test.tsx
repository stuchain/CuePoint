/**
 * Ctrl/Cmd+Arrow skip and volume keys still act while a modal dialog is open.
 * Space is guarded by dialogOrMenuOpen(); the arrow shortcuts are not.
 */
import { render } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { resetFocusOrigin } from "../shell/focusOrigin";
import { resetPlayerStore } from "./playerStore";
import { usePlayerShortcuts } from "./usePlayerShortcuts";

function Probe({ children }: { children?: React.ReactNode }) {
  usePlayerShortcuts();
  return <div>{children}</div>;
}

beforeEach(() => {
  resetPlayerStore();
  resetFocusOrigin();
});

describe("player arrow shortcuts under a modal dialog", () => {
  it("Ctrl+Right does not skip the track behind an open modal dialog", async () => {
    const player = {
      toggle: vi.fn().mockResolvedValue(undefined),
      next: vi.fn().mockResolvedValue(undefined),
      previous: vi.fn().mockResolvedValue(undefined),
      setVolume: vi.fn().mockResolvedValue(undefined),
      getState: vi.fn().mockResolvedValue(null),
      subscribeState: vi.fn(() => vi.fn()),
    };
    window.cuepoint = { player } as unknown as typeof window.cuepoint;
    render(
      <Probe>
        <div role="dialog" aria-modal="true" aria-label="Clear the queue?">
          <button type="button">Cancel</button>
        </div>
      </Probe>,
    );
    await userEvent.keyboard("{Control>}{ArrowRight}{/Control}");
    expect(player.next).not.toHaveBeenCalled();
  });
});
