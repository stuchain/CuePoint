/**
 * The playlist the guide suggests matching first (pure).
 *
 * A small one: big enough to show what matching does, small enough to finish in about a minute.
 * Keys come only from matches, so a track "not looked up yet" is one without a key, and the
 * playlist with the most of those shows the most. All tracks is never offered.
 */

export interface PlaylistCandidate {
  id: number;
  name: string;
  trackCount: number;
  /** Tracks not looked up on Beatport yet, which is the tracks without a key. */
  withoutKey: number;
  /** All tracks: counted for the page, never suggested. */
  whole?: boolean;
}

export const SUGGEST_MIN = 10;
export const SUGGEST_MAX = 40;
/** The smallest playlist worth matching when none is in range. */
export const SUGGEST_FLOOR = 5;

export function suggestPlaylist(playlists: readonly PlaylistCandidate[]): PlaylistCandidate | null {
  const own = playlists.filter((playlist) => !playlist.whole);

  let best: PlaylistCandidate | null = null;
  for (const playlist of own) {
    if (playlist.trackCount < SUGGEST_MIN || playlist.trackCount > SUGGEST_MAX) continue;
    if (
      !best ||
      playlist.withoutKey > best.withoutKey ||
      (playlist.withoutKey === best.withoutKey && playlist.trackCount < best.trackCount)
    ) {
      best = playlist;
    }
  }
  if (best) return best;

  for (const playlist of own) {
    if (playlist.trackCount < SUGGEST_FLOOR) continue;
    if (!best || playlist.trackCount < best.trackCount) best = playlist;
  }
  return best;
}
