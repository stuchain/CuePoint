/**
 * Stars and a heart under the artist and label in Track details (E4, K4): the quickest way to rate
 * or favorite the track shown, using the same write the Yours tab's rating uses.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { TrackMetadata } from "../../api/cuepointBridge.types";
import { TrackRateFavorite } from "./TrackRateFavorite";
import { expectNoAxeViolations } from "../../test/axe";

const BLANK: TrackMetadata = {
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

function answered(over: Partial<TrackMetadata>): { metadata: TrackMetadata } {
  const metadata = { ...BLANK, ...over };
  return {
    metadata: { ...metadata, effective_rating: metadata.rating, rating_source: metadata.rating != null ? "cuepoint" : null },
  };
}

let setTrackMetadata: ReturnType<typeof vi.fn>;

beforeEach(() => {
  setTrackMetadata = vi.fn(async () => answered({}));
  (window as unknown as { cuepoint: unknown }).cuepoint = { setTrackMetadata };
});

afterEach(() => {
  delete (window as unknown as { cuepoint?: unknown }).cuepoint;
});

function renderIt(metadata: Partial<TrackMetadata> = {}) {
  const onError = vi.fn();
  const onSaved = vi.fn();
  const view = render(
    <TrackRateFavorite trackId={12} metadata={{ ...BLANK, ...metadata }} onError={onError} onSaved={onSaved} />,
  );
  return { onError, onSaved, ...view };
}

describe("rating and favorite in Track details", () => {
  it("names a group of five star buttons and a heart", () => {
    renderIt();
    const group = screen.getByRole("group", { name: "Rate" });
    expect(within(group).getAllByRole("button")).toHaveLength(5);
    expect(within(group).getByRole("button", { name: "1 star" })).toBeInTheDocument();
    expect(within(group).getByRole("button", { name: "5 stars" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Favorite" })).toBeInTheDocument();
  });

  it("sets the rating a star says, and shows it at once", async () => {
    setTrackMetadata.mockResolvedValue(answered({ rating: 4 }));
    const { onSaved } = renderIt();
    await userEvent.click(screen.getByRole("button", { name: "4 stars" }));
    expect(setTrackMetadata).toHaveBeenCalledWith({ trackId: 12, rating: 4 });
    expect(screen.getByRole("button", { name: "4 stars" })).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
  });

  it("shows the rating the track has, from CuePoint or Rekordbox", () => {
    renderIt({ rating: null, rekordbox_rating: 3, effective_rating: 3, rating_source: "rekordbox" });
    expect(screen.getByRole("button", { name: "3 stars" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "2 stars" })).toHaveAttribute("aria-pressed", "false");
  });

  it("clears the rating when the current one is clicked again", async () => {
    setTrackMetadata.mockResolvedValue(answered({ rating: null }));
    renderIt({ rating: 4, effective_rating: 4, rating_source: "cuepoint" });
    await userEvent.click(screen.getByRole("button", { name: "4 stars" }));
    expect(setTrackMetadata).toHaveBeenCalledWith({ trackId: 12, rating: null });
    await waitFor(() => expect(screen.getByRole("button", { name: "4 stars" })).toHaveAttribute("aria-pressed", "false"));
  });

  it("favorites with the heart, and the heart then offers to remove it", async () => {
    setTrackMetadata.mockResolvedValue(answered({ favorite: true }));
    renderIt();
    await userEvent.click(screen.getByRole("button", { name: "Favorite" }));
    expect(setTrackMetadata).toHaveBeenCalledWith({ trackId: 12, favorite: true });
    const remove = await screen.findByRole("button", { name: "Remove from favorites" });
    setTrackMetadata.mockResolvedValue(answered({ favorite: false }));
    await userEvent.click(remove);
    expect(setTrackMetadata).toHaveBeenLastCalledWith({ trackId: 12, favorite: false });
  });

  it("puts the stars back and says why when the engine refuses", async () => {
    setTrackMetadata.mockRejectedValue(new Error("Rekordbox is open"));
    const { onError } = renderIt();
    await userEvent.click(screen.getByRole("button", { name: "2 stars" }));
    await waitFor(() => expect(onError).toHaveBeenCalled());
    expect(screen.getByRole("button", { name: "2 stars" })).toHaveAttribute("aria-pressed", "false");
  });

  it("is reachable from the keyboard", async () => {
    setTrackMetadata.mockResolvedValue(answered({ rating: 1 }));
    renderIt();
    await userEvent.tab();
    expect(screen.getByRole("button", { name: "1 star" })).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    expect(setTrackMetadata).toHaveBeenCalledWith({ trackId: 12, rating: 1 });
  });

  it("has no accessibility violations", async () => {
    renderIt({ rating: 2, effective_rating: 2, rating_source: "cuepoint" });
    await expectNoAxeViolations();
  });
});
