/**
 * Regression (W2): One at a time under "To check only", the last track that waits.
 *
 * Match opens a review on "To check only" when tracks wait (D17). Using a match on a track moves the
 * panel to the next one that waits. On the last one there is no next: the decided row leaves the
 * filtered list after the re-read, but the panel stays open on a stale copy of it.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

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
  world.review = [reviewTrack(1, "to_check", { ticked: false }), reviewTrack(2, "matched")];
  bridge = installMatchBridge(world);
});

afterEach(() => {
  removeMatchBridge();
  vi.restoreAllMocks();
});

function rowOf(id: number): HTMLElement {
  const row = screen.getAllByRole("row").find((entry) => entry.getAttribute("data-track-id") === String(id));
  if (!row) throw new Error(`no row for track ${id}`);
  return row;
}

describe("W: Use this match on the last track to check, under To check only", () => {
  it("does not leave the panel open on a track the list no longer holds", async () => {
    render(
      <ScaleProvider>
        <ToastProvider>
          <ReviewTab source={{ playlistId: 7 }} name="hJ" version={0} matching={false} onChanged={vi.fn()} initialShow="to_check" />
        </ToastProvider>
      </ScaleProvider>,
    );
    await screen.findByRole("table", undefined, { timeout: 3000 });
    fireEvent.click(rowOf(1));
    const panel = await screen.findByRole("complementary", { name: /^Candidates for / });
    await within(panel).findByRole("radiogroup", { name: "Beatport candidates" });
    await userEvent.click(within(panel).getByRole("button", { name: "Use this match" }));
    expect(bridge.decideMatch).toHaveBeenCalledWith(expect.objectContaining({ decision: "accept", track_id: 1 }));
    // The re-read: track 1 is now Confirmed, so "To check only" lists nothing.
    await waitFor(() => expect(screen.queryAllByRole("row").filter((r) => r.hasAttribute("data-track-id"))).toHaveLength(0));
    // Regression: the panel is still open on the decided track, as "1 of 0", saying it is still to check.
    const still = screen.queryByRole("complementary", { name: /^Candidates for / });
    const position = still?.querySelector(".review-panel__position")?.textContent ?? null;
    expect(position, `panel still open at "${position}"`).toBeNull();
    // Both facts in one sentence of the live region: the second must not replace the first.
    const live = document.querySelector(".review__live");
    expect(live).toHaveTextContent(/Using this match for .*it will be synced\. Nothing left to check\./);
  });

  it("the stale panel offers Use this match again, so the decided track is decided twice", async () => {
    render(
      <ScaleProvider>
        <ToastProvider>
          <ReviewTab source={{ playlistId: 7 }} name="hJ" version={0} matching={false} onChanged={vi.fn()} initialShow="to_check" />
        </ToastProvider>
      </ScaleProvider>,
    );
    await screen.findByRole("table", undefined, { timeout: 3000 });
    fireEvent.click(rowOf(1));
    const panel = await screen.findByRole("complementary", { name: /^Candidates for / });
    await within(panel).findByRole("radiogroup", { name: "Beatport candidates" });
    await userEvent.click(within(panel).getByRole("button", { name: "Use this match" }));
    await waitFor(() => expect(screen.queryAllByRole("row").filter((r) => r.hasAttribute("data-track-id"))).toHaveLength(0));
    const use = within(panel).queryByRole("button", { name: "Use this match" });
    if (use && !(use as HTMLButtonElement).disabled) await userEvent.click(use);
    // Regression: a second accept is sent for a track already confirmed.
    expect(bridge.decideMatch).toHaveBeenCalledTimes(1);
  });
});
