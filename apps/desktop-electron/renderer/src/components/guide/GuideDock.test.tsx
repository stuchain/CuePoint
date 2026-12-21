/**
 * The guide's doors (GuideDock): where Match, Open the review, Show me and Hide go, with the
 * panel's own reads stubbed so each test is about the wiring.
 */
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { CleanPlaylistStatus } from "../../api/cuepointBridge.types";
import { cleanReviewOpening } from "../../screens/clean/cleanLink";
import { setCleanMatchInView } from "../../screens/clean/match/matchDone";
import { ToastProvider } from "../Toast";
import { GuideDock } from "./GuideDock";
import { resetGuideForTests, useGuideOpen } from "./guideState";
import { buildGuideSteps, guideDoneCount, type GuideState } from "./guideSteps";
import { endShowMe, useShowMe } from "./spotlightTargets";
import type { GuideProgress } from "./useGuideProgress";

const ROW: CleanPlaylistStatus = {
  id: 3,
  name: "Sunset",
  path: "",
  track_count: 28,
  not_matched: 17,
  waiting: 0,
  accepted: 11,
  rejected: 0,
  no_match: 0,
  unsaved: 0,
  running: null,
};

let progress: GuideProgress;
vi.mock("./useGuideProgress", () => ({ useGuideProgress: () => progress }));

function progressFor(patch: Partial<GuideState>): GuideProgress {
  const steps = buildGuideSteps({
    trackCount: 300,
    signedIn: true,
    chosenPlaylist: 3,
    matchedInChosen: 0,
    toCheckInChosen: null,
    syncedFiles: null,
    syncedAny: false,
    seenInRekordbox: false,
    skipped: new Set(),
    ...patch,
  });
  return {
    steps,
    doneCount: guideDoneCount(steps),
    data: { hidden: false, skipped: [], playlist: null, seen: false, synced: null, done: false },
    chosen: { id: 3, name: "Sunset", trackCount: 28, withoutKey: 17 },
    playlists: [{ id: 3, name: "Sunset", trackCount: 28, withoutKey: 17 }],
    toCheck: patch.toCheckInChosen ?? null,
    chosenRow: ROW,
    whole: { ...ROW, track_count: 300, not_matched: 200 },
  } as unknown as GuideProgress;
}

function Probe() {
  const location = useLocation();
  const asked = useShowMe();
  const opening = cleanReviewOpening(location);
  return (
    <>
      <span data-testid="path">{location.pathname}</span>
      <span data-testid="target">{opening ? (opening.target ? JSON.stringify(opening.target) : "playlists") : "none"}</span>
      <span data-testid="open">{String(useGuideOpen())}</span>
      <span data-testid="asked">{asked ? `${asked.step}:${JSON.stringify(asked.state ?? null)}` : "none"}</span>
    </>
  );
}

function renderDock() {
  return render(
    <ToastProvider>
      <MemoryRouter initialEntries={["/library"]}>
        <GuideDock />
        <Probe />
      </MemoryRouter>
    </ToastProvider>,
  );
}

let bridge: Record<string, ReturnType<typeof vi.fn>>;

beforeEach(() => {
  localStorage.clear();
  resetGuideForTests();
  bridge = {
    startCleanMatch: vi.fn().mockResolvedValue({ job_id: "m1", id: "m1", planned: 17, excluded: 0, selected: 17 }),
    getJob: vi.fn().mockResolvedValue({ id: "m1", state: "running" }),
    listJobs: vi.fn().mockResolvedValue({ jobs: [], active_count: 0 }),
  };
  (window as unknown as { cuepoint?: unknown }).cuepoint = bridge;
});

afterEach(() => {
  setCleanMatchInView(false);
  act(() => endShowMe());
  delete (window as unknown as { cuepoint?: unknown }).cuepoint;
  localStorage.clear();
  resetGuideForTests();
});

describe("Match this playlist", () => {
  it("starts the match as Clean does, under the playlist's name, then opens Clean's Playlists", async () => {
    progress = progressFor({ matchedInChosen: 0 });
    renderDock();
    await userEvent.click(screen.getByRole("button", { name: "Match this playlist" }));
    await waitFor(() => expect(bridge.startCleanMatch).toHaveBeenCalledTimes(1));
    const request = bridge.startCleanMatch.mock.calls[0]![0] as { label: string; rematch: boolean };
    expect(request.label).toBe("Sunset");
    expect(request.rematch).toBe(false);
    await waitFor(() => expect(screen.getByTestId("path")).toHaveTextContent("/clean"));
    // The Playlists list, not the review of what waits.
    expect(screen.getByTestId("target")).toHaveTextContent("playlists");
  });

  it("opens the playlist's review when the run ends on Clean's Match", async () => {
    setCleanMatchInView(true);
    bridge.getJob.mockResolvedValue({ id: "m1", state: "succeeded" });
    bridge.getMatchJobs = vi.fn().mockResolvedValue({ jobs: [{ job_id: "m1", found: 10, waiting: 7, not_found: 0, search_failed: 0 }] });
    progress = progressFor({ matchedInChosen: 0 });
    renderDock();
    await userEvent.click(screen.getByRole("button", { name: "Match this playlist" }));
    await waitFor(() => expect(screen.getByTestId("target")).toHaveTextContent('"name":"Sunset"'));
  });

  it("signed out, reads Sign in to match and signs in instead of starting a match (G2)", async () => {
    bridge.getBeatportAuth = vi.fn().mockResolvedValue({ state: "signed_out" });
    bridge.beatportSignIn = vi.fn().mockResolvedValue(undefined);
    progress = progressFor({ matchedInChosen: 0 });
    renderDock();
    await userEvent.click(await screen.findByRole("button", { name: "Sign in to match" }));
    expect(bridge.beatportSignIn).toHaveBeenCalledTimes(1);
    expect(bridge.startCleanMatch).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Match this playlist" })).toBeNull();
  });

  it("waits while the sign-in opens and says when it could not open (G3)", async () => {
    bridge.getBeatportAuth = vi.fn().mockResolvedValue({ state: "signed_out" });
    let fail: (cause: Error) => void = () => undefined;
    bridge.beatportSignIn = vi.fn(
      () =>
        new Promise<void>((_, reject) => {
          fail = reject;
        }),
    );
    progress = progressFor({ matchedInChosen: 0 });
    renderDock();
    const button = await screen.findByRole("button", { name: "Sign in to match" });
    await userEvent.click(button);
    await waitFor(() => expect(button).toBeDisabled());
    await act(async () => {
      fail(new Error("no window"));
    });
    await waitFor(() => expect(button).not.toBeDisabled());
    expect(await screen.findByRole("alert")).toHaveTextContent(/could not open the Beatport sign-in/i);
  });

  it("stays where it is when the engine refuses", async () => {
    bridge.startCleanMatch.mockRejectedValue(new Error("busy"));
    progress = progressFor({ matchedInChosen: 0 });
    renderDock();
    await userEvent.click(screen.getByRole("button", { name: "Match this playlist" }));
    await waitFor(() => expect(bridge.startCleanMatch).toHaveBeenCalled());
    expect(screen.getByTestId("path")).toHaveTextContent("/library");
  });
});

describe("steps 4 and 5 reach what they name", () => {
  it("Open the review opens the chosen playlist's review in Clean", async () => {
    progress = progressFor({ matchedInChosen: 11, toCheckInChosen: 2 });
    renderDock();
    await userEvent.click(screen.getByRole("button", { name: "Open the review" }));
    expect(screen.getByTestId("path")).toHaveTextContent("/clean");
    expect(screen.getByTestId("target")).toHaveTextContent('{"playlistId":3,"name":"Sunset"}');
  });

  it("Show me on step 4 asks for the page opened on that review", async () => {
    progress = progressFor({ matchedInChosen: 11, toCheckInChosen: 2 });
    renderDock();
    await userEvent.click(screen.getByRole("button", { name: "Show me" }));
    expect(screen.getByTestId("asked").textContent).toMatch(/^check:.*"playlistId":3/);
  });

  it("Show me on step 5 does too", async () => {
    progress = progressFor({ matchedInChosen: 11, toCheckInChosen: 0 });
    renderDock();
    await userEvent.click(screen.getByRole("button", { name: "Show me" }));
    expect(screen.getByTestId("asked").textContent).toMatch(/^sync:.*"playlistId":3/);
  });

  it("Show me on step 3 asks for Match › Playlists", async () => {
    progress = progressFor({ matchedInChosen: 0 });
    renderDock();
    await userEvent.click(screen.getByRole("button", { name: "Show me" }));
    expect(screen.getByTestId("asked").textContent).toMatch(/^match:.*cuepointCleanReview":"playlists"/);
  });
});

describe("Hide and Skip all", () => {
  it("Skip all with a library puts the panel away too", async () => {
    progress = progressFor({ matchedInChosen: 0 });
    renderDock();
    await userEvent.click(screen.getByRole("button", { name: "Skip all, I know CuePoint" }));
    expect(screen.getByTestId("open")).toHaveTextContent("false");
    expect(JSON.parse(localStorage.getItem("cuepoint-guide")!).skipped).toEqual([
      "sign-in",
      "match",
      "check",
      "sync",
      "rekordbox",
    ]);
  });
});
