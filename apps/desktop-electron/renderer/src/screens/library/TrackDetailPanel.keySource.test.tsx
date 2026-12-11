/**
 * Where the key in Track details came from (E1/K1, DEC-323).
 *
 * A file's key shows "?" and says it is not checked on Beatport yet, with the Match on Beatport
 * link beside it; a Beatport or user key shows "✓" and keeps its source word.
 */
import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";

import type { LibraryTrackDetail, LibraryTrackRow } from "../../api/cuepointBridge.types";
import { TrackDetailPanel } from "./TrackDetailPanel";

const TRACK: LibraryTrackRow = {
  id: 12,
  rekordbox_track_id: "900",
  title: "Strobe",
  artist: "deadmau5",
  remixer: null,
  album: null,
  label: null,
  genre: null,
  key: "8A",
  bpm: 128,
  year: null,
  duration_seconds: 300,
  rating: null,
  play_count: null,
  colour: null,
  date_added: null,
  comment: null,
  bitrate: null,
  file_path: "/music/strobe.mp3",
  effective_rating: null,
  rating_source: null,
  favorite: false,
  effective_key: "8A",
  key_name: "A minor",
  key_source: "file",
  overridden: [],
};

function detailOf(overrides: Partial<LibraryTrackRow>): LibraryTrackDetail {
  return {
    track: { ...TRACK, ...overrides },
    playlists: [],
    playlist_count: 0,
    metadata: {
      track_id: 12,
      rating: null,
      rekordbox_rating: null,
      effective_rating: null,
      rating_source: null,
      favorite: false,
      notes: null,
      created_at: null,
      updated_at: null,
    },
    tags: [],
    collections: [],
  };
}

function Where() {
  const location = useLocation();
  return <span data-testid="where">{location.pathname}</span>;
}

describe("the key in Track details", () => {
  it("says a file's key is from the file, marks it ?, and offers Match on Beatport", async () => {
    render(
      <MemoryRouter>
        <TrackDetailPanel detail={detailOf({ key_source: "file" })} />
        <Where />
      </MemoryRouter>,
    );
    const keyline = screen.getByTestId("track-key");
    expect(keyline.querySelector(".key-chip--8A")).toHaveTextContent("8A");
    expect(within(keyline).getByText("From your file. Not checked on Beatport yet.")).toBeInTheDocument();
    expect(keyline).toHaveTextContent("A minor");
    await userEvent.click(within(keyline).getByRole("button", { name: "Match on Beatport" }));
    expect(screen.getByTestId("where")).toHaveTextContent("/clean");
  });

  it("offers no link outside a router, and still says where the key is from", () => {
    render(<TrackDetailPanel detail={detailOf({ key_source: "file" })} />);
    const keyline = screen.getByTestId("track-key");
    expect(within(keyline).getByText("From your file. Not checked on Beatport yet.")).toBeInTheDocument();
    expect(within(keyline).queryByRole("button", { name: "Match on Beatport" })).toBeNull();
  });

  it("keeps the Beatport and yours wording, with no file line and no link", () => {
    const { rerender } = render(
      <MemoryRouter>
        <TrackDetailPanel detail={detailOf({ key_source: "beatport" })} />
      </MemoryRouter>,
    );
    let keyline = screen.getByTestId("track-key");
    expect(keyline).toHaveTextContent("A minor · Beatport");
    expect(within(keyline).queryByText(/From your file/)).toBeNull();
    expect(within(keyline).queryByRole("button", { name: "Match on Beatport" })).toBeNull();
    rerender(
      <MemoryRouter>
        <TrackDetailPanel detail={detailOf({ key_source: "yours" })} />
      </MemoryRouter>,
    );
    keyline = screen.getByTestId("track-key");
    expect(keyline).toHaveTextContent("A minor · yours");
    expect(within(keyline).queryByText(/From your file/)).toBeNull();
  });

  it("draws the file's key with a ? on its chip, and Beatport's with a check", () => {
    const { rerender } = render(<TrackDetailPanel detail={detailOf({ key_source: "file" })} />);
    expect(screen.getByTestId("track-key").querySelector(".key-chip__mark")).toHaveTextContent("?");
    rerender(<TrackDetailPanel detail={detailOf({ key_source: "beatport" })} />);
    expect(screen.getByTestId("track-key").querySelector('.key-chip__mark [data-icon="check"]')).not.toBeNull();
  });
});

vi.mock("../../reporting/reporting", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../reporting/reporting")>()),
  reportUnexpected: vi.fn(() => null),
}));
