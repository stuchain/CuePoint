/**
 * Regression (W5): the Inspector has two rating editors for one track.
 *
 * The header's stars (TrackRateFavorite) and the Yours tab's stars (TrackYours) each run their own
 * `useTrackMetadata`. A header rating calls onTrackChanged, so the page re-reads the track and both
 * follow. A Yours-tab rating only bumps the History (`setWritten`): the header keeps the old stars,
 * and nothing tells the page (the table's Rating column) either.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import type { LibraryTrackDetail, LibraryTrackRow, TrackMetadata } from "../../api/cuepointBridge.types";
import { TrackDetailPanel } from "./TrackDetailPanel";

const TRACK = {
  id: 12,
  rekordbox_track_id: "900",
  title: "Strobe",
  artist: "deadmau5",
  file_path: "/music/strobe.mp3",
  effective_rating: null,
  rating: null,
  rating_source: null,
  favorite: false,
  overridden: [],
  override_sources: {},
  match_state: "not_matched",
} as unknown as LibraryTrackRow;

const META: TrackMetadata = {
  track_id: 12,
  rating: null,
  rekordbox_rating: null,
  effective_rating: null,
  rating_source: null,
  favorite: false,
  notes: null,
  created_at: null,
  updated_at: null,
};

const DETAIL = { track: TRACK, playlists: [], playlist_count: 0, metadata: META, tags: [], collections: [] } as unknown as LibraryTrackDetail;

let setTrackMetadata: ReturnType<typeof vi.fn>;

beforeEach(() => {
  localStorage.clear();
  setTrackMetadata = vi.fn(async ({ rating }: { rating?: number | null }) => ({
    metadata: { ...META, rating: rating ?? null, effective_rating: rating ?? null, rating_source: rating ? "cuepoint" : null },
  }));
  (window as unknown as { cuepoint: unknown }).cuepoint = {
    setTrackMetadata,
    getTags: vi.fn(async () => ({ tags: [], categories: [] })),
    getTrackMatches: vi.fn(async () => ({ track_id: 12, track: {}, state: { track_id: 12, state: "not_matched" }, attempts: [] })),
    getTrackHistory: vi.fn(async () => ({ track_id: 12, limit: 50, changes: [] })),
  };
});

afterEach(() => {
  delete (window as unknown as { cuepoint?: unknown }).cuepoint;
  localStorage.clear();
});

describe("W: a rating made in the Yours tab", () => {
  it("reaches the header's stars, or at least tells the page to re-read the track", async () => {
    const onTrackChanged = vi.fn();
    render(
      <MemoryRouter>
        <TrackDetailPanel detail={DETAIL} onReveal={vi.fn()} onTrackChanged={onTrackChanged} />
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByRole("tab", { name: "Yours" }));
    const yours = screen.getByRole("radiogroup", { name: "Rating" });
    fireEvent.click(within(yours).getByRole("radio", { name: "4 stars" }));
    await waitFor(() => expect(setTrackMetadata).toHaveBeenCalledWith({ trackId: 12, rating: 4 }));
    await waitFor(() => expect(within(yours).getByRole("radio", { name: "4 stars" })).toHaveAttribute("aria-checked", "true"));

    const header = document.querySelector(".cp-track-rate") as HTMLElement;
    const headerFour = within(header).getByRole("button", { name: "4 stars" });
    // Regression: the header still shows no stars, and the page was never told (its table row keeps the old rating).
    expect(
      headerFour.getAttribute("aria-pressed") === "true" || onTrackChanged.mock.calls.length > 0,
      "header stars stale and onTrackChanged never called",
    ).toBe(true);
  });
});
