/**
 * Regression (W3): a re-read of the review that was asked before a tick lands after it.
 *
 * `useMatchReview` patches a tick in place, then a re-read already on its way (a match ended, a
 * candidate was used, Sync wrote files) answers with the rows as they were before the tick and
 * replaces the table. Nothing reads again after the tick, so the row and the "N ticked" count say
 * the opposite of what the engine holds, and Sync (which asks the engine for the ticked ids) then
 * writes a track the table shows unticked.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ComponentProps } from "react";

import { ToastProvider } from "../../../components";
import { ScaleProvider } from "../../../tokens/ScaleContext";
import { installMatchBridge, newWorld, removeMatchBridge, type MatchWorld } from "../../../test/matchHarness";
import { reviewTrack } from "../../../test/matchFixtures";

vi.mock("./SyncPlaylistDialog", () => ({ SyncPlaylistDialog: () => null }));

import { ReviewTab } from "./ReviewTab";

let bridge: Record<string, ReturnType<typeof vi.fn>>;
let world: MatchWorld;

beforeEach(() => {
  localStorage.clear();
  world = newWorld();
  world.review = [reviewTrack(1, "matched"), reviewTrack(2, "matched"), reviewTrack(3, "matched")];
  bridge = installMatchBridge(world);
});

afterEach(() => {
  removeMatchBridge();
  vi.restoreAllMocks();
});

function tab(version: number) {
  const props: ComponentProps<typeof ReviewTab> = {
    source: { playlistId: 7 },
    name: "hJ",
    version,
    matching: false,
    onChanged: vi.fn(),
  };
  return (
    <ScaleProvider>
      <ToastProvider>
        <ReviewTab {...props} />
      </ToastProvider>
    </ScaleProvider>
  );
}

describe("W: a re-read asked before a tick, answered after it", () => {
  it("leaves the row saying what the engine holds", async () => {
    const view = render(tab(0));
    await screen.findByRole("table", undefined, { timeout: 3000 });
    const box = () => screen.getByRole("checkbox", { name: "Sync Track 2 · Artist 2" });
    expect(box()).toBeChecked();

    // A match ends (or a choice is made): the table is read again, and that read is slow.
    const before = world.review.map((row) => ({ ...row }));
    let answer: (value: unknown) => void = () => undefined;
    const original = bridge.getMatchReview.getMockImplementation()! as (params?: unknown) => Promise<unknown>;
    bridge.getMatchReview.mockImplementation((params?: { tickedIds?: boolean }) => {
      if (params?.tickedIds) return original(params);
      // The engine reads the rows as they are now, before the tick below.
      const snapshot = original(params);
      return new Promise((resolve) => {
        answer = () => resolve(snapshot);
      });
    });
    view.rerender(tab(1));

    // Meanwhile the person unticks track 2; the engine takes it.
    fireEvent.click(box());
    await waitFor(() => expect(bridge.setMatchTicks).toHaveBeenCalledWith({ ticked: false, track_ids: [2] }));
    await waitFor(() => expect(world.review.find((row) => row.track_id === 2)!.ticked).toBe(false));
    expect(before.find((row) => row.track_id === 2)!.ticked).toBe(true);
    expect(box()).not.toBeChecked();

    // The slow read lands with the rows from before the tick.
    await act(async () => {
      answer(undefined);
    });
    await waitFor(() => expect(document.querySelector(".review__facts")).toBeTruthy());

    // Regression: the row says ticked (and will be synced) while the engine holds it unticked, or the reverse.
    expect(box()).not.toBeChecked();
  });
});
