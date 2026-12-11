/**
 * The Playlists view's Match button while Beatport is signed out (F4 B), and a tick asked for from
 * the review's "not looked up yet" (S5 A).
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import type { ComponentProps } from "react";

import type { CleanPlaylistCounts, CleanPlaylists } from "../../../api/cuepointBridge.types";
import { emitShellCommand } from "../../../components/shell/shellCommands";
import { PlaylistsView } from "./PlaylistsView";

type Props = ComponentProps<typeof PlaylistsView>;

const COUNTS: CleanPlaylistCounts = {
  track_count: 40,
  not_matched: 40,
  waiting: 0,
  accepted: 0,
  rejected: 0,
  no_match: 0,
  unsaved: 0,
  running: null,
};

const DATA: CleanPlaylists = {
  whole_library: { ...COUNTS, track_count: 100 },
  playlists: [
    { id: 1, name: "Peak time", path: "", ...COUNTS, synced: false, synced_at: null },
    { id: 2, name: "Warmup", path: "", ...COUNTS, synced: false, synced_at: null },
  ],
};

afterEach(() => {
  document.querySelectorAll('[data-testid="action-host"]').forEach((node) => node.remove());
});

function renderView(overrides: Partial<Props> = {}) {
  const host = document.createElement("div");
  host.setAttribute("data-testid", "action-host");
  document.body.append(host);
  const props: Props = { data: DATA, onMatch: vi.fn(), onReview: vi.fn(), actionHost: host, ...overrides };
  return { props, ...render(<PlaylistsView {...props} />) };
}

describe("Match while signed out", () => {
  it("signs in on the menu's Match ticked playlists, unless the sign-in window is already open", () => {
    const onSignIn = vi.fn();
    const { props, rerender } = renderView({ signedIn: false, onSignIn });
    act(() => emitShellCommand("match-ticked"));
    expect(onSignIn).toHaveBeenCalledTimes(1);
    expect(props.onMatch).not.toHaveBeenCalled();
    rerender(<PlaylistsView {...props} signedIn={false} onSignIn={onSignIn} signInBusy />);
    act(() => emitShellCommand("match-ticked"));
    expect(onSignIn).toHaveBeenCalledTimes(1);
  });

  it("reads Sign in to match, enabled with nothing ticked, and signs in instead of matching", () => {
    const onSignIn = vi.fn();
    const { props } = renderView({ signedIn: false, onSignIn });
    expect(screen.queryByRole("button", { name: "Match ticked playlists" })).toBeNull();
    const button = screen.getByRole("button", { name: "Sign in to match" });
    expect(button).toBeEnabled();
    fireEvent.click(button);
    expect(onSignIn).toHaveBeenCalledTimes(1);
    expect(props.onMatch).not.toHaveBeenCalled();
  });

  it("waits while the sign-in window is open, and says when it could not open", () => {
    renderView({ signedIn: false, onSignIn: vi.fn(), signInBusy: true, signInProblem: "Could not open the Beatport sign-in." });
    expect(screen.getByRole("button", { name: "Sign in to match" })).toBeDisabled();
    expect(screen.getByRole("alert")).toHaveTextContent("Could not open the Beatport sign-in.");
  });

  it("keeps today's Match when signed in or not known", () => {
    for (const signedIn of [true, null] as const) {
      const { props, unmount } = renderView({ signedIn });
      expect(screen.queryByRole("button", { name: "Sign in to match" })).toBeNull();
      expect(screen.getByRole("button", { name: "Match ticked playlists" })).toBeDisabled();
      fireEvent.click(screen.getByRole("checkbox", { name: "Match Warmup" }));
      fireEvent.click(screen.getByRole("button", { name: "Match ticked playlists" }));
      expect(props.onMatch).toHaveBeenCalledTimes(1);
      unmount();
      document.querySelectorAll('[data-testid="action-host"]').forEach((node) => node.remove());
    }
  });
});

describe("a tick asked for", () => {
  it("ticks that playlist, once per token", () => {
    const { rerender, props } = renderView({ tickRequest: { playlistId: 2, token: "a" } });
    expect(screen.getByRole("checkbox", { name: "Match Warmup" })).toBeChecked();
    // The person unticks it: the same request does not tick it again.
    fireEvent.click(screen.getByRole("checkbox", { name: "Match Warmup" }));
    rerender(<PlaylistsView {...props} tickRequest={{ playlistId: 2, token: "a" }} />);
    expect(screen.getByRole("checkbox", { name: "Match Warmup" })).not.toBeChecked();
    rerender(<PlaylistsView {...props} tickRequest={{ playlistId: 1, token: "b" }} />);
    expect(screen.getByRole("checkbox", { name: "Match Peak time" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Match Warmup" })).not.toBeChecked();
  });

  it("ticks the whole library for null", () => {
    renderView({ tickRequest: { playlistId: null, token: "w" } });
    expect(screen.getByRole("checkbox", { name: "Match All tracks" })).toBeChecked();
  });
});
