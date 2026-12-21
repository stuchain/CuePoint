import { describe, expect, it } from "vitest";

import { PlaybackController } from "./playbackController";
import type { PlayerSupervisor } from "./playerSupervisor";

/**
 * Regression (M5): Play Next / reorder / shuffle while a track plays appends the new "next" track
 * to mpv's playlist *behind* the entry already preloaded. mpv plays its playlist in order, so
 * when the current track ends it starts the stale preload, and the controller follows it
 * (`onStartFile` -> `queue.jumpToId`). The Play Next track is skipped, and played later out
 * of order, followed by the stale one a second time.
 *
 * The fake player keeps a real model of mpv's playlist: `loadfile replace` clears it,
 * `append` adds to its end, and an `eof` moves to the following entry.
 */
function mpvLikePlayer(options: { removeDelay?: boolean } = {}) {
  let nextId = 0;
  let playlist: Array<{ id: number; file: string }> = [];
  let currentIndex = -1;
  const heard: string[] = [];
  let startFile: ((info: { playlistEntryId: number | null }) => void) | null = null;
  let endFile: ((info: { reason: string; playlistEntryId?: number }) => void) | null = null;
  const player = {
    isRunning: true,
    isIdle: false,
    getSnapshot: () => ({
      status: { available: true, running: true, reconnecting: false, restartAttempts: 0 },
      playback: { filePath: null, playing: true, paused: false, positionSeconds: 10, durationSeconds: null, volume: 100, muted: false },
      audio: { device: "auto", exclusive: false, activeDevice: "auto", activeExclusive: false, exclusiveSupported: true },
    }),
    onSnapshot: () => () => undefined,
    onStartFile: (l: typeof startFile) => ((startFile = l), () => undefined),
    onEndFile: (l: typeof endFile) => ((endFile = l), () => undefined),
    onIdle: () => () => undefined,
    play: async (file: string) => {
      nextId += 1;
      playlist = [{ id: nextId, file }];
      currentIndex = 0;
      heard.push(file);
      return nextId;
    },
    enqueue: async (file: string) => {
      nextId += 1;
      playlist.push({ id: nextId, file });
      return nextId;
    },
    removePreloaded: async (entryId: number) => {
      // A real mpv answers over a socket: the controller yields here, as it does in production.
      if (options.removeDelay) await new Promise((resolve) => setTimeout(resolve, 5));
      const index = playlist.findIndex((entry) => entry.id === entryId);
      if (index < 0 || index <= currentIndex) return false;
      playlist.splice(index, 1);
      return true;
    },
    stopPlayback: async () => undefined,
    seek: async () => undefined,
  };
  /** The playing file reached its end: mpv moves to the next entry of its own playlist. */
  const trackEnds = async () => {
    const ended = playlist[currentIndex];
    endFile?.({ reason: "eof", playlistEntryId: ended?.id });
    currentIndex += 1;
    const next = playlist[currentIndex];
    if (next) {
      heard.push(next.file);
      startFile?.({ playlistEntryId: next.id });
    }
    for (let i = 0; i < 5; i += 1) await Promise.resolve();
  };
  return { player: player as unknown as PlayerSupervisor, heard, trackEnds, playlistFiles: () => playlist.map((e) => e.file) };
}

const tracks = (...names: string[]) => names.map((name) => ({ filePath: `/music/${name}.flac`, title: name }));

describe("Play Next while a track with a preload is playing", () => {
  it("plays the Play Next track right after the current one", async () => {
    const { player, heard, trackEnds } = mpvLikePlayer();
    const controller = new PlaybackController(player);
    await controller.playQueue(tracks("a", "b", "c"), 0); // a playing, b preloaded
    await controller.playNextItems(tracks("x")); // queue: a, x, b, c

    await trackEnds(); // a ends
    await trackEnds();
    await trackEnds();
    await trackEnds();

    expect(heard.map((f) => f.replace(/^\/music\/|\.flac$/g, ""))).toEqual(["a", "x", "b", "c"]);
  });

  it("reordering: the track moved to next is the one that plays next", async () => {
    const { player, heard, trackEnds } = mpvLikePlayer();
    const controller = new PlaybackController(player);
    await controller.playQueue(tracks("a", "b", "c"), 0); // a playing, b preloaded
    await controller.moveInQueue(2, 1); // queue: a, c, b

    await trackEnds();

    expect(heard.map((f) => f.replace(/^\/music\/|\.flac$/g, ""))).toEqual(["a", "c"]);
  });
});

describe("removing the next track while a track with a preload is playing", () => {
  it("never starts the removed track", async () => {
    const { player, heard, trackEnds } = mpvLikePlayer();
    const controller = new PlaybackController(player);
    await controller.playQueue(tracks("a", "b", "c"), 0); // a playing, b preloaded
    const bId = controller.queueWindow(0, 10).items[1]!.id;
    await controller.removeFromQueue(bId); // queue: a, c

    await trackEnds();

    expect(heard.map((f) => f.replace(/^\/music\/|\.flac$/g, ""))).toEqual(["a", "c"]);
  });
});

describe("two quick queue edits while a track with a preload is playing", () => {
  it("Play Next x, then remove x before the first refresh finishes, leaves mpv with a, b, c", async () => {
    const { player, heard, trackEnds, playlistFiles } = mpvLikePlayer({ removeDelay: true });
    const controller = new PlaybackController(player);
    await controller.playQueue(tracks("a", "b", "c"), 0); // a playing, b preloaded

    const first = controller.playNextItems(tracks("x")); // queue: a, x, b, c; refresh is dropping b
    const xId = controller.queueWindow(0, 10).items[1]!.id;
    const second = controller.removeFromQueue(xId); // queue: a, b, c, before the first refresh ends
    await Promise.all([first, second]);

    const names = (files: string[]) => files.map((f) => f.replace(/^\/music\/|\.flac$/g, ""));
    // mpv holds the playing track and exactly one follower, and it is b.
    expect(names(playlistFiles())).toEqual(["a", "b"]);
    await trackEnds();
    expect(names(heard)).toEqual(["a", "b"]);
  });
});
