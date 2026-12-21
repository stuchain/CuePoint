import { describe, expect, it } from "vitest";

import type { LibraryBrowseParams, LibrarySearchResponse } from "./engineClient";
import { PlaybackController } from "./playbackController";
import type { PlayerSupervisor } from "./playerSupervisor";
import { createLatestWins } from "./latestWins";
import { resolveQueueFromView } from "./queueResolver";

/**
 * Q3: `player:playView` (main.ts) resolves the whole view (up to 25 engine
 * pages for a 50,000-track library) and only then calls `playback.playQueue`. Nothing orders two
 * of these: double-click a row in All tracks (slow to resolve), then double-click a row in a
 * small playlist (fast). The small one plays, then the big one lands and replaces it, so the
 * track the user picked LAST is not the one playing. Same with "Play" on a selection
 * (`player:playQueue`, immediate) while a playView is still resolving.
 *
 * This test runs the handler body as main.ts writes it, with the same ticket helper.
 */
function handlerLike(engineBrowse: (p: LibraryBrowseParams) => Promise<LibrarySearchResponse>, playback: PlaybackController) {
  const requests = createLatestWins();
  return async (view: LibraryBrowseParams, startIndex: number) => {
    const ticket = requests.take();
    const resolved = await resolveQueueFromView((params) => engineBrowse(params), view ?? {});
    if (!requests.isCurrent(ticket)) return { ok: true as const };
    if (resolved.items.length === 0) return { ok: false as const };
    await playback.playQueue(resolved.items, startIndex ?? 0);
    return { ok: true as const };
  };
}

function fakePlayer() {
  const plays: string[] = [];
  let entry = 0;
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
    onEndFile: () => () => undefined,
    onIdle: () => () => undefined,
    play: async (file: string) => {
      plays.push(file);
      return ++entry;
    },
    enqueue: async () => ++entry,
    stopPlayback: async () => undefined,
  };
  return { player: player as unknown as PlayerSupervisor, plays };
}

const rows = (prefix: string, n: number) =>
  Array.from({ length: n }, (_, i) => ({
    id: i + 1,
    file_path: `/music/${prefix}${i}.flac`,
    title: `${prefix}${i}`,
    artist: "",
    key: null,
    bpm: null,
    duration_seconds: null,
  }));

describe("two playView requests in flight", () => {
  it("the one asked for last is the one that plays", async () => {
    const { player, plays } = fakePlayer();
    const playback = new PlaybackController(player);
    const library = rows("lib", 3);
    const playlist = rows("pl", 2);
    let releaseLibrary: () => void = () => undefined;
    const libraryGate = new Promise<void>((resolve) => (releaseLibrary = resolve));

    const browse = async (p: LibraryBrowseParams): Promise<LibrarySearchResponse> => {
      if ((p as { playlist_id?: number }).playlist_id === 7) {
        return { total: playlist.length, queue_tracks: playlist } as unknown as LibrarySearchResponse;
      }
      await libraryGate; // All tracks: many pages, slow
      return { total: library.length, queue_tracks: library } as unknown as LibrarySearchResponse;
    };
    const playView = handlerLike(browse, playback);

    const first = playView({} as LibraryBrowseParams, 2); // double-click in All tracks
    const second = playView({ playlist_id: 7 } as unknown as LibraryBrowseParams, 1); // then in a playlist
    await second;
    releaseLibrary();
    await first;

    expect(plays.at(-1)).toBe("/music/pl1.flac");
    expect(playback.snapshot().queue.currentItem?.title).toBe("pl1");
  });
});
