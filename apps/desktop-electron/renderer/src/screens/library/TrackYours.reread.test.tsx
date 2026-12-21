/**
 * Regression (W1, W4): a re-read of the same track while a note is being typed.
 *
 * The Library re-reads the Inspector's track when a Save to files job ends, a Clean batch applies,
 * a revert from Activity lands, or a value is edited (`detail.reload()`). The re-read hands
 * TrackYours a fresh `metadata` object for the same track, and `useTrackMetadata` resets the notes
 * field to the engine's (old) note on every new object, even while a typed note is still waiting
 * for its debounce or on its way.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";

import type { TrackMetadata } from "../../api/cuepointBridge.types";
import { NOTES_DEBOUNCE_MS } from "./trackEdits";
import { TrackYours } from "./TrackYours";

const BLANK: TrackMetadata = {
  track_id: 12,
  rating: null,
  rekordbox_rating: null,
  effective_rating: null,
  rating_source: null,
  favorite: false,
  notes: "old note",
  created_at: null,
  updated_at: null,
};

let setTrackMetadata: ReturnType<typeof vi.fn>;

beforeEach(() => {
  setTrackMetadata = vi.fn(async (params: { notes?: string | null }) => ({
    metadata: { ...BLANK, notes: params.notes ?? null },
  }));
  (window as unknown as { cuepoint?: unknown }).cuepoint = {
    setTrackMetadata,
    getTags: vi.fn(async () => ({ tags: [], categories: [] })),
  };
});

afterEach(() => {
  delete (window as unknown as { cuepoint?: unknown }).cuepoint;
  vi.useRealTimers();
});

function yours(metadata: TrackMetadata) {
  return <TrackYours trackId={12} metadata={metadata} tags={[]} onError={vi.fn()} onSaved={vi.fn()} />;
}

describe("W: a re-read of the same track while a note is typed", () => {
  it("keeps the typed note on screen (it is still going to be written)", async () => {
    vi.useFakeTimers();
    const view = render(yours({ ...BLANK }));
    const field = screen.getByLabelText("Notes") as HTMLTextAreaElement;
    fireEvent.change(field, { target: { value: "old note, play after the break" } });

    // A Save to files job ends somewhere else: the Library re-reads the track (same values, new object).
    view.rerender(yours({ ...BLANK }));

    // Regression: the field snaps back to the engine's old note while the typed one is still pending.
    expect((screen.getByLabelText("Notes") as HTMLTextAreaElement).value).toBe("old note, play after the break");

    await act(async () => {
      vi.advanceTimersByTime(NOTES_DEBOUNCE_MS + 10);
    });
    expect(setTrackMetadata).toHaveBeenCalledWith({ trackId: 12, notes: "old note, play after the break" });
  });

  it("the field and the engine agree after the pending note is written", async () => {
    vi.useFakeTimers();
    const view = render(yours({ ...BLANK }));
    fireEvent.change(screen.getByLabelText("Notes"), { target: { value: "new words" } });
    view.rerender(yours({ ...BLANK }));
    await act(async () => {
      vi.advanceTimersByTime(NOTES_DEBOUNCE_MS + 10);
    });
    // The engine now holds "new words" (written from the pending draft) ...
    expect(setTrackMetadata).toHaveBeenLastCalledWith({ trackId: 12, notes: "new words" });
    // ... but the field still says "old note", so the next keystroke saves over the written note.
    expect((screen.getByLabelText("Notes") as HTMLTextAreaElement).value).toBe("new words");
  });
});

describe("W: two tag removals racing, the first refused", () => {
  it("does not bring back a tag whose removal the engine took", async () => {
    let refuseFirst: (cause: Error) => void = () => undefined;
    const unassignTag = vi.fn((params: { tag_id: number }) =>
      params.tag_id === 1
        ? new Promise((_, reject) => {
            refuseFirst = reject;
          })
        : Promise.resolve({ changed: 1, track_ids: [12] }),
    );
    (window as unknown as { cuepoint: Record<string, unknown> }).cuepoint.unassignTag = unassignTag;
    const tags = [
      { id: 1, name: "Peak-time", category: null, colour: null },
      { id: 2, name: "Warm-up", category: null, colour: null },
    ];
    render(<TrackYours trackId={12} metadata={{ ...BLANK }} tags={tags} onError={vi.fn()} onSaved={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Remove tag Peak-time" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove tag Warm-up" }));
    await waitFor(() => expect(unassignTag).toHaveBeenCalledTimes(2));
    // Warm-up is gone in the engine; Peak-time's removal is refused.
    await act(async () => {
      refuseFirst(new Error("The library is busy"));
    });
    expect(screen.getByRole("button", { name: "Remove tag Peak-time" })).toBeInTheDocument();
    // Regression: the rollback restores the whole list as it was before the first click, Warm-up included.
    expect(screen.queryByRole("button", { name: "Remove tag Warm-up" })).toBeNull();
  });
});
