/**
 * The Match area (C14, C22, D13): one row of Playlists and Past matches, a step caption and the
 * search; a review takes the body below that row and has Pick playlists in the step bar to go back.
 *
 * Against the real area over a faked bridge: which tab opens and is remembered, how reviews are
 * opened (Review on a row, a match that finished for several playlists, Past matches, the
 * Inspector's link), that there is no Review tab, and the way back.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import type { ComponentProps } from "react";

import type { CleanPlaylists } from "../../../api/cuepointBridge.types";
import { ToastProvider } from "../../../components";
import { emitShellCommand } from "../../../components/shell/shellCommands";
import { ScaleProvider } from "../../../tokens/ScaleContext";
import { installMatchBridge, newWorld, removeMatchBridge, type MatchWorld } from "../../../test/matchHarness";
import { reviewTrack, run } from "../../../test/matchFixtures";
import type { CleanMatch } from "../useCleanMatch";
import { MatchArea } from "./MatchArea";
import { MATCH_TAB_STORAGE_KEY } from "./matchTab";
import { cleanPlaylistsState, cleanReviewState } from "../cleanLink";

type Fn = ReturnType<typeof vi.fn>;
type Props = ComponentProps<typeof MatchArea>;

const LOADED = { timeout: 3000 };

let bridge: Record<string, Fn>;
let world: MatchWorld;

function stubMatch(overrides: Partial<CleanMatch> = {}): CleanMatch {
  return {
    matching: false,
    running: null,
    jobId: null,
    label: null,
    progress: null,
    secondsLeft: null,
    ended: 0,
    started: 0,
    start: vi.fn(),
    resume: vi.fn(),
    stop: vi.fn(),
    ...overrides,
  };
}

function element(props: Props, entry?: { pathname: string; state: unknown }) {
  return (
    <ScaleProvider>
      <ToastProvider>
        <MemoryRouter initialEntries={entry ? [entry] : undefined}>
          <MatchArea {...props} />
        </MemoryRouter>
      </ToastProvider>
    </ScaleProvider>
  );
}

const COUNTS = {
  track_count: 40,
  not_matched: 0,
  waiting: 0,
  accepted: 40,
  rejected: 0,
  no_match: 0,
  unsaved: 0,
  running: null,
};

const PLAYLISTS: CleanPlaylists = {
  whole_library: { ...COUNTS, track_count: 100, waiting: 18 },
  playlists: [
    { id: 7, name: "Peak time", path: "Techno", ...COUNTS, waiting: 18 },
    { id: 8, name: "Closing", path: "", ...COUNTS, waiting: 3 },
    { id: 9, name: "Not yet", path: "", ...COUNTS, accepted: 0, not_matched: 40 },
  ],
};

function renderArea(overrides: Partial<Props> = {}, entry?: { pathname: string; state: unknown }) {
  const props: Props = {
    onHealthChanged: vi.fn(),
    match: stubMatch(),
    playlists: { data: PLAYLISTS, error: null, loading: false, reload: vi.fn() },
    onMatch: vi.fn(),
    ...overrides,
  };
  const view = render(element(props, entry));
  return { props, ...view, update: (next: Partial<Props>) => view.rerender(element({ ...props, ...next }, entry)) };
}

beforeEach(() => {
  localStorage.clear();
  world = newWorld();
  world.review = [reviewTrack(1, "to_check"), reviewTrack(2, "not_found"), reviewTrack(3, "matched")];
  bridge = installMatchBridge(world);
});

afterEach(() => {
  removeMatchBridge();
  vi.restoreAllMocks();
});

function stepNames() {
  return within(screen.getByRole("navigation", { name: "Match steps" }))
    .getAllByRole("listitem")
    .map((item) => item.textContent!.replace(/^(Done: )?\d?/, "").replace("›", "").trim());
}

const current = () => document.querySelector('[aria-current="step"]')?.textContent ?? null;

describe("the step bar (F2 B)", () => {
  it("has the four steps, opening on Pick playlists, with no sub-tabs", () => {
    renderArea();
    expect(screen.queryByRole("tablist")).toBeNull();
    expect(stepNames()).toEqual(["Pick playlists", "Match", "Check", "Sync and Reload Tag"]);
    expect(current()).toMatch(/Pick playlists/);
    expect(screen.getByRole("table", { name: /Your playlists/ })).toBeInTheDocument();
  });

  it("is on step 2 while a match runs", () => {
    renderArea({ match: stubMatch({ matching: true }) });
    expect(current()).toMatch(/Match/);
  });

  it("remembers Past matches, and opens on it again", () => {
    const { unmount } = renderArea();
    fireEvent.click(screen.getByRole("button", { name: "Past matches" }));
    expect(localStorage.getItem(MATCH_TAB_STORAGE_KEY)).toBe("past");
    unmount();
    renderArea();
    expect(screen.getByRole("button", { name: "Past matches" })).toHaveAttribute("aria-pressed", "true");
    expect(current()).toBeNull();
  });

  it("opens on the playlists when a tab that no longer exists was remembered", () => {
    localStorage.setItem(MATCH_TAB_STORAGE_KEY, "review");
    renderArea();
    expect(current()).toMatch(/Pick playlists/);
  });

  it("shows Past matches and returns from it with the same button or Pick playlists", () => {
    renderArea();
    const past = screen.getByRole("button", { name: "Past matches" });
    fireEvent.click(past);
    expect(past).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(past);
    expect(past).toHaveAttribute("aria-pressed", "false");
    expect(current()).toMatch(/Pick playlists/);
    fireEvent.click(past);
    fireEvent.click(screen.getByRole("button", { name: "Pick playlists" }));
    expect(current()).toMatch(/Pick playlists/);
  });

  it("opens the whole library's review from Check when none was open before", async () => {
    renderArea();
    fireEvent.click(screen.getByRole("button", { name: "Check" }));
    expect(await screen.findByRole("region", { name: "Review All tracks" }, LOADED)).toBeInTheDocument();
    expect(current()).toMatch(/Check/);
  });

  it("opens Check on To check only when Health says tracks wait, and on all tracks otherwise", async () => {
    const first = renderArea({ toCheck: 0 });
    fireEvent.click(screen.getByRole("button", { name: "Check" }));
    expect(await screen.findByRole("checkbox", { name: /^To check only/ }, LOADED)).not.toBeChecked();
    first.unmount();
    localStorage.clear();
    renderArea({ toCheck: null, focus: null });
    // Not yet known: nothing opened by itself; Check opens it plainly.
    fireEvent.click(screen.getByRole("button", { name: "Check" }));
    expect(await screen.findByRole("checkbox", { name: /^To check only/ }, LOADED)).not.toBeChecked();
  });

  it("returns to the review last checked with Check", async () => {
    renderArea();
    fireEvent.click(screen.getByRole("button", { name: /^Review Peak time/ }));
    await screen.findByRole("region", { name: "Review Peak time" }, LOADED);
    fireEvent.click(screen.getByRole("button", { name: "Pick playlists" }));
    expect(screen.queryByRole("region", { name: /^Review / })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Check" }));
    expect(await screen.findByRole("region", { name: "Review Peak time" }, LOADED)).toBeInTheDocument();
  });

  it("enables Sync and Reload Tag only in a review with a ticked track, and opens its Sync window", async () => {
    world.review = [reviewTrack(1, "matched"), reviewTrack(2, "not_found")];
    renderArea();
    expect(screen.getByRole("button", { name: "Sync and Reload Tag" })).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: /^Review Peak time/ }));
    await screen.findByRole("table", { name: /Every track of this playlist/ }, LOADED);
    await waitFor(() => expect(screen.getByRole("button", { name: "Sync and Reload Tag" })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "Sync and Reload Tag" }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    await waitFor(() => expect(current()).toMatch(/Sync and Reload Tag/));
  });

  it("opens the same Sync window on the menu's Sync to files…, and does nothing outside a review", async () => {
    world.review = [reviewTrack(1, "matched"), reviewTrack(2, "not_found")];
    renderArea();
    act(() => emitShellCommand("sync-to-files"));
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /^Review Peak time/ }));
    await screen.findByRole("table", { name: /Every track of this playlist/ }, LOADED);
    await waitFor(() => expect(screen.getByRole("button", { name: "Sync and Reload Tag" })).toBeEnabled());
    act(() => emitShellCommand("sync-to-files"));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });
});

describe("the two rows (D13, F2 B)", () => {
  it("holds the steps on the first row, and the search and the action on the second", () => {
    renderArea();
    const rows = document.querySelectorAll(".match-area__row");
    expect(rows).toHaveLength(2);
    expect(within(rows[0] as HTMLElement).getByRole("navigation", { name: "Match steps" })).toBeInTheDocument();
    expect(within(rows[0] as HTMLElement).getByRole("button", { name: "Past matches" })).toBeInTheDocument();
    expect(within(rows[1] as HTMLElement).getByLabelText("Filter playlists")).toBeInTheDocument();
    expect(within(rows[1] as HTMLElement).getByRole("button", { name: "Match ticked playlists" })).toBeInTheDocument();
  });

  it("puts the search at the left of the second row, where the Library's sits (C223)", async () => {
    renderArea();
    const row = screen.getByLabelText("Filter playlists").closest(".match-area__row")!;
    const search = screen.getByLabelText("Filter playlists").closest(".match-area__search")!;
    expect(Array.from(row.children).indexOf(search)).toBe(0);
    const css = (await import("./match.css?raw")).default;
    const rule = /\.match-area__search\s*\{([^}]*)\}/.exec(css)![1]!;
    expect(rule).not.toMatch(/margin-inline-start:\s*auto/);
  });

  it("filters the playlists with that one search", () => {
    renderArea();
    fireEvent.change(screen.getByLabelText("Filter playlists"), { target: { value: "peak" } });
    expect(screen.getByText("Peak time")).toBeInTheDocument();
    expect(screen.queryByText("Closing")).toBeNull();
  });

  it("has its own search on Past matches, and no step current", async () => {
    world.runs = [run({ job_id: "job-9", label: "Peak time" })];
    renderArea();
    fireEvent.click(screen.getByRole("button", { name: "Past matches" }));
    expect(screen.getByLabelText("Search past matches")).toBeInTheDocument();
    expect(screen.queryByLabelText("Filter playlists")).toBeNull();
    expect(current()).toBeNull();
  });

  it("has no old sub-tabs, back line or step caption", async () => {
    renderArea();
    fireEvent.click(screen.getByRole("button", { name: /^Review Peak time/ }));
    await screen.findByRole("region", { name: "Review Peak time" }, LOADED);
    expect(screen.queryByRole("tab")).toBeNull();
    expect(screen.queryByText(/^Step \d of 3/)).toBeNull();
    expect(document.querySelector(".match-area__back, .match-area__caption")).toBeNull();
    expect(screen.queryByRole("button", { name: /‹|Playlists$/ })).toBeNull();
  });
});

describe("Review on a row", () => {
  it("opens the playlist's tracks in place of the list, on step 3, with no search", async () => {
    renderArea();
    fireEvent.click(screen.getByRole("button", { name: /^Review Peak time/ }));
    expect(current()).toMatch(/Check/);
    // The search belongs to the lists; a review has its own selection.
    expect(screen.queryByLabelText("Filter playlists")).toBeNull();
    await screen.findByRole("table", { name: /Every track of this playlist/ }, LOADED);
    expect(bridge.getMatchReview).toHaveBeenCalledWith({ playlistId: 7, limit: 2000, order: "score" });
  });

  it("reads the whole library's matched tracks for its row", async () => {
    renderArea();
    fireEvent.click(screen.getByRole("button", { name: /^Review All tracks/ }));
    await screen.findByRole("table", { name: /Every track of this playlist/ }, LOADED);
    expect(bridge.getMatchReview).toHaveBeenCalledWith({ limit: 2000, order: "score" });
  });

  it("shows one review at a time: opening another replaces it", async () => {
    renderArea();
    fireEvent.click(screen.getByRole("button", { name: /^Review Peak time/ }));
    await screen.findByRole("region", { name: "Review Peak time" }, LOADED);
    fireEvent.click(screen.getByRole("button", { name: "Pick playlists" }));
    fireEvent.click(screen.getByRole("button", { name: /^Review Closing/ }));
    expect(screen.getAllByRole("region", { name: /^Review / })).toHaveLength(1);
    expect(screen.getByRole("region", { name: "Review Closing" })).toBeInTheDocument();
  });

  it("goes back with Pick playlists, and lands on the list, keeping its ticks", async () => {
    renderArea();
    fireEvent.click(screen.getByRole("checkbox", { name: "Match Closing" }));
    fireEvent.click(screen.getByRole("button", { name: /^Review Peak time/ }));
    await screen.findByRole("table", { name: /Every track of this playlist/ }, LOADED);
    fireEvent.click(screen.getByRole("button", { name: "Pick playlists" }));
    expect(screen.queryByRole("region", { name: /^Review / })).toBeNull();
    expect(current()).toMatch(/Pick playlists/);
    expect(screen.getByRole("checkbox", { name: "Match Closing" })).toBeChecked();
  });

  it("goes back to Past matches from a review", async () => {
    renderArea();
    fireEvent.click(screen.getByRole("button", { name: /^Review Peak time/ }));
    await screen.findByRole("region", { name: "Review Peak time" }, LOADED);
    fireEvent.click(screen.getByRole("button", { name: "Past matches" }));
    expect(screen.queryByRole("region", { name: /^Review / })).toBeNull();
    expect(screen.getByRole("button", { name: "Past matches" })).toHaveAttribute("aria-pressed", "true");
  });
});

describe("what is checked (the dropdown)", () => {
  it("names the playlist, lists All tracks and every playlist with tracks, and opens the one chosen", async () => {
    renderArea();
    fireEvent.click(screen.getByRole("button", { name: /^Review Peak time/ }));
    await screen.findByRole("region", { name: "Review Peak time" }, LOADED);
    const select = screen.getByRole("combobox", { name: "What is checked" });
    expect(select).toHaveValue("7");
    expect(within(select).getAllByRole("option").map((option) => option.textContent)).toEqual([
      "All tracks",
      "Peak time",
      "Closing",
      "Not yet",
    ]);
    fireEvent.change(select, { target: { value: "8" } });
    expect(await screen.findByRole("region", { name: "Review Closing" }, LOADED)).toBeInTheDocument();
    fireEvent.change(screen.getByRole("combobox", { name: "What is checked" }), { target: { value: "all" } });
    expect(await screen.findByRole("region", { name: "Review All tracks" }, LOADED)).toBeInTheDocument();
  });

  it("is left out of the review of a past run", async () => {
    world.runs = [run({ job_id: "job-9", label: "Peak time" })];
    renderArea();
    fireEvent.click(screen.getByRole("button", { name: "Past matches" }));
    fireEvent.click(await screen.findByRole("button", { name: /^Open/ }, LOADED));
    await screen.findByRole("region", { name: "Review Peak time" }, LOADED);
    expect(screen.queryByRole("combobox", { name: "What is checked" })).toBeNull();
    expect(screen.queryByText("What's left:")).toBeNull();
  });
});

describe("what's left (S5 A)", () => {
  const COUNTED: CleanPlaylists = {
    whole_library: { ...COUNTS, track_count: 300, not_matched: 29, waiting: 23, unsaved: 236, no_match: 12 },
    playlists: [{ id: 7, name: "Peak time", path: "Techno", ...COUNTS, not_matched: 4, waiting: 5, unsaved: 6, no_match: 0 }],
  };

  async function openWhole() {
    const view = renderArea({
      playlists: { data: COUNTED, error: null, loading: false, reload: vi.fn() },
      importedAt: new Date(Date.now() - 3 * 86_400_000).toISOString(),
    });
    fireEvent.click(screen.getByRole("button", { name: /^Review All tracks/ }));
    await screen.findByRole("region", { name: "Review All tracks" }, LOADED);
    return view;
  }

  it("reads the counts of the whole library, with when it was imported", async () => {
    await openWhole();
    expect(screen.getByText("What's left:")).toBeInTheDocument();
    for (const name of ["29 not looked up yet", "23 to check", "236 ready to sync", "12 no match"]) {
      expect(await screen.findByRole("button", { name }, LOADED)).toBeInTheDocument();
    }
    expect(screen.getByText("Last import 3 days ago")).toBeInTheDocument();
  });

  it("reads the playlist's own counts, and a zero is not a button", async () => {
    renderArea({ playlists: { data: COUNTED, error: null, loading: false, reload: vi.fn() } });
    fireEvent.click(screen.getByRole("button", { name: /^Review Peak time/ }));
    await screen.findByRole("region", { name: "Review Peak time" }, LOADED);
    expect(screen.getByRole("button", { name: "4 not looked up yet" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /no match/ })).toBeNull();
    expect(screen.getByText("0").closest(".match-left__item")).toHaveTextContent("0 no match");
  });

  it("goes to the playlists with the whole library ticked from not looked up yet", async () => {
    await openWhole();
    fireEvent.click(screen.getByRole("button", { name: "29 not looked up yet" }));
    expect(current()).toMatch(/Pick playlists/);
    expect(screen.getByRole("checkbox", { name: "Match All tracks" })).toBeChecked();
  });

  it("ticks that playlist from its own not looked up yet", async () => {
    renderArea({ playlists: { data: COUNTED, error: null, loading: false, reload: vi.fn() } });
    fireEvent.click(screen.getByRole("button", { name: /^Review Peak time/ }));
    await screen.findByRole("region", { name: "Review Peak time" }, LOADED);
    fireEvent.click(screen.getByRole("button", { name: "4 not looked up yet" }));
    expect(screen.getByRole("checkbox", { name: "Match Peak time" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Match All tracks" })).not.toBeChecked();
  });

  it("opens the same review on To check only from to check", async () => {
    await openWhole();
    expect(screen.getByRole("checkbox", { name: /^To check only/ })).not.toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "23 to check" }));
    expect(await screen.findByRole("checkbox", { name: /^To check only/ }, LOADED)).toBeChecked();
  });

  it("opens the review on the tracks with no match from no match, and unticking shows them all", async () => {
    await openWhole();
    fireEvent.click(screen.getByRole("button", { name: "12 no match" }));
    const box = await screen.findByRole("checkbox", { name: /^No match only/ }, LOADED);
    expect(box).toBeChecked();
    expect(box.closest("label")).toHaveTextContent("No match only (1)");
    expect(screen.getAllByRole("row").filter((row) => row.hasAttribute("data-track-id"))).toHaveLength(1);
    fireEvent.click(box);
    expect(await screen.findByRole("checkbox", { name: /^To check only/ })).not.toBeChecked();
    expect(screen.getAllByRole("row").filter((row) => row.hasAttribute("data-track-id"))).toHaveLength(3);
  });

  it("opens the Sync window from ready to sync when something is ticked", async () => {
    world.review = [reviewTrack(1, "matched"), reviewTrack(2, "not_found")];
    await openWhole();
    await waitFor(() => expect(screen.getByRole("button", { name: "Sync and Reload Tag" })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "236 ready to sync" }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });
});

describe("Match", () => {
  it("passes what is ticked up to the page, which starts the run", () => {
    const { props } = renderArea();
    fireEvent.click(screen.getByRole("checkbox", { name: "Match Peak time" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Match Closing" }));
    fireEvent.click(screen.getByRole("button", { name: "Match ticked playlists" }));
    expect(props.onMatch).toHaveBeenCalledWith({ whole: false, playlists: [PLAYLISTS.playlists[0], PLAYLISTS.playlists[1]] });
  });

  it("does not match on the menu's Match ticked playlists while a review is open", async () => {
    const { props } = renderArea();
    fireEvent.click(screen.getByRole("checkbox", { name: "Match Peak time" }));
    fireEvent.click(screen.getByRole("button", { name: /^Review Peak time/ }));
    await screen.findByRole("table", { name: /Every track of this playlist/ }, LOADED);
    act(() => emitShellCommand("match-ticked"));
    expect(props.onMatch).not.toHaveBeenCalled();
  });
});

describe("a review opened from the page", () => {
  it("opens the first playlist a match finished on, once per opening", async () => {
    const opening = {
      token: "a",
      targets: [
        { playlistId: 7, name: "Peak time" },
        { playlistId: 8, name: "Closing" },
      ],
    };
    const onReviewOpened = vi.fn();
    const { update } = renderArea({ reviewOpening: opening, onReviewOpened });
    expect(await screen.findByRole("region", { name: "Review Peak time" }, LOADED)).toBeInTheDocument();
    expect(onReviewOpened).toHaveBeenCalledTimes(1);
    // Used once: going back and coming back to the area does not open it again.
    fireEvent.click(screen.getByRole("button", { name: "Pick playlists" }));
    update({ reviewOpening: opening });
    expect(screen.queryByRole("region", { name: /^Review / })).toBeNull();
    await waitFor(() => expect(onReviewOpened).toHaveBeenCalledTimes(1));
  });

  it("opens the whole library's review for a whole-library match", async () => {
    renderArea({ reviewOpening: { token: "w", targets: [{ playlistId: null, name: "All tracks" }] } });
    expect(await screen.findByRole("region", { name: "Review All tracks" }, LOADED)).toBeInTheDocument();
  });
});

describe("Past matches", () => {
  it("opens a run's review from its row, all of its tracks", async () => {
    world.runs = [run({ job_id: "job-9", label: "Peak time" })];
    renderArea();
    fireEvent.click(screen.getByRole("button", { name: "Past matches" }));
    fireEvent.click(await screen.findByRole("button", { name: /^Open/ }, LOADED));
    expect(await screen.findByRole("region", { name: "Review Peak time" }, LOADED)).toBeInTheDocument();
    await screen.findByRole("table", { name: /Every track of this playlist/ }, LOADED);
    expect(bridge.getMatchReview).toHaveBeenCalledWith({ jobId: "job-9", limit: 2000, order: "score" });
  });
});

describe("the Inspector's link", () => {
  it("opens the library's review with that track's panel", async () => {
    renderArea({ focus: { token: "t", trackId: 3 } });
    expect(await screen.findByRole("region", { name: "Review All tracks" }, LOADED)).toBeInTheDocument();
    const panel = await screen.findByRole("complementary", { name: /^Candidates for / }, LOADED);
    expect(within(panel).getByText("2 of 3")).toBeInTheDocument(); // lowest match first: the track with no match is last
  });
});

describe("what the page is told", () => {
  it("says which tab is open, and whether a review's panel is", async () => {
    const onViewChange = vi.fn();
    renderArea({ onViewChange });
    expect(onViewChange).toHaveBeenLastCalledWith({ tab: "playlists", panelOpen: false });
    fireEvent.click(screen.getByRole("button", { name: /^Review Peak time/ }));
    expect(onViewChange).toHaveBeenLastCalledWith({ tab: "review", panelOpen: false });
    const row = (await screen.findAllByRole("row", undefined, LOADED)).find((entry) => entry.hasAttribute("data-track-id"))!;
    fireEvent.click(row);
    await waitFor(() => expect(onViewChange).toHaveBeenLastCalledWith({ tab: "review", panelOpen: true }));
  });
});

describe("opening on the tracks to check (D17)", () => {
  it("opens the whole library's review on To check only when tracks wait, and only once", async () => {
    const { update } = renderArea({ toCheck: 5 });
    expect(await screen.findByRole("region", { name: "Review All tracks" }, LOADED)).toBeInTheDocument();
    expect(await screen.findByRole("checkbox", { name: /^To check only/ }, LOADED)).toBeChecked();
    // Back to the list: it does not jump into the review again.
    fireEvent.click(screen.getByRole("button", { name: "Pick playlists" }));
    update({ toCheck: 6 });
    expect(screen.queryByRole("region", { name: /^Review / })).toBeNull();
  });

  it("stays on the playlists when nothing waits", async () => {
    renderArea({ toCheck: 0 });
    await screen.findByText("Peak time");
    expect(screen.queryByRole("region", { name: /^Review / })).toBeNull();
  });

  it("waits for Health: nothing opens while the count is not known", async () => {
    renderArea({ toCheck: null });
    await screen.findByText("Peak time");
    expect(screen.queryByRole("region", { name: /^Review / })).toBeNull();
  });
});

describe("review follow-ups (batch 2 review)", () => {
  const COUNTED: CleanPlaylists = {
    whole_library: { ...COUNTS, track_count: 300, not_matched: 29, waiting: 23, unsaved: 236, no_match: 12 },
    playlists: [{ id: 7, name: "Peak time", path: "Techno", ...COUNTS, not_matched: 4, waiting: 5, unsaved: 6, no_match: 0 }],
  };
  const withData = (data: CleanPlaylists) => ({ data, error: null, loading: false, reload: vi.fn() });

  it("does not go back to a past run that was deleted: Check opens the whole library", async () => {
    world.runs = [run({ job_id: "job-9", label: "Peak time" })];
    renderArea();
    fireEvent.click(screen.getByRole("button", { name: "Past matches" }));
    fireEvent.click(await screen.findByRole("button", { name: /^Open/ }, LOADED));
    await screen.findByRole("region", { name: "Review Peak time" }, LOADED);
    // The review is left (Pick playlists), then the run is deleted from Past matches.
    fireEvent.click(screen.getByRole("button", { name: "Pick playlists" }));
    fireEvent.click(screen.getByRole("button", { name: "Past matches" }));
    fireEvent.click(await screen.findByRole("button", { name: /^More for / }, LOADED));
    fireEvent.click(screen.getByRole("menuitem", { name: "Delete…" }));
    const dialog = await screen.findByRole("dialog", { name: "Delete this past match?" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(bridge.deleteMatchJobs).toHaveBeenCalled(), LOADED);
    fireEvent.click(await screen.findByRole("button", { name: "Pick playlists" }));
    fireEvent.click(screen.getByRole("button", { name: "Check" }));
    expect(await screen.findByRole("region", { name: "Review All tracks" }, LOADED)).toBeInTheDocument();
    expect(bridge.getMatchReview).not.toHaveBeenLastCalledWith({ jobId: "job-9", limit: 2000, order: "score" });
  });

  it("does not go back to a playlist that is gone after a reimport: Check opens the whole library", async () => {
    const view = renderArea();
    fireEvent.click(screen.getByRole("button", { name: /^Review Peak time/ }));
    await screen.findByRole("region", { name: "Review Peak time" }, LOADED);
    fireEvent.click(screen.getByRole("button", { name: "Pick playlists" }));
    view.update({ playlists: withData({ ...PLAYLISTS, playlists: PLAYLISTS.playlists.filter((entry) => entry.id !== 7) }) });
    fireEvent.click(screen.getByRole("button", { name: "Check" }));
    expect(await screen.findByRole("region", { name: "Review All tracks" }, LOADED)).toBeInTheDocument();
  });

  it("names the review in the dropdown when its playlist is not in the list", async () => {
    const view = renderArea();
    fireEvent.click(screen.getByRole("button", { name: /^Review Peak time/ }));
    await screen.findByRole("region", { name: "Review Peak time" }, LOADED);
    view.update({ playlists: withData({ ...PLAYLISTS, playlists: PLAYLISTS.playlists.filter((entry) => entry.id !== 7) }) });
    const select = screen.getByRole("combobox", { name: "What is checked" });
    expect(select).toHaveValue("7");
    expect(within(select).getByRole("option", { name: "Peak time" })).toBeInTheDocument();
  });

  it("clears the playlists filter on not looked up yet, so the ticked playlist is shown", async () => {
    renderArea({ playlists: withData(COUNTED) });
    fireEvent.change(screen.getByRole("searchbox", { name: "Filter playlists" }), { target: { value: "Peak" } });
    fireEvent.click(screen.getByRole("button", { name: /^Review Peak time/ }));
    await screen.findByRole("region", { name: "Review Peak time" }, LOADED);
    fireEvent.click(screen.getByRole("button", { name: "4 not looked up yet" }));
    expect(screen.getByRole("searchbox", { name: "Filter playlists" })).toHaveValue("");
  });

  it("shows ready to sync as plain text while nothing is ticked, and as a button once something is", async () => {
    world.review = [reviewTrack(1, "to_check", { ticked: false }), reviewTrack(2, "not_found", { ticked: false })];
    renderArea({ playlists: withData(COUNTED) });
    fireEvent.click(screen.getByRole("button", { name: /^Review Peak time/ }));
    await screen.findByRole("table", { name: /Every track of this playlist/ }, LOADED);
    expect(screen.getByText("6").closest(".match-left__item")).toHaveTextContent("6 ready to sync");
    expect(screen.queryByRole("button", { name: "6 ready to sync" })).toBeNull();
  });

  it("says why Sync and Reload Tag is greyed", () => {
    renderArea();
    expect(screen.getByRole("button", { name: "Sync and Reload Tag" })).toBeDisabled();
    expect(screen.getByTitle("Tick tracks in a review to sync")).toBeInTheDocument();
  });
});

describe("a review or the list asked for by a link (Get started guide)", () => {
  it("opens that playlist's review, even when tracks wait somewhere else", async () => {
    renderArea({ toCheck: 5 }, { pathname: "/clean", state: cleanReviewState(8, "Closing") });
    expect(await screen.findByRole("region", { name: "Review Closing" }, LOADED)).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Review All tracks" })).toBeNull();
    expect(bridge.getMatchReview).toHaveBeenCalledWith({ playlistId: 8, limit: 2000, order: "score" });
    // Once only: the way back to the list stays on the list.
    fireEvent.click(screen.getByRole("button", { name: "Pick playlists" }));
    expect(screen.queryByRole("region", { name: /^Review / })).toBeNull();
  });

  it("opens Playlists, and not the review of what waits, when asked for the list", async () => {
    renderArea({ toCheck: 5 }, { pathname: "/clean", state: cleanPlaylistsState() });
    await screen.findByText("Peak time");
    expect(screen.queryByRole("region", { name: /^Review / })).toBeNull();
  });
});
