import { describe, expect, it } from "vitest";

import { PlaybackController } from "./playbackController";
import type { PlayerSupervisor } from "./playerSupervisor";

/**
 * "stop once the whole queue has failed" (DEC-054) counts failures in the
 * FailureReporter's *pending run*, which is flushed (reset to 0) whenever no failure arrived
 * for FAILURE_COALESCE_MS (400 ms). A file on an unreachable network share / sleeping drive
 * takes longer than that to fail, so each failure is its own run, `pending` never reaches the
 * queue length and a Repeat-All queue of unreachable files is walked forever, one
 * "Could not play ..." toast per file.
 */
function fakePlayer() {
  let entry = 0;
  let endFile: ((info: { reason: string; playlistEntryId?: number; error?: string }) => void) | null = null;
  let idle: (() => void) | null = null;
  const plays: string[] = [];
  const player = {
    isRunning: true,
    isIdle: false,
    getSnapshot: () => ({
      status: { available: true, running: true, reconnecting: false, restartAttempts: 0 },
      playback: { filePath: null, playing: true, paused: false, positionSeconds: 0, durationSeconds: null, volume: 100, muted: false },
      audio: { device: "auto", exclusive: false, activeDevice: "auto", activeExclusive: false, exclusiveSupported: true },
    }),
    onSnapshot: () => () => undefined,
    onStartFile: () => () => undefined,
    onEndFile: (l: typeof endFile) => ((endFile = l), () => undefined),
    onIdle: (l: typeof idle) => ((idle = l), () => undefined),
    play: async (file: string) => {
      plays.push(file);
      player.isIdle = false;
      entry += 1;
      return entry;
    },
    // A slow share: the preloaded entry never gets reached before the current one fails.
    enqueue: async () => null,
    stopPlayback: async () => undefined,
  };
  return {
    player: player as unknown as PlayerSupervisor,
    plays,
    failAndIdle: () => {
      endFile?.({ reason: "error", playlistEntryId: entry, error: "loading failed" });
      player.isIdle = true;
      idle?.();
    },
  };
}

describe("Repeat-All queue whose files fail slowly", () => {
  it("stops after one lap instead of retrying for ever", async () => {
    const { player, plays, failAndIdle } = fakePlayer();
    // 5 ms window stands for the real 400 ms; each failure below arrives after it.
    const controller = new PlaybackController(player, { failureWindowMs: 5 });
    await controller.playQueue(
      ["a", "b", "c"].map((n) => ({ filePath: `//nas/music/${n}.flac`, title: n })),
      0,
    );
    await controller.setRepeat("all");

    for (let i = 0; i < 12; i += 1) {
      await new Promise((resolve) => setTimeout(resolve, 15)); // the share's timeout
      failAndIdle();
      await new Promise((resolve) => setTimeout(resolve, 1));
    }

    // 3 tracks: one lap (3 plays) and a stop. Before the fix: 13 plays and 12 notices.
    expect(plays.length).toBe(3);
  });
});
