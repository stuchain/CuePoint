import { describe, expect, it } from "vitest";

import { suggestPlaylist, type PlaylistCandidate } from "./suggestPlaylist";

const list = (id: number, trackCount: number, withoutKey: number, name = `P${id}`): PlaylistCandidate => ({
  id,
  name,
  trackCount,
  withoutKey,
});

describe("the playlist the guide suggests", () => {
  it("is one of 10 to 40 tracks with the most tracks without a key", () => {
    const picked = suggestPlaylist([list(1, 32, 3), list(2, 28, 17), list(3, 36, 5)]);
    expect(picked?.id).toBe(2);
  });

  it("takes 10 and 40 as in range, and 9 and 41 as out of it", () => {
    expect(suggestPlaylist([list(1, 10, 1), list(2, 90, 90)])?.id).toBe(1);
    expect(suggestPlaylist([list(1, 40, 1), list(2, 90, 90)])?.id).toBe(1);
    // 9 and 41 are out of range, so the fallback (the smallest with 5 or more) answers.
    expect(suggestPlaylist([list(1, 41, 30), list(2, 9, 9), list(3, 90, 90)])?.id).toBe(2);
  });

  it("breaks a tie by the playlist with fewer tracks", () => {
    expect(suggestPlaylist([list(1, 36, 10), list(2, 20, 10), list(3, 28, 10)])?.id).toBe(2);
  });

  it("keeps the first of two that tie on both counts", () => {
    expect(suggestPlaylist([list(4, 20, 10), list(5, 20, 10)])?.id).toBe(4);
  });

  it("falls back to the smallest playlist with 5 or more tracks when none is in range", () => {
    const picked = suggestPlaylist([list(1, 90, 90), list(2, 7, 1), list(3, 5, 5), list(4, 60, 2)]);
    expect(picked?.id).toBe(3);
  });

  it("is none when nothing is in range and nothing has 5 tracks", () => {
    expect(suggestPlaylist([list(1, 4, 4), list(2, 0, 0)])).toBeNull();
    expect(suggestPlaylist([])).toBeNull();
  });

  it("never offers All tracks", () => {
    const whole: PlaylistCandidate = { ...list(0, 30, 30, "All tracks"), whole: true };
    expect(suggestPlaylist([whole, list(1, 12, 1)])?.id).toBe(1);
    expect(suggestPlaylist([whole])).toBeNull();
  });

  it("does not offer an empty folder's worth: a playlist of 0 tracks is never the pick", () => {
    expect(suggestPlaylist([list(1, 0, 0), list(2, 6, 6)])?.id).toBe(2);
  });
});
