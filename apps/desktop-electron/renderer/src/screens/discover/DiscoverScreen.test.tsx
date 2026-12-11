/**
 * The Discover page (DISCOVER-10).
 *
 * The specification's component tests, against the real page over a faked
 * bridge whose every answer is the engine's own (`discoverPage.fixture.json`,
 * produced by `test_discover_page_fixture.py`):
 * - the three tabs (FLW-15): New dig, Results with its past searches, Wantlist;
 * - a search's tracks with the ones in the library hidden and shown;
 * - the wantlist's filters;
 * - every Beatport token state, and the lookup prompt;
 * - the actions, always shown, and what each does;
 * - artist and label names as plain text, their pages in the row menu (C196);
 * - rows from Beatport are not library rows: double-click does nothing and the
 *   Inspector shows its empty state.
 */
import { Activity } from "react";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";

import type {
  DiscoverAnswer,
  DiscoverOptions,
  DiscoverRunHeader,
  DiscoverRunList,
  DiscoverRunTracksPage,
  WantlistPage,
} from "../../api/cuepointBridge.types";
import { invalidateReads } from "../../api/engineReads";
import { ToastProvider } from "../../components";
import { InspectorSlotOutlet, InspectorSlotProvider } from "../../components/shell";
import { PageActiveContext } from "../../components/shell/pageActive";
import { jobExplainer } from "../../components/shell/useActiveJob";
import { getSelectedTrack, setSelectedTrack } from "../../components/shell/selectedTrack";
import { ScaleProvider } from "../../tokens/ScaleContext";
import { DiscoverScreen } from "./DiscoverScreen";
import fixture from "./discoverPage.fixture.json";
import { DISCOVER_SECTION_STORAGE_KEY } from "./discoverSections";
import { IN_LIBRARY_EXPLAINER } from "./HideOwnedSwitch";
import { HIDE_OWNED_STORAGE_KEY } from "./useHideOwned";
import { FOLLOW_PERIOD_STORAGE_KEY } from "./followPeriod";
import { foundLine } from "./discoverFormat";
import { expectNoAxeViolations } from "../../test/axe";

const LOADED = { timeout: 3000 };

type Fn = ReturnType<typeof vi.fn>;
let bridge: Record<string, Fn>;

const OPTIONS = fixture.options_ok.value as unknown as DiscoverOptions;
const RUNS = fixture.runs.value as unknown as DiscoverRunList;
const HEADER = fixture.run_header.value as unknown as DiscoverRunHeader;
const HIDDEN = fixture.run_tracks_hidden.value as unknown as DiscoverRunTracksPage;
const ALL = fixture.run_tracks_all.value as unknown as DiscoverRunTracksPage;
const ALL_OWNED = fixture.run_tracks_all_owned.value as unknown as DiscoverRunTracksPage;

function value<T>(of: T): DiscoverAnswer<T> {
  return { value: of, refusal: null };
}

function asAnswer<T>(state: { value: unknown; refusal: unknown }): DiscoverAnswer<T> {
  return state as unknown as DiscoverAnswer<T>;
}

/** A page of the run's tracks, echoing the window asked, as the engine does. */
function runPage(params: Record<string, unknown>): DiscoverAnswer<DiscoverRunTracksPage> {
  const runId = Number(params.run_id);
  const owned = (params.owned as string) ?? "hide";
  const base = runId === 1 ? (owned === "all" ? ALL : HIDDEN) : { ...HIDDEN, rows: [], total: 0, tracks: 0, owned: 0, hidden: 0 };
  return value({
    ...base,
    run_id: runId,
    window: {
      owned: owned as "hide" | "all" | "only",
      sort: (params.sort as "position") ?? "position",
      dir: (params.dir as "asc") ?? "asc",
      offset: Number(params.offset ?? 0),
      limit: Number(params.limit ?? 100),
    },
  });
}

/** A wantlist page for the filters asked, from the engine's answers. */
function wantlistPage(params: Record<string, unknown>): DiscoverAnswer<WantlistPage> {
  const owned = (params.owned as string) ?? "all";
  const bought = (params.bought as string) ?? "all";
  const base =
    bought === "only"
      ? fixture.wantlist_bought_only.value
      : owned === "hide"
        ? fixture.wantlist_not_owned.value
        : fixture.wantlist_all.value;
  const page = base as unknown as WantlistPage;
  return value({
    ...page,
    window: {
      owned: owned as "all",
      bought: bought as "all",
      sort: (params.sort as "added_at") ?? "added_at",
      dir: (params.dir as "desc") ?? "desc",
      offset: Number(params.offset ?? 0),
      limit: Number(params.limit ?? 100),
    },
  });
}

function header(runId: number): DiscoverAnswer<DiscoverRunHeader> {
  if (runId === 1) return value({ ...HEADER, run: RUNS.runs.find((run) => run.id === 1)! });
  return value({ run: RUNS.runs.find((run) => run.id === runId)!, artists: [], labels: [] });
}

function install(overrides: Record<string, Fn> = {}) {
  bridge = {
    getDiscoverOptions: vi.fn(async () => value(OPTIONS)),
    listDiscoveryRuns: vi.fn(async () => value(RUNS)),
    getDiscoveryRun: vi.fn(async ({ run_id }: { run_id: number }) => header(run_id)),
    getDiscoveryRunTracks: vi.fn(async (params: Record<string, unknown>) => runPage(params)),
    deleteDiscoveryRun: vi.fn(async () => asAnswer(fixture.run_deleted)),
    startDiscoveryRun: vi.fn(async () => asAnswer(fixture.run_started)),
    continueDiscoveryRun: vi.fn(async () => asAnswer(fixture.run_started)),
    getWantlist: vi.fn(async (params: Record<string, unknown>) => wantlistPage(params ?? {})),
    addToWantlist: vi.fn(async () => asAnswer(fixture.wantlist_added)),
    removeFromWantlist: vi.fn(async () => asAnswer(fixture.wantlist_removed)),
    setWantlistNote: vi.fn(async () => asAnswer(fixture.wantlist_noted)),
    setWantlistBought: vi.fn(async () => asAnswer(fixture.wantlist_bought)),
    startBeatportPlaylistPush: vi.fn(async () =>
      value({ id: "job-push", type: "beatport_playlist", state: "queued" }),
    ),
    startBeatportResolve: vi.fn(async () =>
      value({ id: "job-resolve", type: "beatport_resolve", state: "queued" }),
    ),
    getJob: vi.fn(async (id: string) => ({ id, state: "succeeded" })),
    getJobResults: vi.fn(async (id: string) => ({
      id,
      state: "succeeded",
      result:
        id === "job-push"
          ? fixture.playlist_result
          : id === "job-resolve" || id === "job-auto"
            ? fixture.resolve_result
            : fixture.discovery_result,
    })),
    openBeatportPage: vi.fn(async () => true),
    beatportSignIn: vi.fn(async () => ({
      state: "signed_in",
      masked: "••••abcd",
      expires_at: null,
      secure_storage: true,
    })),
    ...overrides,
  };
  (window as unknown as { cuepoint: unknown }).cuepoint = bridge;
}

/** Where the page navigated to, and with what state. */
function Settings() {
  const location = useLocation();
  return (
    <>
      <p data-testid="settings">{JSON.stringify(location.state)}</p>
      <p data-testid="where">{location.pathname}</p>
    </>
  );
}

/** Opens a card's ⋯ menu and chooses Delete this dig…. */
async function openDelete(card: HTMLElement) {
  fireEvent.click(within(card).getByRole("button", { name: /^More for / }));
  const item = await screen.findByRole("menuitem", { name: "Delete this dig…" });
  expect(item).toHaveClass("cp-track-menu__item--danger");
  fireEvent.click(item);
}

function renderDiscover() {
  return render(
    <ScaleProvider>
      <ToastProvider>
        <InspectorSlotProvider>
          <MemoryRouter initialEntries={["/discover"]}>
            <Routes>
              <Route path="/discover" element={<DiscoverScreen />} />
              <Route path="/settings" element={<Settings />} />
              <Route path="/library" element={<Settings />} />
              <Route path="/discover/*" element={<Settings />} />
            </Routes>
          </MemoryRouter>
          <aside data-testid="inspector">
            <InspectorSlotOutlet />
          </aside>
        </InspectorSlotProvider>
      </ToastProvider>
    </ScaleProvider>,
  );
}

async function openRun(id: number) {
  const list = await screen.findByRole("navigation", { name: "Past digs" });
  const item = within(list)
    .getAllByRole("button")
    .find((button) => button.textContent?.includes(id === 1 ? "Done" : "Stopped"))!;
  fireEvent.click(item);
}

/** The New dig tab, which holds the form. */
async function openNewSearch() {
  fireEvent.click(await screen.findByRole("tab", { name: "New dig" }));
  return screen.findByRole("region", { name: "New dig" });
}

/** Tick a column in the Columns list: Released waits there at the default window (M85, D12). */
async function showColumn(tableName: string, column: string) {
  fireEvent.click(within(table(tableName)).getByRole("button", { name: "Columns" }));
  const dialog = await screen.findByRole("dialog", { name: "Columns" });
  fireEvent.click(within(dialog).getByRole("checkbox", { name: column }));
  fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
  await waitFor(() => expect(screen.queryByRole("dialog", { name: "Columns" })).toBeNull());
}

function table(name: string) {
  return screen.getByRole("grid", { name });
}

function rowsOf(name: string) {
  return within(table(name))
    .getAllByRole("row")
    .filter((row) => row.getAttribute("aria-rowindex") !== "1");
}

function actionsBar(name: string) {
  return screen.getByRole("toolbar", { name: `${name}: actions` });
}

function buttonsOf(bar: HTMLElement): string[] {
  return within(bar)
    .getAllByRole("button")
    .filter((button) => button.getAttribute("aria-label") !== "Clear selection")
    .map((button) => button.textContent ?? "");
}

beforeAll(() => {
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
  Object.defineProperty(HTMLElement.prototype, "offsetWidth", { configurable: true, get: () => 1200 });
  Object.defineProperty(HTMLElement.prototype, "offsetHeight", { configurable: true, get: () => 600 });
  Element.prototype.scrollTo ??= function scrollTo() {};
});

afterAll(() => {
  Reflect.deleteProperty(HTMLElement.prototype, "offsetWidth");
  Reflect.deleteProperty(HTMLElement.prototype, "offsetHeight");
});

beforeEach(() => {
  localStorage.clear();
  setSelectedTrack(null);
  install();
});

afterEach(() => {
  delete (window as unknown as { cuepoint?: unknown }).cuepoint;
  vi.restoreAllMocks();
});

describe("the page", () => {
  it("opens on Results with the four tabs, and remembers the one last used", async () => {
    const first = renderDiscover();
    const tabs = await screen.findAllByRole("tab");
    expect(tabs.map((tab) => tab.textContent)).toEqual(["Results", "New dig", "Wantlist", "Following"]);
    expect(tabs[0]).toHaveAttribute("aria-selected", "true");
    fireEvent.click(tabs[2]!);
    expect(localStorage.getItem(DISCOVER_SECTION_STORAGE_KEY)).toBe("wantlist");
    first.unmount();

    renderDiscover();
    expect(await screen.findByRole("tab", { name: "Wantlist" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
  });

  it("has no intro line under the title (C15a)", async () => {
    renderDiscover();
    await screen.findAllByRole("tab");
    expect(screen.queryByText(/Find new music from the artists/)).toBeNull();
  });

  it("never shows the word Run to the user", async () => {
    install({ listDiscoveryRuns: vi.fn(async () => asAnswer(fixture.runs_empty)) });
    renderDiscover();
    await screen.findByText("No digs yet");
    await openNewSearch();
    expect(document.body.textContent ?? "").not.toMatch(/\bruns?\b/i);
  });

  it("never shows the word Run on an open search: title, toolbar, delete dialog, running note", async () => {
    renderDiscover();
    await openRun(1);
    await waitFor(() => expect(rowsOf("Tracks this dig found").length).toBeGreaterThan(0), LOADED);
    expect(document.body.textContent ?? "").not.toMatch(/\bruns?\b/i);
    const list = screen.getByRole("navigation", { name: "Past digs" });
    const row = within(list)
      .getAllByRole("listitem")
      .find((item) => item.textContent?.includes("Done"))!;
    await openDelete(row);
    const dialog = await screen.findByRole("dialog", { name: /^Delete “Dig of .*”\?$/ });
    expect(dialog.textContent ?? "").not.toMatch(/\bruns?\b/i);
    expect(document.body.textContent ?? "").not.toMatch(/\bruns?\b/i);
  });

  it("never shows the word Run in a running search's explainer", async () => {
    const running = { ...RUNS.runs[1]!, running: true, outcome: null };
    install({
      listDiscoveryRuns: vi.fn(async () => value({ ...RUNS, runs: [running], total: 1 })),
      getDiscoveryRun: vi.fn(async () => value({ run: running, artists: [], labels: [] })),
    });
    renderDiscover();
    await screen.findByText(/Running: 7 tracks from 3 charts/);
    expect(document.body.textContent ?? "").not.toMatch(/\bruns?\b/i);
  });

  it("says so when the engine cannot be reached, and asks again", async () => {
    install({ getDiscoverOptions: vi.fn().mockRejectedValueOnce(new Error("Engine offline")) });
    renderDiscover();
    expect(await screen.findByText("Engine offline")).toBeInTheDocument();
    bridge.getDiscoverOptions!.mockResolvedValue(value(OPTIONS));
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("tab", { name: "Results" })).toBeInTheDocument();
  });

  it("needs the desktop app, and says so rather than failing", async () => {
    delete (window as unknown as { cuepoint?: unknown }).cuepoint;
    renderDiscover();
    expect(
      await screen.findByText("This needs the CuePoint desktop app."),
    ).toBeInTheDocument();
  });

  it("shows the Inspector's empty state, never a library track (DEC-097, M349)", async () => {
    renderDiscover();
    await screen.findByRole("tab", { name: "Results" });
    await screen.findByRole("navigation", { name: "Past digs" });
    const inspector = screen.getByTestId("inspector");
    // M349: the one empty state in its short form, not a bare paragraph.
    await waitFor(() => expect(inspector.querySelector(".cp-empty-state--compact")).not.toBeNull());
    expect(inspector).toHaveTextContent("No track details for Beatport's tracks");
    expect(inspector.querySelector(".cp-inspector__empty")).toBeNull();
  });

  it("fills the Details slot only while a tab shows rows of tracks (M490)", async () => {
    renderDiscover();
    await screen.findByRole("navigation", { name: "Past digs" });
    const inspector = screen.getByTestId("inspector");
    await waitFor(() => expect(inspector).toHaveTextContent("No track details"));
    // New dig shows no tracks: nothing in the slot, so no Details for nothing.
    fireEvent.click(screen.getByRole("tab", { name: "New dig" }));
    await waitFor(() => expect(inspector).toBeEmptyDOMElement());
    fireEvent.click(screen.getByRole("tab", { name: "Results" }));
    await waitFor(() => expect(inspector).toHaveTextContent("No track details"));
  });

  it("leaves the Details slot empty on Results with no digs (M490)", async () => {
    install({ listDiscoveryRuns: vi.fn(async () => asAnswer(fixture.runs_empty)) });
    renderDiscover();
    await screen.findByText("No digs yet");
    expect(screen.getByTestId("inspector")).toBeEmptyDOMElement();
  });
});

describe("Beatport's state", () => {
  it.each([
    ["options_no_token", "Sign in to Beatport to search its charts and releases.", "Sign in to Beatport"],
    ["options_rejected", "Beatport sign-in ended or was refused.", "Sign in again"],
    ["options_forbidden", "Beatport refused this sign-in.", "Sign in again"],
    ["options_rate_limited", "Beatport is limiting requests", "Try again"],
    ["options_unavailable", "Beatport cannot be reached", "Try again"],
  ] as const)("draws %s, and the page stays usable", async (state, headline, action) => {
    install({ getDiscoverOptions: vi.fn(async () => asAnswer(fixture[state])) });
    renderDiscover();
    const notice = (await screen.findByText(headline)).closest(".cp-notice") as HTMLElement;
    const button = within(notice).getByRole("button", { name: action });
    expect(button).toBeInTheDocument();
    expect(notice.querySelectorAll(".cp-notice__title")).toHaveLength(0);
    if (state === "options_rate_limited") expect(button).toHaveAttribute("title", expect.stringMatching(/^Wait /));
    else expect(button).not.toHaveAttribute("title");
    if (state === "options_unavailable") {
      // M348: out of reach is a failure, its reason a muted line of its own, not a hover.
      expect(notice).toHaveClass("cp-notice--danger");
      expect(within(notice).getByText("Beatport answered 503.")).toHaveClass("discover-note");
    } else {
      expect(notice).toHaveClass("cp-notice--warning");
    }
    // Past digs still open without Beatport.
    expect(await screen.findByRole("navigation", { name: "Past digs" })).toBeInTheDocument();
  });

  it("says nothing when Beatport answered", async () => {
    renderDiscover();
    await screen.findByRole("navigation", { name: "Past digs" });
    for (const headline of [
      "Sign in to Beatport to search its charts and releases.",
      "Beatport sign-in ended or was refused.",
      "Beatport refused this sign-in.",
      "Beatport is limiting requests",
      "Beatport cannot be reached",
    ]) {
      expect(screen.queryByText(headline)).toBeNull();
    }
  });

  it("says it in one line, with the action beside it", async () => {
    install({ getDiscoverOptions: vi.fn(async () => asAnswer(fixture.options_no_token)) });
    renderDiscover();
    const banner = (
      await screen.findByText("Sign in to Beatport to search its charts and releases.")
    ).closest(".cp-notice") as HTMLElement;
    expect(banner).not.toHaveTextContent("still open without it");
    expect(banner.querySelectorAll(".cp-notice__title")).toHaveLength(0);
    expect(within(banner).getByRole("button", { name: "Sign in to Beatport" })).toBeInTheDocument();
    expect(within(banner).queryByRole("button", { name: "Open Settings" })).toBeNull();
    expect(banner.querySelectorAll("button")).toHaveLength(1);
  });

  it("opens the Beatport sign-in from the banner, then asks Beatport again", async () => {
    install({ getDiscoverOptions: vi.fn(async () => asAnswer(fixture.options_no_token)) });
    renderDiscover();
    fireEvent.click(await screen.findByRole("button", { name: "Sign in to Beatport" }));
    await waitFor(() => expect(bridge.beatportSignIn).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(bridge.getDiscoverOptions).toHaveBeenCalledTimes(2));
  });

  it("says in one line when the sign-in window could not open", async () => {
    install({
      getDiscoverOptions: vi.fn(async () => asAnswer(fixture.options_rejected)),
      beatportSignIn: vi.fn(async () => {
        throw new Error("no window");
      }),
    });
    renderDiscover();
    fireEvent.click(await screen.findByRole("button", { name: "Sign in again" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not open the Beatport sign-in.");
    expect(bridge.getDiscoverOptions).toHaveBeenCalledTimes(1);
  });

  it("offers the sign-in again for a token Beatport refused, not Settings", async () => {
    install({ getDiscoverOptions: vi.fn(async () => asAnswer(fixture.options_forbidden)) });
    renderDiscover();
    fireEvent.click(await screen.findByRole("button", { name: "Sign in again" }));
    await waitFor(() => expect(bridge.beatportSignIn).toHaveBeenCalledTimes(1));
    expect(screen.queryByRole("button", { name: "Open Settings" })).toBeNull();
  });

  it("goes to the token field in Settings instead when the token is from the environment", async () => {
    install({
      getDiscoverOptions: vi.fn(async () => asAnswer(fixture.options_rejected)),
      getBeatportAuth: vi.fn(async () => ({ state: "env", masked: null, expires_at: null, secure_storage: true })),
    });
    renderDiscover();
    fireEvent.click(await screen.findByRole("button", { name: "Sign in again" }));
    expect(await screen.findByTestId("settings")).toHaveTextContent('"settingsFocus":"beatport-token"');
    expect(bridge.beatportSignIn).not.toHaveBeenCalled();
  });

  it("asks again when told to try again", async () => {
    install({ getDiscoverOptions: vi.fn(async () => asAnswer(fixture.options_unavailable)) });
    renderDiscover();
    fireEvent.click(await screen.findByRole("button", { name: "Try again" }));
    await waitFor(() => expect(bridge.getDiscoverOptions).toHaveBeenCalledTimes(2));
  });

  it("offers no search without a token", async () => {
    install({
      getDiscoverOptions: vi.fn(async () => asAnswer(fixture.options_no_token)),
      listDiscoveryRuns: vi.fn(async () => asAnswer(fixture.runs_empty)),
    });
    renderDiscover();
    await openNewSearch();
    const start = await screen.findByRole("button", { name: "Start dig" });
    expect(start).toBeDisabled();
    expect(screen.getByText("Needs a Beatport sign-in")).toBeInTheDocument();
  });

  it("shows a token refused as a search starts, over what options said", async () => {
    install({
      listDiscoveryRuns: vi.fn(async () => asAnswer(fixture.runs_empty)),
      startDiscoveryRun: vi.fn(async () => asAnswer(fixture.refusal_no_token)),
    });
    renderDiscover();
    await openNewSearch();
    fireEvent.click(await screen.findByRole("checkbox", { name: "House" }));
    fireEvent.click(screen.getByRole("button", { name: "Start dig" }));
    expect(await screen.findByText("Sign in to Beatport to search its charts and releases.")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("no token");
  });
});

describe("the lookup prompt (DSC-4)", () => {
  it("says how many confirmed tracks still need looking up, and starts the lookup", async () => {
    renderDiscover();
    const prompt = await screen.findByRole("status", { name: "Beatport lookup" });
    expect(prompt).toHaveTextContent("2 confirmed tracks have no Beatport artist yet");
    expect(prompt).not.toHaveTextContent("more accurate");
    install({ ...bridge, getDiscoverOptions: vi.fn(async () => asAnswer(fixture.options_resolved)) });
    fireEvent.click(within(prompt).getByRole("button", { name: "Read artists from Beatport" }));
    await waitFor(() => expect(bridge.startBeatportResolve).toHaveBeenCalledTimes(1));
    expect(await screen.findByText("Looked up 2 tracks on Beatport.")).toBeInTheDocument();
    // Options read again: nothing left to look up, so no prompt.
    await waitFor(() => expect(screen.queryByRole("status", { name: "Beatport lookup" })).toBeNull());
  });

  it("says what it is doing while it works, and that the page can be left", async () => {
    install({ getJob: vi.fn(async (id: string) => ({ id, state: "running" })) });
    renderDiscover();
    const prompt = await screen.findByRole("status", { name: "Beatport lookup" });
    fireEvent.click(within(prompt).getByRole("button", { name: "Read artists from Beatport" }));
    await waitFor(() => expect(bridge.startBeatportResolve).toHaveBeenCalledTimes(1));
    await waitFor(() =>
      expect(screen.getByRole("status", { name: "Beatport lookup" })).toHaveTextContent(
        "Looking up 2…",
      ),
    );
    expect(screen.getByRole("status", { name: "Beatport lookup" })).not.toHaveTextContent(
      jobExplainer("beatport_resolve"),
    );
  });

  it("follows a lookup the engine started itself, and reads the options again when it ends", async () => {
    let active = true;
    install({
      getDiscoverOptions: vi.fn(async () => asAnswer(fixture.options_resolved)),
      listJobs: vi.fn(async () => ({
        jobs: active ? [{ id: "job-auto", type: "beatport_resolve", state: "running" }] : [],
        active_count: active ? 1 : 0,
      })),
      getJob: vi.fn(async (id: string) => ({ id, state: active ? "running" : "succeeded" })),
    });
    renderDiscover();
    const prompt = await screen.findByRole("status", { name: "Beatport lookup" });
    // Nothing left to count, yet it is working: never "Looking up 0 tracks".
    expect(prompt).toHaveTextContent("Looking up tracks…");
    expect(prompt).not.toHaveTextContent("0 tracks");
    expect(bridge.startBeatportResolve).not.toHaveBeenCalled();
    const reads = bridge.getDiscoverOptions!.mock.calls.length;
    active = false;
    await waitFor(() => expect(bridge.getDiscoverOptions!.mock.calls.length).toBeGreaterThan(reads), {
      timeout: 4000,
    });
    await waitFor(() => expect(screen.queryByRole("status", { name: "Beatport lookup" })).toBeNull());
  });

  it("is not offered when nothing is left to look up, or Beatport cannot be asked", async () => {
    install({ getDiscoverOptions: vi.fn(async () => asAnswer(fixture.options_resolved)) });
    const first = renderDiscover();
    await screen.findByRole("navigation", { name: "Past digs" });
    expect(screen.queryByRole("status", { name: "Beatport lookup" })).toBeNull();
    first.unmount();

    const noToken = fixture.options_no_token.value as unknown as DiscoverOptions;
    install({
      getDiscoverOptions: vi.fn(async () =>
        value({ ...noToken, resolve: { owned: 2, to_read: 2 } }),
      ),
    });
    renderDiscover();
    await screen.findByRole("navigation", { name: "Past digs" });
    expect(screen.queryByRole("status", { name: "Beatport lookup" })).toBeNull();
  });
});

describe("Results", () => {
  it("tells the person when Continue cannot reach the engine", async () => {
    install({ continueDiscoveryRun: vi.fn(async () => Promise.reject(new Error("Engine went away"))) });
    renderDiscover();
    const list = await screen.findByRole("navigation", { name: "Past digs" });
    fireEvent.click(await within(list).findByRole("button", { name: "Resume" }));
    expect(await screen.findByText("Engine went away")).toBeInTheDocument();
  });

  it("continues a dig that stopped partway through the bridge", async () => {
    renderDiscover();
    const list = await screen.findByRole("navigation", { name: "Past digs" });
    fireEvent.click(await within(list).findByRole("button", { name: "Resume" }));
    await waitFor(() => expect(bridge.continueDiscoveryRun).toHaveBeenCalledWith({ run_id: 2 }));
  });

  it("lists the past searches newest first, each titled by its date, with its state, scope and count", async () => {
    renderDiscover();
    const list = await screen.findByRole("navigation", { name: "Past digs" });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent(/^Dig of /);
    expect(items[0]).toHaveTextContent("Stopped");
    expect(items[0]).toHaveTextContent("0 tracks found");
    expect(items[1]).toHaveTextContent("Done");
    expect(items[1]).toHaveTextContent("House, Techno (Peak Time / Driving) · Releases from");
    expect(items[1]).toHaveTextContent("7 tracks found");
    for (const item of items) {
      expect(within(item).getByRole("button", { name: /^More for / })).toBeInTheDocument();
      expect(within(item).queryByRole("button", { name: "Delete this dig…" })).toBeNull();
    }
  });

  it("keeps each card's menu button beside its text, not inside it, with the long text hinted", async () => {
    renderDiscover();
    const list = await screen.findByRole("navigation", { name: "Past digs" });
    for (const item of within(list).getAllByRole("listitem")) {
      const card = item.querySelector<HTMLElement>(".discover-runs__item")!;
      const remove = within(item).getByRole("button", { name: /^More for / });
      // A sibling of the card, so layout can put it on its own line.
      expect(card.contains(remove)).toBe(false);
      expect(remove.parentElement?.closest("li")).toBe(item);
      const what = card.querySelector<HTMLElement>(".discover-runs__what")!;
      // The app hint shows the whole text when it is cut short with "…".
      expect(what).toHaveAttribute("data-cut-hint");
    }
  });

  it("opens the newest search, and says why it stopped", async () => {
    renderDiscover();
    expect(
      await screen.findByText(
        "Stopped because Beatport refused the sign-in.",
      ),
    ).toBeInTheDocument();
    expect(await screen.findByText("This dig found nothing")).toBeInTheDocument();
  });

  it("says there are no searches yet, and opens New dig from there", async () => {
    install({ listDiscoveryRuns: vi.fn(async () => asAnswer(fixture.runs_empty)) });
    renderDiscover();
    expect(await screen.findByText("No digs yet")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "New dig" })).toBeNull();
    const tabpanel = screen.getByRole("tabpanel", { name: "Results" });
    fireEvent.click(within(tabpanel).getByRole("button", { name: "New dig" }));
    expect(await screen.findByRole("region", { name: "New dig" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "New dig" })).toHaveAttribute("aria-selected", "true");
  });

  it("says what it looked for, under a line of that name", async () => {
    renderDiscover();
    await openRun(1);
    const looked = await screen.findByRole("list", { name: "What it looked for", hidden: true });
    // M60: the shared Disclosure, folded, its head the scope in one line.
    const scope = looked.closest(".discover-run__scope") as HTMLElement;
    expect(scope).toHaveClass("cp-fold");
    expect(scope.querySelector("details")).toBeNull();
    const head = within(scope).getByRole("button", { name: /House, Techno.*artists.*labels/ });
    expect(head).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByText("What it looked for")).toHaveClass("cp-text-subhead");
    expect(screen.getByText("What it looked for")).toBeInTheDocument();
    expect(looked).toHaveTextContent("in House, Techno (Peak Time / Driving)");
    expect(looked).toHaveTextContent("Artists: every artist in your library (3)");
    expect(looked).toHaveTextContent("Labels: every label in your library (2)");
    expect(screen.getByText("The 3 artists it looked for")).toBeInTheDocument();
  });

  it("hides what is already in your library, with one switch and one count line (DSC-6, DEC-092)", async () => {
    renderDiscover();
    await openRun(1);
    await waitFor(() => expect(rowsOf("Tracks this dig found")).toHaveLength(HIDDEN.total), LOADED);
    const hide = screen.getByRole("checkbox", { name: "Hide tracks already in your library" });
    expect(hide).toBeChecked();
    const hiddenLine = foundLine(HIDDEN.tracks, HIDDEN.owned, true);
    expect(hiddenLine).toMatch(/already in your library \(hidden\)$/);
    expect(screen.getByText(hiddenLine)).toBeInTheDocument();
    // The two lines it used to say are gone.
    expect(screen.queryByText(/owned tracks hidden/)).toBeNull();
    expect(screen.queryByText(/found, \d+ owned/)).toBeNull();
    expect(bridge.getDiscoveryRunTracks).toHaveBeenCalledWith(
      expect.objectContaining({ run_id: 1, owned: "hide", sort: "position", dir: "asc" }),
    );

    fireEvent.click(hide);
    await waitFor(() => expect(rowsOf("Tracks this dig found")).toHaveLength(ALL.total), LOADED);
    expect(screen.queryByText(hiddenLine)).toBeNull();
    expect(screen.getByText(foundLine(HIDDEN.tracks, HIDDEN.owned, false))).toBeInTheDocument();
    const owned = rowsOf("Tracks this dig found").filter((row) =>
      within(row).queryByText("In your library"),
    );
    expect(owned).toHaveLength(2);
    expect(bridge.getDiscoveryRunTracks).toHaveBeenLastCalledWith(
      expect.objectContaining({ owned: "all" }),
    );
  });

  it("explains 'in your library' on the switch", async () => {
    renderDiscover();
    await openRun(1);
    const hide = await screen.findByRole("checkbox", { name: "Hide tracks already in your library" });
    expect(hide.closest("label")).toHaveAttribute(
      "title",
      "Tracks you have matched on the Clean page. Match more tracks there to hide more of what you already have.",
    );
  });

  it("says so when every track found is one the library has", async () => {
    install({
      getDiscoveryRunTracks: vi.fn(async (params: Record<string, unknown>) => ({
        value: { ...ALL_OWNED, run_id: Number(params.run_id), window: { ...ALL_OWNED.window } },
        refusal: null,
      })),
    });
    renderDiscover();
    await openRun(1);
    expect(
      await screen.findByText("Every track this dig found is already in your library"),
    ).toBeInTheDocument();
  });

  it("sorts by what the engine sorts by", async () => {
    renderDiscover();
    await openRun(1);
    await waitFor(() => expect(rowsOf("Tracks this dig found").length).toBeGreaterThan(0), LOADED);
    await showColumn("Tracks this dig found", "Released");
    fireEvent.click(within(table("Tracks this dig found")).getByRole("button", { name: "Released" }));
    await waitFor(() =>
      expect(bridge.getDiscoveryRunTracks).toHaveBeenLastCalledWith(
        expect.objectContaining({ sort: "release_date", dir: "asc" }),
      ),
    );
    // A column neither the engine nor the table can order by is plain text, not a button that
    // pretends to; Label, Key and BPM sort in the table over the rows it holds (C193).
    expect(within(table("Tracks this dig found")).queryByRole("button", { name: "From" })).toBeNull();
    // From waits in the Columns list at the default window (M85, D12).
    expect(within(table("Tracks this dig found")).queryByText("From")).toBeNull();
    expect(within(table("Tracks this dig found")).getByRole("button", { name: "BPM" })).toBeInTheDocument();
  });

  it("shows the actions always, those that need rows disabled with their reason until rows are selected (DEC-209)", async () => {
    renderDiscover();
    await openRun(1);
    await waitFor(() => expect(rowsOf("Tracks this dig found").length).toBeGreaterThan(2), LOADED);
    const bar = actionsBar("Tracks this dig found");
    // Add to wantlist and Open on Beatport are one "Beatport" menu button (M174).
    const names = ["Add to a Beatport playlist…", "Beatport"];
    expect(buttonsOf(bar)).toEqual(names);
    // Columns… is the table header's corner icon (K21), not a word in the actions bar.
    expect(within(bar).queryByRole("button", { name: "Columns" })).toBeNull();
    fireEvent.click(
      screen.getByRole("grid", { name: "Tracks this dig found" }).querySelector<HTMLElement>(
        '[aria-label="Columns"]',
      )!,
    );
    expect(await screen.findByRole("dialog", { name: /columns/i })).toBeInTheDocument();
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    const button = (name: string) => within(bar).getByRole("button", { name });
    // Nothing ticked: all three wait for rows (M189).
    expect(button("Beatport")).toBeDisabled();
    expect(button("Beatport")).toHaveAttribute("title", "Select tracks in the table first");
    expect(button("Add to a Beatport playlist…")).toBeDisabled();
    // The count sits at the bar's right end (C224): what was found, and what the library already has.
    expect(bar).toHaveTextContent(/\d+ tracks · \d+ already in your library \(hidden\)/);

    const [first, , third] = rowsOf("Tracks this dig found");
    fireEvent.click(first!);
    // One track selected: its artist and label pages are visible too, not only in the right-click
    // menu (C196), folded with the wantlist and Open on Beatport into one Beatport menu button, so the
    // bar never wraps (M174).
    expect(buttonsOf(bar)).toEqual(["Add to a Beatport playlist…", "Beatport"]);
    expect(button("Add to a Beatport playlist…")).toBeEnabled();
    expect(button("Beatport")).toHaveAttribute("aria-haspopup", "menu");
    fireEvent.click(button("Beatport"));
    const openMenu = await screen.findByRole("menu");
    expect(within(openMenu).getAllByRole("menuitem").map((item) => item.textContent)).toEqual([
      "Add to wantlist",
      "Open on Beatport",
      "Open artist page",
      "Open label page",
    ]);
    expect(within(openMenu).getByRole("menuitem", { name: "Open on Beatport" })).not.toHaveAttribute("aria-disabled", "true");
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });
    expect(bar).toHaveTextContent("1 selected");
    fireEvent.click(third!, { shiftKey: true });
    expect(bar).toHaveTextContent("3 selected");
    // The count is said once, in the bar.
    expect(bar.textContent?.match(/selected/g)).toHaveLength(1);
    fireEvent.click(first!, { ctrlKey: true });
    expect(bar).toHaveTextContent("2 selected");
    fireEvent.click(within(bar).getByRole("button", { name: "Clear selection" }));
    expect(button("Beatport")).toBeDisabled();
  });

  it("sets the selected track from a result row, with Beatport's key as Camelot (DEC-157)", async () => {
    install({
      getDiscoveryRunTracks: vi.fn(async (params: Record<string, unknown>) => {
        const page = runPage(params);
        return value({
          ...page.value!,
          rows: page.value!.rows.map((row, at) => ({ ...row, key: at === 0 ? "Am" : null })),
        });
      }),
    });
    renderDiscover();
    await openRun(1);
    await waitFor(() => expect(rowsOf("Tracks this dig found").length).toBeGreaterThan(1), LOADED);
    const [first, second] = rowsOf("Tracks this dig found");
    expect(getSelectedTrack()).toBeNull();
    fireEvent.click(first!);
    expect(getSelectedTrack()).toEqual({
      id: `bp-${HIDDEN.rows[0]!.beatport_track_id}`,
      key: "8A",
      title: HIDDEN.rows[0]!.title,
    });
    fireEvent.click(second!);
    expect(getSelectedTrack()).toEqual({
      id: `bp-${HIDDEN.rows[1]!.beatport_track_id}`,
      key: null,
      title: HIDDEN.rows[1]!.title,
    });
    fireEvent.click(within(actionsBar("Tracks this dig found")).getByRole("button", { name: "Clear selection" }));
    expect(getSelectedTrack()).toBeNull();
  });

  it("draws the artist and label names as plain text, and opens their pages from the row menu (C196)", async () => {
    renderDiscover();
    await openRun(1);
    await waitFor(() => expect(rowsOf("Tracks this dig found").length).toBeGreaterThan(0), LOADED);
    const row = rowsOf("Tracks this dig found")[0]!;
    const artist = HIDDEN.rows[0]!.artists[0]!;
    // Neither name is a link or a Tab stop, so a click on one is a click on the row.
    expect(within(row).queryByRole("button", { name: artist })).toBeNull();
    expect(within(row).queryByRole("button", { name: HIDDEN.rows[0]!.label_name! })).toBeNull();
    fireEvent.contextMenu(row, { clientX: 10, clientY: 10 });
    const menu = await screen.findByRole("menu");
    expect(within(menu).getByRole("menuitem", { name: "Open label page" })).toBeInTheDocument();
    fireEvent.click(within(menu).getByRole("menuitem", { name: "Open artist page" }));
    expect(await screen.findByTestId("where")).toHaveTextContent(
      `/discover/artist/${encodeURIComponent(`name:${artist}`)}`,
    );
  });

  it("opens the label's page by its Beatport id from the row menu, and offers no page entries for several rows", async () => {
    renderDiscover();
    await openRun(1);
    await waitFor(() => expect(rowsOf("Tracks this dig found").length).toBeGreaterThan(1), LOADED);
    const [first, second] = rowsOf("Tracks this dig found");
    fireEvent.click(first!);
    fireEvent.click(second!, { ctrlKey: true });
    fireEvent.contextMenu(first!, { clientX: 10, clientY: 10 });
    const several = await screen.findByRole("menu");
    expect(within(several).queryByRole("menuitem", { name: "Open label page" })).toBeNull();
    fireEvent.keyDown(several, { key: "Escape" });
    fireEvent.click(first!);
    fireEvent.contextMenu(first!, { clientX: 10, clientY: 10 });
    const menu = await screen.findByRole("menu");
    fireEvent.click(within(menu).getByRole("menuitem", { name: "Open label page" }));
    expect(await screen.findByTestId("where")).toHaveTextContent(
      `/discover/label/${encodeURIComponent(`bp:${HIDDEN.rows[0]!.label_id}`)}`,
    );
  });

  it("feeds the wheel from the row last clicked, not the last row selected", async () => {
    renderDiscover();
    await openRun(1);
    await waitFor(() => expect(rowsOf("Tracks this dig found").length).toBeGreaterThan(1), LOADED);
    const [first, second] = rowsOf("Tracks this dig found");
    fireEvent.click(second!);
    fireEvent.click(first!, { ctrlKey: true });
    expect(getSelectedTrack()?.id).toBe(`bp-${HIDDEN.rows[0]!.beatport_track_id}`);
  });

  it("moves through the rows and selects them from the keyboard", async () => {
    const user = userEvent.setup();
    renderDiscover();
    await openRun(1);
    await waitFor(() => expect(rowsOf("Tracks this dig found").length).toBeGreaterThan(2), LOADED);
    const bar = actionsBar("Tracks this dig found");
    const grid = table("Tracks this dig found");
    // Tab reaches the table, then the name links inside its rows, in order.
    await user.tab();
    while (document.activeElement !== grid && document.activeElement !== document.body) await user.tab();
    expect(grid).toHaveFocus();
    await user.keyboard("{ArrowDown}");
    expect(rowsOf("Tracks this dig found")[0]).toHaveAttribute("aria-selected", "true");
    await user.keyboard("{ArrowDown}");
    expect(rowsOf("Tracks this dig found")[1]).toHaveAttribute("aria-selected", "true");
    expect(rowsOf("Tracks this dig found")[0]).toHaveAttribute("aria-selected", "false");
    await user.keyboard("{Shift>}{ArrowDown}{/Shift}");
    expect(bar).toHaveTextContent("2 selected");
    // The range keeps growing: the keyboard's row moves on while the range's anchor holds still.
    await user.keyboard("{Shift>}{ArrowDown}{/Shift}");
    expect(bar).toHaveTextContent("3 selected");
    // Space selects just the keyboard's row (the fourth), not the range's anchor.
    await user.keyboard(" ");
    expect(bar).toHaveTextContent("1 selected");
    expect(rowsOf("Tracks this dig found")[3]).toHaveAttribute("aria-selected", "true");
    // Ctrl+Space takes it out and puts it back, once each.
    await user.keyboard("{Control>} {/Control}");
    expect(bar).not.toHaveTextContent("selected");
    await user.keyboard("{Control>} {/Control}");
    expect(bar).toHaveTextContent("1 selected");
    // Ctrl+A selects every track the table has loaded.
    await user.keyboard("{Control>}a{/Control}");
    expect(bar).toHaveTextContent(`${HIDDEN.rows.length} selected`);
  });

  it("remembers the hide switch and explains the library column on its header", async () => {
    localStorage.setItem(HIDE_OWNED_STORAGE_KEY, "0");
    renderDiscover();
    await openRun(1);
    await waitFor(() => expect(rowsOf("Tracks this dig found").length).toBeGreaterThan(0), LOADED);
    expect(screen.getByRole("checkbox", { name: "Hide tracks already in your library" })).not.toBeChecked();
    expect(bridge.getDiscoveryRunTracks!.mock.calls.at(-1)![0]).toMatchObject({ owned: "all" });
    fireEvent.click(screen.getByRole("checkbox", { name: "Hide tracks already in your library" }));
    expect(localStorage.getItem(HIDE_OWNED_STORAGE_KEY)).toBe("1");
    const header = within(table("Tracks this dig found")).getByRole("button", { name: "In your library" });
    expect(header).toHaveAttribute("title", IN_LIBRARY_EXPLAINER);
  });

  it("adds the selection to the wantlist from the search, and reads it again", async () => {
    renderDiscover();
    await openRun(1);
    await waitFor(() => expect(rowsOf("Tracks this dig found").length).toBeGreaterThan(1), LOADED);
    const [first, second] = rowsOf("Tracks this dig found");
    fireEvent.click(first!);
    fireEvent.click(second!, { ctrlKey: true });
    const reads = bridge.getDiscoveryRunTracks!.mock.calls.length;
    fireEvent.click(within(actionsBar("Tracks this dig found")).getByRole("button", { name: "Beatport" }));
    fireEvent.click(within(await screen.findByRole("menu")).getByRole("menuitem", { name: "Add to wantlist" }));
    expect(await screen.findByText("Added 2 tracks to the wantlist")).toBeInTheDocument();
    expect(bridge.addToWantlist).toHaveBeenCalledWith({
      track_ids: [HIDDEN.rows[0]!.beatport_track_id, HIDDEN.rows[1]!.beatport_track_id],
      run_id: 1,
    });
    await waitFor(() => expect(bridge.getDiscoveryRunTracks!.mock.calls.length).toBeGreaterThan(reads));
  });

  it("opens a track on Beatport", async () => {
    renderDiscover();
    await openRun(1);
    await waitFor(() => expect(rowsOf("Tracks this dig found").length).toBeGreaterThan(0), LOADED);
    fireEvent.click(rowsOf("Tracks this dig found")[0]!);
    // One track: Open on Beatport is the first entry of the bar's Beatport menu (new D).
    fireEvent.click(screen.getByRole("button", { name: "Beatport" }));
    fireEvent.click(within(await screen.findByRole("menu")).getByRole("menuitem", { name: "Open on Beatport" }));
    await waitFor(() => expect(bridge.openBeatportPage).toHaveBeenCalledWith(HIDDEN.rows[0]!.url));
  });

  it("says so when a page is not opened", async () => {
    install({ openBeatportPage: vi.fn(async () => false) });
    renderDiscover();
    await openRun(1);
    await waitFor(() => expect(rowsOf("Tracks this dig found").length).toBeGreaterThan(0), LOADED);
    fireEvent.click(rowsOf("Tracks this dig found")[0]!);
    // One track: Open on Beatport is the first entry of the bar's Beatport menu (new D).
    fireEvent.click(screen.getByRole("button", { name: "Beatport" }));
    fireEvent.click(within(await screen.findByRole("menu")).getByRole("menuitem", { name: "Open on Beatport" }));
    expect(await screen.findByText(/CuePoint opens only pages on beatport\.com/)).toBeInTheDocument();
  });

  it("does nothing on a double-click: a Beatport row has no file to play", async () => {
    renderDiscover();
    await openRun(1);
    await waitFor(() => expect(rowsOf("Tracks this dig found").length).toBeGreaterThan(0), LOADED);
    const calls = Object.values(bridge).reduce((sum, fn) => sum + fn.mock.calls.length, 0);
    fireEvent.doubleClick(rowsOf("Tracks this dig found")[0]!);
    await act(async () => {});
    const after = Object.values(bridge).reduce((sum, fn) => sum + fn.mock.calls.length, 0);
    expect(after).toBe(calls);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("offers the same actions on a right-click, selecting the row", async () => {
    renderDiscover();
    await openRun(1);
    await waitFor(() => expect(rowsOf("Tracks this dig found").length).toBeGreaterThan(0), LOADED);
    fireEvent.contextMenu(rowsOf("Tracks this dig found")[1]!);
    const menu = await screen.findByRole("menu");
    expect(within(menu).getAllByRole("menuitem").map((item) => item.textContent)).toEqual([
      "Add to wantlist",
      "Add to a Beatport playlist…",
      "Open on Beatport",
      // For one track, the way to its artist's and label's pages (C196).
      "Open artist page",
      "Open label page",
    ]);
    expect(actionsBar("Tracks this dig found")).toHaveTextContent("1 selected");
  });

  it("makes a playlist of the ticked tracks, with the library's tracks left out", async () => {
    renderDiscover();
    await openRun(1);
    await waitFor(() => expect(rowsOf("Tracks this dig found").length).toBeGreaterThan(0), LOADED);
    // Nothing ticked: the playlist waits for rows, as Add to wantlist and Open on Beatport do (M189).
    expect(screen.getByRole("button", { name: "Add to a Beatport playlist…" })).toBeDisabled();
    fireEvent.click(rowsOf("Tracks this dig found")[0]!);
    fireEvent.click(screen.getByRole("button", { name: "Add to a Beatport playlist…" }));
    const dialog = await screen.findByRole("dialog", { name: "Send to Beatport" });
    expect(within(dialog).getByLabelText("Playlist name")).toHaveValue(OPTIONS.defaults.playlist_name);
    expect(dialog).toHaveTextContent("the 1 selected track");
    fireEvent.change(within(dialog).getByLabelText("Playlist name"), {
      target: { value: "Friday finds" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Make playlist" }));
    await waitFor(() =>
      expect(bridge.startBeatportPlaylistPush).toHaveBeenCalledWith({
        name: "Friday finds",
        include_owned: false,
        track_ids: [HIDDEN.rows[0]!.beatport_track_id],
      }),
    );
    expect(
      await screen.findByText("Making the playlist on Beatport… The status strip shows how far it has got."),
    ).toBeInTheDocument();
    const outcome = await screen.findByRole("status", { name: "Beatport playlist" });
    expect(outcome).toHaveTextContent(
      "Made “Friday finds” on Beatport with 2 tracks. 1 track already in your library was left out.",
    );
    fireEvent.click(within(outcome).getByRole("button", { name: "Open the playlist" }));
    await waitFor(() =>
      expect(bridge.openBeatportPage).toHaveBeenCalledWith(fixture.playlist_result.playlist_url),
    );
    // The shared notice closes with the shared Close button (C9, C237).
    fireEvent.click(within(outcome).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("status", { name: "Beatport playlist" })).toBeNull();
  });

  it("makes a playlist of a selection by its ids, and keeps a refusal in the dialog", async () => {
    install({
      startBeatportPlaylistPush: vi.fn(async () =>
        value({ id: "job-push", type: "beatport_playlist", state: "queued" }),
      ),
    });
    bridge.startBeatportPlaylistPush!.mockResolvedValueOnce({
      value: null,
      refusal: { ...fixture.refusal_busy.refusal, job_type: "beatport_playlist" },
    });
    renderDiscover();
    await openRun(1);
    await waitFor(() => expect(rowsOf("Tracks this dig found").length).toBeGreaterThan(0), LOADED);
    fireEvent.click(rowsOf("Tracks this dig found")[0]!);
    fireEvent.click(screen.getByRole("button", { name: "Add to a Beatport playlist…" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("the 1 selected track");
    fireEvent.click(
      within(dialog).getByRole("checkbox", { name: "Include tracks already in your library" }),
    );
    fireEvent.click(within(dialog).getByRole("button", { name: "Make playlist" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "A Beatport playlist is already being made.",
    );
    expect(bridge.startBeatportPlaylistPush).toHaveBeenLastCalledWith({
      name: OPTIONS.defaults.playlist_name,
      include_owned: true,
      track_ids: [HIDDEN.rows[0]!.beatport_track_id],
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Make playlist" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("refuses a playlist name the engine would refuse", async () => {
    renderDiscover();
    await openRun(1);
    await waitFor(() => expect(rowsOf("Tracks this dig found").length).toBeGreaterThan(0), LOADED);
    fireEvent.click(rowsOf("Tracks this dig found")[0]!);
    fireEvent.click(screen.getByRole("button", { name: "Add to a Beatport playlist…" }));
    const dialog = await screen.findByRole("dialog");
    const name = within(dialog).getByLabelText("Playlist name");
    fireEvent.change(name, { target: { value: "   " } });
    expect(within(dialog).getByRole("button", { name: "Make playlist" })).toBeDisabled();
    fireEvent.change(name, { target: { value: "x".repeat(201) } });
    expect(within(dialog).getByText("A playlist name is at most 200 characters.")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Make playlist" })).toBeDisabled();
  });

  it("deletes an ended search from its row after asking, and opens the next", async () => {
    renderDiscover();
    await openRun(1);
    const list = screen.getByRole("navigation", { name: "Past digs" });
    const row = within(list)
      .getAllByRole("listitem")
      .find((item) => item.textContent?.includes("Done"))!;
    await openDelete(row);
    const dialog = await screen.findByRole("dialog", { name: /^Delete “Dig of .*”\?$/ });
    install({
      ...bridge,
      listDiscoveryRuns: vi.fn(async () =>
        value({ ...RUNS, runs: RUNS.runs.filter((run) => run.id !== 1), total: 1 }),
      ),
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete dig" }));
    await waitFor(() => expect(bridge.deleteDiscoveryRun).toHaveBeenCalledWith({ run_id: 1 }));
    expect(await screen.findByText(/Deleted the dig/)).toBeInTheDocument();
    await waitFor(() => expect(within(list).getAllByRole("listitem")).toHaveLength(1));
  });

  it("cannot delete a search while it is running, and says why", async () => {
    const running = { ...RUNS.runs[1]!, running: true, outcome: null };
    install({
      listDiscoveryRuns: vi.fn(async () => value({ ...RUNS, runs: [running], total: 1 })),
      getDiscoveryRun: vi.fn(async () => value({ run: running, artists: [], labels: [] })),
      getJob: vi.fn(async (id: string) => ({ id, state: "running" })),
    });
    renderDiscover();
    const more = await screen.findByRole("button", { name: /^More for / });
    // Focusable, and it says why: a keyboard user is told rather than skipped past.
    expect(more).toHaveAttribute("aria-disabled", "true");
    expect(more).toHaveAccessibleName(/A running dig cannot be deleted$/);
    expect(more).not.toBeDisabled();
    fireEvent.click(more);
    expect(screen.queryByRole("menuitem", { name: "Delete this dig…" })).toBeNull();
  });

  it("shows a thin progress line in a running card and not in a finished one", async () => {
    const running = { ...RUNS.runs[1]!, running: true, outcome: null };
    install({
      listDiscoveryRuns: vi.fn(async () =>
        value({ ...RUNS, runs: [running, { ...RUNS.runs[0]!, id: 99 }], total: 2 }),
      ),
      getDiscoveryRun: vi.fn(async () => value({ run: running, artists: [], labels: [] })),
      getJob: vi.fn(async (id: string) => ({ id, state: "running" })),
    });
    renderDiscover();
    const list = await screen.findByRole("navigation", { name: "Past digs" });
    const [first, second] = within(list).getAllByRole("listitem");
    expect(within(first!).getByRole("progressbar")).toBeInTheDocument();
    expect(within(second!).queryByRole("progressbar")).toBeNull();
  });

  it("cancelling the confirmation after the menu's Delete keeps the dig", async () => {
    renderDiscover();
    const list = await screen.findByRole("navigation", { name: "Past digs" });
    await openDelete(within(list).getAllByRole("listitem")[0]!);
    const dialog = await screen.findByRole("dialog", { name: /^Delete “Dig of .*”\?$/ });
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: /^Delete “Dig of .*”\?$/ })).toBeNull());
    expect(bridge.deleteDiscoveryRun).not.toHaveBeenCalled();
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);
  });

  it("leaves the running explainer to the status strip (K17)", async () => {
    const running = { ...RUNS.runs[1]!, running: true, outcome: null };
    install({
      listDiscoveryRuns: vi.fn(async () => value({ ...RUNS, runs: [running], total: 1 })),
      getDiscoveryRun: vi.fn(async () => value({ run: running, artists: [], labels: [] })),
    });
    renderDiscover();
    expect(await screen.findByText(/Running: 7 tracks from 3 charts/)).toBeInTheDocument();
    expect(screen.queryByText(jobExplainer("discovery"), { exact: false })).toBeNull();
    expect(screen.queryByText(/This can take a few minutes/)).toBeNull();
  });

  it("names its tab strip, ties each tab to its panel, and marks the dig list and the results as panes (M474, M459)", async () => {
    renderDiscover();
    await openRun(1);
    expect(screen.getByRole("tablist", { name: "Discover views" })).toBeInTheDocument();
    const tab = screen.getByRole("tab", { name: "Results" });
    expect(tab).toHaveAttribute("aria-controls", "discover-panel-results");
    expect(screen.getByRole("tabpanel", { name: "Results" })).toHaveAttribute("id", "discover-panel-results");
    expect(document.querySelector(".discover-runs-view__list")).toHaveAttribute("data-pane", "digs");
    expect(document.querySelector(".discover-runs-view__detail")).toHaveAttribute("data-pane", "results");
  });

  it("goes back to the list when a search is gone", async () => {
    install({
      getDiscoveryRun: vi.fn(async ({ run_id }: { run_id: number }) =>
        run_id === 1 ? asAnswer(fixture.refusal_run_gone) : header(run_id),
      ),
    });
    renderDiscover();
    await openRun(1);
    await waitFor(() => expect(bridge.listDiscoveryRuns.mock.calls.length).toBeGreaterThan(1));
    expect((await screen.findAllByText(/Stopped because Beatport refused the sign-in/)).length).toBeGreaterThan(0);
  });
});

describe("New dig", () => {
  beforeEach(() => {
    install({ listDiscoveryRuns: vi.fn(async () => asAnswer(fixture.runs_empty)) });
  });

  it("has no repeated New dig heading: the tab is the heading (Q11)", async () => {
    renderDiscover();
    const panel = await openNewSearch();
    expect(within(panel).queryByRole("heading", { name: "New dig" })).toBeNull();
  });

  it("with no library and no digs is one empty page, without the tabs (C230)", async () => {
    const empty = {
      ...OPTIONS,
      artists: { ...OPTIONS.artists, total_values: 0 },
      labels: { ...OPTIONS.labels, total_values: 0 },
    };
    install({
      listDiscoveryRuns: vi.fn(async () => asAnswer(fixture.runs_empty)),
      getDiscoverOptions: vi.fn(async () => value(empty)),
      getLibrarySummary: vi.fn(async () => ({ track_count: 0, playlist_count: 0, playlist_entry_count: 0, library_empty: true, source: null })),
    });
    renderDiscover();
    expect(await screen.findByText("No library yet")).toBeInTheDocument();
    expect(screen.queryByRole("tab")).toBeNull();
    // M350 (D32 A): one grey button; the way to genre charts is in the description.
    const emptyState = screen.getByText("No library yet").closest(".cp-empty-state") as HTMLElement;
    const description = emptyState.querySelector(".cp-empty-state__description") as HTMLElement;
    expect(within(description).getByRole("button", { name: "Dig genre charts" })).toBeInTheDocument();
    expect(emptyState.querySelectorAll(":scope > button, :scope > .cp-button-row")).toHaveLength(1);
    expect(screen.queryByText(/Your library has no artists or labels yet/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Import a Rekordbox file…" }));
    expect(await screen.findByTestId("where")).toHaveTextContent("/library");
  });

  it("brings the whole page back from the empty page's genre charts link (C230)", async () => {
    const empty = {
      ...OPTIONS,
      artists: { ...OPTIONS.artists, total_values: 0 },
      labels: { ...OPTIONS.labels, total_values: 0 },
    };
    install({
      listDiscoveryRuns: vi.fn(async () => asAnswer(fixture.runs_empty)),
      getDiscoverOptions: vi.fn(async () => value(empty)),
      getLibrarySummary: vi.fn(async () => ({ track_count: 0, playlist_count: 0, playlist_entry_count: 0, library_empty: true, source: null })),
    });
    renderDiscover();
    fireEvent.click(await screen.findByRole("button", { name: /Dig genre charts/ }));
    expect(await screen.findByRole("tab", { name: "New dig" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("region", { name: "New dig" })).toBeInTheDocument();
    expect(screen.queryByText("No library yet")).toBeNull();
  });

  it("keeps the dig form when the library has tracks but no artist or label names", async () => {
    const bare = {
      ...OPTIONS,
      artists: { ...OPTIONS.artists, total_values: 0 },
      labels: { ...OPTIONS.labels, total_values: 0 },
    };
    install({
      listDiscoveryRuns: vi.fn(async () => asAnswer(fixture.runs_empty)),
      getDiscoverOptions: vi.fn(async () => value(bare)),
      getLibrarySummary: vi.fn(async () => ({ track_count: 40, playlist_count: 1, playlist_entry_count: 40, library_empty: false, source: null })),
    });
    renderDiscover();
    fireEvent.click(await screen.findByRole("tab", { name: "New dig" }));
    await screen.findByRole("tabpanel", { name: "New dig" });
    expect(screen.queryByText("No library yet")).toBeNull();
  });

  it("has no instruction line under the title (C15a)", async () => {
    renderDiscover();
    const panel = await openNewSearch();
    expect(within(panel).queryByText(/then press Start dig/)).toBeNull();
  });

  it("shows only the genre count in the legend, with the dates in the bar (DSC-5)", async () => {
    renderDiscover();
    const panel = await openNewSearch();
    const genres = within(panel).getByRole("group", { name: "Genres for DJ charts" });
    expect(within(genres).getByText("0 chosen")).toBeInTheDocument();
    expect(within(panel).queryByText(/artists publish charts/)).toBeNull();
    expect(within(panel).queryByText("More options")).toBeNull();
    const bar = within(panel).getByRole("group", { name: "Start a dig" });
    const when = within(panel).getByRole("group", { name: "When" });
    expect(when).toContainElement(within(panel).getByLabelText("From"));
    expect(when).toContainElement(within(panel).getByLabelText("To"));
    expect(bar).toHaveTextContent("from the last 30 days");
  });

  it("starts from the engine's defaults, and asks for what was chosen", async () => {
    renderDiscover();
    const panel = await openNewSearch();
    expect(within(panel).getByLabelText("From")).toHaveValue(OPTIONS.defaults.charts_from);
    expect(within(panel).getByLabelText("To")).toHaveValue(OPTIONS.defaults.charts_to);
    // No genre chosen: the dates are still the releases' window.
    expect(within(panel).getByLabelText("From")).toBeEnabled();
    expect(within(panel).getByText("Every artist in your library (3)")).toBeInTheDocument();

    fireEvent.click(within(panel).getByRole("checkbox", { name: "House" }));
    fireEvent.change(within(panel).getByLabelText("From"), { target: { value: "2026-09-01" } });
    fireEvent.change(within(panel).getByLabelText("To"), { target: { value: "2026-09-30" } });
    fireEvent.click(within(panel).getByRole("button", { name: "Start dig" }));
    await waitFor(() =>
      expect(bridge.startDiscoveryRun).toHaveBeenCalledWith({
        genre_ids: [5],
        artists: null,
        labels: null,
        charts_from: "2026-09-01",
        charts_to: "2026-09-30",
        releases_from: "2026-09-01",
        releases_to: "2026-09-30",
      }),
    );
    expect(
      await screen.findByText("Dig found 7 tracks from 3 charts and 2 releases."),
    ).toBeInTheDocument();
  });

  it("opens Results on the new search when it starts (FLW-15)", async () => {
    renderDiscover();
    const panel = await openNewSearch();
    fireEvent.click(within(panel).getByRole("button", { name: "Start dig" }));
    await waitFor(() =>
      expect(screen.getByRole("tab", { name: "Results" })).toHaveAttribute("aria-selected", "true"),
    );
    expect(screen.queryByRole("region", { name: "New dig" })).toBeNull();
  });

  it("looks for no labels when asked, and for artists as chosen (saved lists are NewRunPanel's)", async () => {
    renderDiscover();
    const panel = await openNewSearch();
    const labels = within(panel).getByRole("group", { name: "Labels" });
    fireEvent.click(within(labels).getByRole("radio", { name: "No labels" }));
    fireEvent.click(within(panel).getByRole("button", { name: "Start dig" }));
    await waitFor(() =>
      expect(bridge.startDiscoveryRun).toHaveBeenCalledWith(
        expect.objectContaining({ artists: null, labels: [] }),
      ),
    );
  });

  it("keeps the form when the tab is left and come back to", async () => {
    renderDiscover();
    const panel = await openNewSearch();
    fireEvent.click(within(panel).getByRole("checkbox", { name: "House" }));
    fireEvent.click(screen.getByRole("tab", { name: "Wantlist" }));
    const again = await openNewSearch();
    expect(within(again).getByRole("checkbox", { name: "House" })).toBeChecked();
  });

  it("shows the engine's refusal in its words", async () => {
    install({
      ...bridge,
      startDiscoveryRun: vi.fn(async () => ({
        value: null,
        refusal: { ...fixture.refusal_note_too_long.refusal, message: "The chart window ends before it starts" },
      })),
    });
    renderDiscover();
    const panel = await openNewSearch();
    fireEvent.click(within(panel).getByRole("button", { name: "Start dig" }));
    expect(await within(panel).findByRole("alert")).toHaveTextContent(
      "The chart window ends before it starts",
    );
  });

  it("opens the search a start began once the engine has made it", async () => {
    const running = { ...RUNS.runs[1]!, id: 3, job_id: "job-1", running: true, outcome: null };
    let listed: DiscoverRunList = fixture.runs_empty.value as unknown as DiscoverRunList;
    install({
      ...bridge,
      listDiscoveryRuns: vi.fn(async () => value(listed)),
      getDiscoveryRun: vi.fn(async () => value({ run: running, artists: [], labels: [] })),
      getJob: vi.fn(async (id: string) => ({ id, state: "running" })),
    });
    render(
      <ScaleProvider>
        <ToastProvider>
          <InspectorSlotProvider>
            <MemoryRouter>
              <DiscoverScreen />
            </MemoryRouter>
          </InspectorSlotProvider>
        </ToastProvider>
      </ScaleProvider>,
    );
    const panel = await openNewSearch();
    listed = { ...listed, runs: [running], total: 1 };
    fireEvent.click(within(panel).getByRole("button", { name: "Start dig" }));
    expect(await screen.findByText("Running: 7 tracks from 3 charts and 2 releases so far.", {}, { timeout: 4000 })).toBeInTheDocument();
  });
});

describe("the wantlist", () => {
  beforeEach(() => {
    localStorage.setItem(DISCOVER_SECTION_STORAGE_KEY, "wantlist");
  });

  const WANTED = fixture.wantlist_all.value as unknown as WantlistPage;

  it("keeps a tab as it was left when another is opened and this one is come back to", async () => {
    renderDiscover();
    await waitFor(() => expect(rowsOf("Wantlist")).toHaveLength(WANTED.total), LOADED);
    fireEvent.change(screen.getByLabelText("Marked bought"), { target: { value: "hide" } });
    fireEvent.click(screen.getByRole("tab", { name: "Results" }));
    // The wantlist is hidden, not taken down.
    // M474: the panel is named by its tab, through the ids the tabs and panels share.
    const panel = document.getElementById("discover-panel-wantlist");
    expect(panel).toHaveAttribute("role", "tabpanel");
    expect(screen.getByRole("tab", { name: "Wantlist" })).toHaveAttribute("aria-controls", "discover-panel-wantlist");
    expect(panel).not.toBeNull();
    expect(panel).toHaveAttribute("hidden");
    fireEvent.click(screen.getByRole("tab", { name: "Wantlist" }));
    expect(screen.getByLabelText("Marked bought")).toHaveValue("hide");
  });

  it("draws the wanted tracks with their note, marks and counts", async () => {
    renderDiscover();
    await waitFor(() => expect(rowsOf("Wantlist")).toHaveLength(WANTED.total), LOADED);
    expect(screen.getByText("For the Friday warm-up")).toBeInTheDocument();
    // One bar over the table (C224): the filters at the left, the counts at the right.
    const bar = actionsBar("Wantlist");
    expect(within(bar).getByLabelText("In your library")).toBeInTheDocument();
    expect(bar).toHaveTextContent(
      `${WANTED.entries} wanted tracks · ${WANTED.bought} bought · ${WANTED.owned} in your library`,
    );
  });

  it("shows every wanted track by default, marking the ones now in your library (FLW-15)", async () => {
    renderDiscover();
    await waitFor(() => expect(rowsOf("Wantlist")).toHaveLength(WANTED.total), LOADED);
    expect(screen.getByLabelText("In your library")).toHaveValue("all");
    expect(screen.getByLabelText("In your library")).toHaveAttribute("title", IN_LIBRARY_EXPLAINER);
    expect(bridge.getWantlist).toHaveBeenCalledWith(expect.objectContaining({ owned: "all" }));
    expect(screen.queryByRole("checkbox", { name: "Hide tracks already in your library" })).toBeNull();
    const marked = rowsOf("Wantlist").filter((row) => within(row).queryByText("In your library"));
    expect(marked).toHaveLength(WANTED.rows.filter((row) => row.owned).length);
    expect(marked.length).toBeGreaterThan(0);
  });

  it("words the filters as In your library and Marked bought, each Any, No or Yes", async () => {
    renderDiscover();
    await waitFor(() => expect(rowsOf("Wantlist")).toHaveLength(WANTED.total), LOADED);
    for (const label of ["In your library", "Marked bought"]) {
      const select = screen.getByLabelText(label);
      expect(within(select).getAllByRole("option").map((option) => option.textContent)).toEqual([
        "Any",
        "No",
        "Yes",
      ]);
    }
  });

  it("opens a wanted track's artist page from its row menu (C196)", async () => {
    renderDiscover();
    await waitFor(() => expect(rowsOf("Wantlist")).toHaveLength(WANTED.total), LOADED);
    const row = rowsOf("Wantlist")[0]!;
    expect(within(row).queryByRole("button", { name: WANTED.rows[0]!.artists[0]! })).toBeNull();
    fireEvent.contextMenu(row, { clientX: 10, clientY: 10 });
    fireEvent.click(within(await screen.findByRole("menu")).getByRole("menuitem", { name: "Open artist page" }));
    expect(await screen.findByTestId("where")).toHaveTextContent("/discover/artist/");
  });

  it("filters by bought and by owned, independently", async () => {
    renderDiscover();
    await waitFor(() => expect(rowsOf("Wantlist")).toHaveLength(WANTED.total), LOADED);
    fireEvent.change(screen.getByLabelText("Marked bought"), { target: { value: "only" } });
    const bought = fixture.wantlist_bought_only.value as unknown as WantlistPage;
    await waitFor(() => expect(rowsOf("Wantlist")).toHaveLength(bought.total), LOADED);
    expect(bridge.getWantlist).toHaveBeenLastCalledWith(
      expect.objectContaining({ owned: "all", bought: "only" }),
    );
    fireEvent.change(screen.getByLabelText("Marked bought"), { target: { value: "all" } });
    fireEvent.change(screen.getByLabelText("In your library"), { target: { value: "hide" } });
    const notOwned = fixture.wantlist_not_owned.value as unknown as WantlistPage;
    await waitFor(() => expect(rowsOf("Wantlist")).toHaveLength(notOwned.total), LOADED);
    expect(bridge.getWantlist).toHaveBeenLastCalledWith(
      expect.objectContaining({ owned: "hide", bought: "all" }),
    );
  });

  it("says the wantlist is empty, and how to fill it", async () => {
    install({ getWantlist: vi.fn(async () => asAnswer(fixture.wantlist_empty)) });
    renderDiscover();
    expect(await screen.findByText("Your wantlist is empty")).toBeInTheDocument();
    // Area 66: an empty list always has its icon.
    expect(screen.getByText("Your wantlist is empty").closest(".cp-empty-state")?.querySelector("svg")).not.toBeNull();
    expect(
      screen.getByText("Add tracks from a dig's results with Add to wantlist."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("toolbar")).toBeNull();
    expect(screen.queryByRole("columnheader")).toBeNull();
    expect(screen.queryByRole("button", { name: "Columns" })).toBeNull();
    expect(screen.queryByLabelText("In your library")).toBeNull();
    expect(screen.queryByText(/Select tracks in a run/)).toBeNull();
  });

  it("always shows a wanted track's actions, enabling each as the selection allows", async () => {
    renderDiscover();
    await waitFor(() => expect(rowsOf("Wantlist").length).toBeGreaterThan(1), LOADED);
    const bar = actionsBar("Wantlist");
    const all = [
      "Add to a Beatport playlist…",
      "Open on Beatport",
      "Edit note…",
      "Mark bought",
      "Remove from wantlist",
    ];
    const enabled = () =>
      within(bar)
        .getAllByRole("button")
        .filter((button) => all.includes(button.textContent ?? "") && !(button as HTMLButtonElement).disabled)
        .map((button) => button.textContent);
    expect(buttonsOf(bar)).toEqual(all);
    expect(enabled()).toEqual(["Add to a Beatport playlist…"]);
    expect(within(bar).getByRole("button", { name: "Edit note…" })).toHaveAttribute(
      "title",
      "Select one track to edit its note",
    );
    const notBought = WANTED.rows.findIndex((row) => row.bought_at === null);
    fireEvent.click(rowsOf("Wantlist")[notBought]!);
    // One track: Open on Beatport and its artist and label pages fold into one Open menu (new D).
    const folded = all.map((name) => (name === "Open on Beatport" ? "Open" : name));
    expect(buttonsOf(bar)).toEqual(folded);
    expect(
      within(bar)
        .getAllByRole("button")
        .filter((button) => folded.includes(button.textContent ?? "") && !(button as HTMLButtonElement).disabled)
        .map((button) => button.textContent),
    ).toEqual(folded);
    const other = WANTED.rows.findIndex((row, index) => index !== notBought && row.bought_at === null);
    fireEvent.click(rowsOf("Wantlist")[other]!, { ctrlKey: true });
    expect(buttonsOf(bar)).toEqual(all);
    expect(enabled()).toEqual(all.filter((name) => name !== "Edit note…"));
    expect(bar).toHaveTextContent("2 selected");
    expect(bar.textContent?.match(/selected/g)).toHaveLength(1);
  });

  it("marks a track bought, and un-marks one that was", async () => {
    renderDiscover();
    await waitFor(() => expect(rowsOf("Wantlist").length).toBeGreaterThan(1), LOADED);
    const notBought = WANTED.rows.findIndex((row) => row.bought_at === null);
    fireEvent.click(rowsOf("Wantlist")[notBought]!);
    fireEvent.click(screen.getByRole("button", { name: "Mark bought" }));
    await waitFor(() =>
      expect(bridge.setWantlistBought).toHaveBeenCalledWith({
        track_ids: [WANTED.rows[notBought]!.beatport_track_id],
        bought: true,
      }),
    );
    expect(await screen.findByText(fixture.wantlist_bought.value.message)).toBeInTheDocument();

    const bought = WANTED.rows.findIndex((row) => row.bought_at !== null);
    fireEvent.click(rowsOf("Wantlist")[bought]!);
    fireEvent.click(screen.getByRole("button", { name: "Mark not bought" }));
    await waitFor(() =>
      expect(bridge.setWantlistBought).toHaveBeenLastCalledWith({
        track_ids: [WANTED.rows[bought]!.beatport_track_id],
        bought: false,
      }),
    );
  });

  it("removes tracks and says so", async () => {
    renderDiscover();
    await waitFor(() => expect(rowsOf("Wantlist").length).toBeGreaterThan(1), LOADED);
    fireEvent.click(rowsOf("Wantlist")[0]!);
    fireEvent.click(screen.getByRole("button", { name: "Remove from wantlist" }));
    expect(await screen.findByText("Removed 2 tracks from the wantlist")).toBeInTheDocument();
    expect(actionsBar("Wantlist")).not.toHaveTextContent("selected");
  });

  it("offers Undo on a removal that adds the same tracks back", async () => {
    renderDiscover();
    await waitFor(() => expect(rowsOf("Wantlist").length).toBeGreaterThan(1), LOADED);
    fireEvent.click(rowsOf("Wantlist")[0]!);
    fireEvent.click(screen.getByRole("button", { name: "Remove from wantlist" }));
    expect(await screen.findByText("Removed 2 tracks from the wantlist")).toBeInTheDocument();

    fireEvent.click(await screen.findByRole("button", { name: "Undo" }));

    await waitFor(() => expect(bridge.addToWantlist).toHaveBeenCalledWith({ track_ids: [1, 7] }));
  });

  it("edits a note, and keeps the text when the engine refuses it", async () => {
    install({ setWantlistNote: vi.fn(async () => asAnswer(fixture.refusal_note_too_long)) });
    renderDiscover();
    await waitFor(() => expect(rowsOf("Wantlist").length).toBeGreaterThan(0), LOADED);
    fireEvent.click(rowsOf("Wantlist")[0]!);
    fireEvent.click(screen.getByRole("button", { name: "Edit note…" }));
    const dialog = await screen.findByRole("dialog", { name: "Edit note" });
    fireEvent.change(within(dialog).getByLabelText("Note"), { target: { value: "Ask the shop" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save note" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "A note is at most 1000 characters",
    );
    expect(within(dialog).getByLabelText("Note")).toHaveValue("Ask the shop");
    // The one text area (area 78): the shared box, not a page style of its own.
    expect(within(dialog).getByLabelText("Note")).toHaveClass("cp-textarea");

    bridge.setWantlistNote!.mockResolvedValue(asAnswer(fixture.wantlist_noted));
    fireEvent.click(within(dialog).getByRole("button", { name: "Save note" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(bridge.setWantlistNote).toHaveBeenLastCalledWith({
      track_id: WANTED.rows[0]!.beatport_track_id,
      note: "Ask the shop",
    });
  });

  it("makes a playlist of every track the list shows, read from the engine, in its order", async () => {
    renderDiscover();
    await waitFor(() => expect(rowsOf("Wantlist").length).toBeGreaterThan(0), LOADED);
    fireEvent.click(screen.getByRole("button", { name: "Add to a Beatport playlist…" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Make playlist" }));
    await waitFor(() =>
      expect(bridge.startBeatportPlaylistPush).toHaveBeenCalledWith({
        name: OPTIONS.defaults.playlist_name,
        include_owned: false,
        track_ids: WANTED.rows.map((row) => row.beatport_track_id),
      }),
    );
  });
});

describe("a refusal a start met (C19d)", () => {
  it("survives leaving the page and coming back, with no new read of the options", async () => {
    install({
      listDiscoveryRuns: vi.fn(async () => asAnswer(fixture.runs_empty)),
      startDiscoveryRun: vi.fn(async () => asAnswer(fixture.refusal_no_token)),
    });
    const Page = ({ shown }: { shown: boolean }) => (
      <ScaleProvider>
        <ToastProvider>
          <InspectorSlotProvider>
            <MemoryRouter initialEntries={["/discover"]}>
              <Activity mode={shown ? "visible" : "hidden"}>
                <DiscoverScreen />
              </Activity>
            </MemoryRouter>
          </InspectorSlotProvider>
        </ToastProvider>
      </ScaleProvider>
    );
    const view = render(<Page shown />);
    await openNewSearch();
    fireEvent.click(await screen.findByRole("checkbox", { name: "House" }));
    fireEvent.click(screen.getByRole("button", { name: "Start dig" }));
    const headline = "Sign in to Beatport to search its charts and releases.";
    expect(await screen.findByText(headline)).toBeInTheDocument();
    const reads = bridge.getDiscoverOptions!.mock.calls.length;

    view.rerender(<Page shown={false} />);
    view.rerender(<Page shown />);
    await act(async () => {});

    expect(screen.getByText(headline)).toBeInTheDocument();
    expect(bridge.getDiscoverOptions!.mock.calls.length).toBe(reads);
  });
});

describe("revisiting the page (C19d)", () => {
  it("revisit shows the old value immediately and refetches after an announce", async () => {
    install();
    const first = renderDiscover();
    const list = await screen.findByRole("navigation", { name: "Past digs" }, LOADED);
    expect(within(list).getAllByRole("button").length).toBeGreaterThan(1);
    first.unmount();
    const reads = () => ({
      options: bridge.getDiscoverOptions.mock.calls.length,
      runs: bridge.listDiscoveryRuns.mock.calls.length,
    });
    const before = reads();

    renderDiscover();
    // The first render: no "Opening Discover…", the tabs and the past searches are there.
    expect(screen.queryByText("Opening Discover…")).toBeNull();
    expect(screen.getByRole("tab", { name: "Results" })).toBeInTheDocument();
    expect(screen.queryByText("Reading your searches…")).toBeNull();
    expect(screen.getByRole("navigation", { name: "Past digs" })).toBeInTheDocument();
    await act(async () => {});
    expect(reads()).toEqual(before);

    bridge.listDiscoveryRuns.mockResolvedValue(value({ ...RUNS, runs: RUNS.runs.filter((run) => run.id === 1), total: 1 }));
    act(() => invalidateReads(["discover"]));
    const failed = () =>
      within(screen.getByRole("navigation", { name: "Past digs" }))
        .getAllByRole("button")
        .some((button) => button.textContent?.includes("Stopped"));
    expect(failed()).toBe(true);
    await waitFor(() => expect(failed()).toBe(false));
    await waitFor(() => expect(reads()).toEqual({ options: before.options + 1, runs: before.runs + 1 }));
  });
});

describe("Discover accessibility (HARDEN-08)", () => {
  it("has no WCAG 2.2 A or AA violations on Results, with a dig's tracks showing", async () => {
    renderDiscover();
    await openRun(1);
    await waitFor(() => expect(rowsOf("Tracks this dig found").length).toBeGreaterThan(0), LOADED);
    await expectNoAxeViolations();
  });

  it("has none on Results with a track picked and its action bar showing", async () => {
    renderDiscover();
    await openRun(1);
    await waitFor(() => expect(rowsOf("Tracks this dig found").length).toBeGreaterThan(0), LOADED);
    fireEvent.click(rowsOf("Tracks this dig found")[0]!);
    await screen.findByRole("toolbar", { name: /Tracks this dig found: actions/ });
    await expectNoAxeViolations();
  });

  it("has none on New dig", async () => {
    renderDiscover();
    await openNewSearch();
    await expectNoAxeViolations();
  });

  it("has none on the Wantlist", async () => {
    localStorage.setItem(DISCOVER_SECTION_STORAGE_KEY, "wantlist");
    renderDiscover();
    await waitFor(() => expect(rowsOf("Wantlist").length).toBeGreaterThan(0), LOADED);
    expect(actionsBar("Wantlist")).toBeInTheDocument();
    await expectNoAxeViolations();
  });
});

describe("the Following tab", () => {
  beforeEach(() => {
    localStorage.setItem(FOLLOW_PERIOD_STORAGE_KEY, JSON.stringify({ kind: "new" }));
  });
  const followsList = (count: number) =>
    vi.fn(async () =>
      value({ follows: [], new_count: count, count, period: { since: null, until: null } }),
    );

  it("shows a count of new tracks after the name when there are some", async () => {
    install({ getFollows: followsList(14) });
    renderDiscover();
    const tab = await screen.findByRole("tab", { name: /^Following/ });
    await waitFor(() => expect(tab).toHaveTextContent("14"), LOADED);
  });

  it("shows no count when nothing is new, or when the follows cannot be read", async () => {
    install({ getFollows: followsList(0) });
    const first = renderDiscover();
    await screen.findByRole("tab", { name: "Following" });
    await waitFor(() => expect(bridge.getFollows).toHaveBeenCalled());
    expect(screen.getByRole("tab", { name: "Following" }).textContent).toBe("Following");
    first.unmount();

    install({ getFollows: vi.fn().mockRejectedValue(new Error("offline")) });
    renderDiscover();
    expect((await screen.findByRole("tab", { name: "Following" })).textContent).toBe("Following");
  });

  it("opens on the suggestions with nobody followed, and remembers the tab", async () => {
    install({
      getFollows: followsList(0),
      getFollowSuggestions: vi.fn(async () =>
        value({
          suggestions: [{ kind: "artist", beatport_id: 1, name: "Amsel", track_count: 42, followed: false }],
        }),
      ),
    });
    renderDiscover();
    fireEvent.click(await screen.findByRole("tab", { name: "Following" }));
    expect(localStorage.getItem(DISCOVER_SECTION_STORAGE_KEY)).toBe("following");
    expect(await screen.findByRole("heading", { name: "Follow artists and labels" })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Follow Amsel" })).toBeInTheDocument();
  });

  it("reads the count again when the page is shown again, not while it is hidden", async () => {
    install({ getFollows: followsList(2) });
    const ui = (active: boolean) => (
      <PageActiveContext.Provider value={active}>
        <ScaleProvider>
          <ToastProvider>
            <InspectorSlotProvider>
              <MemoryRouter initialEntries={["/discover"]}>
                <Routes>
                  <Route path="/discover" element={<DiscoverScreen />} />
                </Routes>
              </MemoryRouter>
            </InspectorSlotProvider>
          </ToastProvider>
        </ScaleProvider>
      </PageActiveContext.Provider>
    );
    const view = render(ui(true));
    await waitFor(() => expect(bridge.getFollows).toHaveBeenCalledTimes(1));
    view.rerender(ui(false));
    await act(async () => {});
    expect(bridge.getFollows).toHaveBeenCalledTimes(1);
    view.rerender(ui(true));
    await waitFor(() => expect(bridge.getFollows).toHaveBeenCalledTimes(2));
  });

  it("marks what was new as seen once, when another tab is chosen", async () => {
    const amsel = {
      kind: "artist",
      beatport_id: 1,
      name: "Amsel",
      followed_at: "2026-11-01T00:00:00Z",
      seen_through: "2026-11-06",
      new_count: 2,
      checked_at: null,
      state: null,
    };
    install({
      // Once marked, the engine counts nothing new.
      getFollows: vi.fn(async () =>
        value({ follows: [amsel], new_count: bridge.markFollowsSeen?.mock.calls.length ? 0 : 2 }),
      ),
      getFollowFeed: vi.fn(async () =>
        value({
          rows: [],
          total: 2,
          new_total: 2,
          hidden_owned: 0,
          checked_at: null,
          unchecked: 0,
          states: [],
          follow_count: 1,
          window: { kind: null, beatport_id: null, owned: "hide", offset: 0, limit: 100 },
        }),
      ),
      startFollowsCheck: vi.fn(async () => value({ id: "job-follows", type: "follows_check", state: "queued" })),
      markFollowsSeen: vi.fn(async () => value({ changed: 1, seen_through: "2026-11-13" })),
    });
    renderDiscover();
    fireEvent.click(await screen.findByRole("tab", { name: /^Following/ }));
    await screen.findByRole("navigation", { name: "Followed artists and labels" }, LOADED);
    expect(bridge.markFollowsSeen).not.toHaveBeenCalled();
    // The automatic check has ended: leaving while it runs marks nothing, by design.
    await waitFor(() => expect(bridge.getJobResults).toHaveBeenCalled(), LOADED);
    await act(async () => {});

    fireEvent.click(screen.getByRole("tab", { name: "Wantlist" }));
    await waitFor(() => expect(bridge.markFollowsSeen).toHaveBeenCalledTimes(1));
    expect(bridge.markFollowsSeen).toHaveBeenCalledWith({});
    // The count after the name goes with it.
    await waitFor(() => expect(screen.getByRole("tab", { name: "Following" })).toBeInTheDocument(), LOADED);

    fireEvent.click(screen.getByRole("tab", { name: "Results" }));
    expect(bridge.markFollowsSeen).toHaveBeenCalledTimes(1);
  });

  it("reads the count from the engine only after the mark is answered, never sets 0 itself", async () => {
    const amsel = {
      kind: "artist",
      beatport_id: 1,
      name: "Amsel",
      followed_at: "2026-11-01T00:00:00Z",
      seen_through: "2026-11-06",
      new_count: 2,
      checked_at: null,
      state: null,
    };
    let answer: (value: unknown) => void = () => {};
    let marked = false;
    install({
      getFollows: vi.fn(async () => value({ follows: [amsel], new_count: marked ? 1 : 2 })),
      getFollowFeed: vi.fn(async () =>
        value({
          rows: [],
          total: 2,
          new_total: 2,
          hidden_owned: 0,
          checked_at: null,
          unchecked: 0,
          states: [],
          follow_count: 1,
          window: { kind: null, beatport_id: null, owned: "hide", offset: 0, limit: 100 },
        }),
      ),
      startFollowsCheck: vi.fn(async () => value({ id: "job-follows", type: "follows_check", state: "queued" })),
      markFollowsSeen: vi.fn(
        () =>
          new Promise((resolve) => {
            answer = resolve;
          }),
      ),
    });
    renderDiscover();
    fireEvent.click(await screen.findByRole("tab", { name: /^Following/ }));
    await screen.findByRole("navigation", { name: "Followed artists and labels" }, LOADED);
    // The automatic check has ended: leaving while it runs marks nothing, by design.
    await waitFor(() => expect(bridge.getJobResults).toHaveBeenCalled(), LOADED);
    await act(async () => {});
    const reads = (bridge.getFollows as ReturnType<typeof vi.fn>).mock.calls.length;

    fireEvent.click(screen.getByRole("tab", { name: "Wantlist" }));
    await waitFor(() => expect(bridge.markFollowsSeen).toHaveBeenCalledTimes(1));
    await act(async () => {});
    // No racing read while the mark is out, and no local 0.
    expect((bridge.getFollows as ReturnType<typeof vi.fn>).mock.calls.length).toBe(reads);
    expect(screen.getByRole("tab", { name: /^Following/ })).toHaveTextContent("2");

    // Only the engine's answer after the mark says what is still new (here, a track found since).
    marked = true;
    answer(value({ changed: 1, seen_through: "2026-11-13" }));
    await waitFor(() => expect(screen.getByRole("tab", { name: /^Following/ })).toHaveTextContent("1"), LOADED);
  });
});
