import { afterEach, describe, expect, it } from "vitest";

import { MEDIA_PLAY_PAUSE, MediaKeyBinding, type ShortcutRegistry } from "./mediaKeys";
import { PlayerSupervisor } from "./playerSupervisor";

/**
 * pressing Play/Pause on the keyboard before anything has played (the player
 * starts lazily, on the first play) makes `PlayerSupervisor.togglePause()` reject with
 * PlayerUnavailableError. `MediaKeyBinding` calls the handler with `void handler()` inside
 * a try/catch, which catches only a synchronous throw, so the rejection is unhandled in
 * main: the Sentry SDK's OnUnhandledRejection integration reports it as an error.
 */

class FakeRegistry implements ShortcutRegistry {
  readonly callbacks = new Map<string, () => void>();
  register(accelerator: string, callback: () => void): boolean {
    this.callbacks.set(accelerator, callback);
    return true;
  }
  unregister(accelerator: string): void {
    this.callbacks.delete(accelerator);
  }
  isRegistered(): boolean {
    return false;
  }
}

const seen: unknown[] = [];
const onRejection = (reason: unknown): void => {
  seen.push(reason);
};

afterEach(() => {
  process.off("unhandledRejection", onRejection);
});

describe("media keys with no player running", () => {
  it("pressing Play/Pause does not leave an unhandled rejection in main", async () => {
    // Vitest installs its own handler; ours records what would reach Sentry's.
    process.on("unhandledRejection", onRejection);
    const player = new PlayerSupervisor({ packaged: false });
    const registry = new FakeRegistry();
    const keys = new MediaKeyBinding(registry, {
      playPause: () => player.togglePause(),
      next: () => undefined,
      previous: () => undefined,
    });
    keys.acquire();
    registry.callbacks.get(MEDIA_PLAY_PAUSE)!();
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(seen.map((r) => (r as Error).message)).toEqual([]);
  });
});
