import { describe, expect, it } from "vitest";

import { anyPlaylistSynced, matchedIn, pickChosenRow, type GuideRow } from "./guideRows";

const row = (id: number, patch: Partial<GuideRow> = {}): GuideRow => ({
  id,
  name: `Playlist ${id}`,
  track_count: 20,
  not_matched: 20,
  accepted: 0,
  waiting: 0,
  rejected: 0,
  no_match: 0,
  ...patch,
});

describe("matchedIn", () => {
  it("counts every track Beatport was asked about, a no match included", () => {
    expect(matchedIn(row(1, { accepted: 2, waiting: 3, rejected: 1, no_match: 4 }))).toBe(10);
    expect(matchedIn(row(1))).toBe(0);
  });

  it("counts a playlist whose tracks all came back with no match as matched", () => {
    expect(matchedIn(row(1, { no_match: 5, not_matched: 15 }))).toBe(5);
  });
});

describe("pickChosenRow", () => {
  it("is the one chosen in the guide while it has nothing matched and nothing else is", () => {
    expect(pickChosenRow([row(1), row(2)], 2)?.id).toBe(2);
  });

  it("is the chosen one once it is matched", () => {
    expect(pickChosenRow([row(1, { accepted: 3 }), row(2, { accepted: 1 })], 2)?.id).toBe(2);
  });

  it("falls back to the playlist matched elsewhere when the chosen one has nothing matched", () => {
    expect(pickChosenRow([row(1, { waiting: 4 }), row(2)], 2)?.id).toBe(1);
  });

  it("is the first playlist matched when none is chosen", () => {
    expect(pickChosenRow([row(1), row(2, { rejected: 1 }), row(3, { accepted: 9 })], null)?.id).toBe(2);
  });

  it("is none when nothing is chosen or matched, and none when the chosen one is gone", () => {
    expect(pickChosenRow([row(1), row(2)], null)).toBeNull();
    expect(pickChosenRow([row(1)], 99)).toBeNull();
  });
});

describe("anyPlaylistSynced", () => {
  it("is true when a row says its tracks were written to the files", () => {
    expect(anyPlaylistSynced([row(1), row(2, { synced: true })])).toBe(true);
    expect(anyPlaylistSynced([row(1), row(2, { synced: false })])).toBe(false);
    expect(anyPlaylistSynced([])).toBe(false);
  });
});
