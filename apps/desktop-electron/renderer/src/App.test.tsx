/**
 * Every screen renders inside the shell frame.
 *
 * SHELL-01 replaced a centered flex column with a grid, and every existing
 * screen was authored against the old container. That makes "does each screen
 * still mount and render its content into the shell's content region" the
 * question this step most needs answered, and a spot check of one screen would
 * not answer it — so all five routes are exercised here.
 *
 * The engine bridge is absent (no `window.cuepoint`), which is a state every
 * screen already has to tolerate: the renderer runs in a browser tab during
 * development.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import App from "./App";
import { LAST_DESTINATION_STORAGE_KEY } from "./components/shell";
import { expectNoAxeViolations } from "./test/axe";

/**
 * What home shows without an engine: the Library's import prompt. Home is the
 * Library since Tools retired (DEC-100).
 */
const HOME = /No library yet/i;

/**
 * Settings is the heaviest screen to mount; on a busy CI runner its first
 * render alone can pass the 1 s default, so its waits get the same bound as
 * the Prepare tests' route loads.
 */
const LOADED = { timeout: 3000 };

/**
 * What is on screen among `nodes`. A page the user has left stays mounted but hidden
 * (KeptPages), so "the Library is not showing" cannot be read from the page's text being absent.
 */
function onScreen(nodes: HTMLElement[]): HTMLElement[] {
  return nodes.filter((node) => !node.closest("[style*='display: none']"));
}

/** Several screens also link to Settings, so navigation is driven from the nav. */
function navLink(name: string): HTMLElement {
  return within(screen.getByRole("navigation", { name: /main navigation/i })).getByRole(
    "link",
    { name },
  );
}

/** `marker` is text unique to that screen, so a route that silently rendered
 * nothing (or rendered the wrong screen) fails rather than passing on the mere
 * presence of a `.screen` element. */
const ROUTES = [
  // Without `window.cuepoint` the Library page is its import prompt.
  { link: "Library", marker: /No library yet/i },
  { link: "Clean", marker: /^Clean$/ },
  { link: "Discover", marker: /^Discover could not open$/ },
  { link: "Prepare", marker: /^Prepare$/ },
  { link: "Settings", marker: /^Settings$/ },
];

describe("App shell", () => {
  let consoleError: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    // A fresh launch's storage. afterEach clears it too, but the previous test's
    // page can still store its last destination after that (a redirect to
    // Statistics left "statistics", so the next test opened there, not on home).
    localStorage.clear();
    // The onboarding dialog would otherwise open over the shell on first run
    // and swallow the navigation clicks.
    localStorage.setItem("cuepoint-onboarding-complete", "1");
    localStorage.setItem("cuepoint-phase14-note-seen", "1");
    // The app uses a hash router, and jsdom keeps `location.hash` for the whole
    // file. Clearing it is what makes each test start like a fresh launch
    // rather than inheriting the previous test's route.
    window.location.hash = "";
    // jsdom implements neither of these; without stubs they report through the
    // virtual console as errors and defeat the console assertion below.
    window.scrollTo = vi.fn();
    Element.prototype.scrollTo = vi.fn();
    consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
  });

  afterEach(() => {
    consoleError.mockRestore();
    localStorage.clear();
  });

  it("has one menu bar, the native one: nothing is drawn in the window (FLW-20)", () => {
    const { container } = render(<App />);

    expect(container.querySelector(".app-shell__menubar, .app-menu-bar")).toBeNull();
    expect(screen.queryByRole("button", { name: "Help" })).not.toBeInTheDocument();
  });

  it("opens the shortcuts list on F1", async () => {
    render(<App />);

    fireEvent.keyDown(window, { key: "F1" });
    expect(await screen.findByRole("dialog", { name: /keyboard shortcuts/i })).toBeInTheDocument();
  });

  it.each([
    ["Get help", /^get help$/i],
    ["Keyboard shortcuts", /keyboard shortcuts/i],
    ["About CuePoint", /about cuepoint/i],
  ])("opens %s from Settings › About & updates, as the menu does (M489)", async (label, dialog) => {
    render(<App />);
    act(() => {
      window.location.hash = "#/settings";
    });
    await screen.findByRole("heading", { level: 1, name: "Settings" }, LOADED);
    fireEvent.click(screen.getByRole("button", { name: label }));
    expect(await screen.findByRole("dialog", { name: dialog })).toBeInTheDocument();
  });

  it("leaves F1 to a dialog that is already open (C201)", () => {
    render(
      <>
        <div role="dialog" aria-modal="true" aria-label="Something else" />
        <App />
      </>,
    );

    fireEvent.keyDown(window, { key: "F1" });
    expect(screen.queryByRole("dialog", { name: /keyboard shortcuts/i })).not.toBeInTheDocument();
  });

  it("has no header band; search is the sidebar's button (K8)", () => {
    const { container } = render(<App />);

    expect(container.querySelector(".app-shell__header, .cp-shell-header")).toBeNull();
    expect(container.querySelector("[role='search']")).toBeNull();
    expect(screen.getByRole("button", { name: /^Search/ })).toBeInTheDocument();
  });

  it("opens the search dialog on Ctrl+K from the one host App mounts, outside the sidebar (K8)", async () => {
    render(<App />);
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    const dialog = await screen.findByRole("dialog", { name: "Search library" });
    expect(screen.getByRole("navigation", { name: /main navigation/i })).not.toContainElement(dialog);
  });

  it("renders exactly one main region", () => {
    const { container } = render(<App />);
    expect(container.querySelectorAll("main")).toHaveLength(1);
  });

  it("renders the sidebar region", () => {
    const { container } = render(<App />);

    expect(container.querySelector(".app-shell__sidebar .cp-sidebar")).not.toBeNull();
  });

  it("renders the inspector region", () => {
    const { container } = render(<App />);

    expect(container.querySelector(".app-shell__inspector")).not.toBeNull();
  });

  it("keeps the inspector mounted across navigation (DEC-018)", async () => {
    // The promise DEC-018 makes: the Inspector lives in the shell, not in a
    // screen, so moving between destinations never unmounts it. Widths and
    // selections survive navigation because of this, not in spite of it.
    const user = userEvent.setup();
    const { container } = render(<App />);
    const before = container.querySelector(".app-shell__inspector");

    await user.click(navLink("Settings"));
    await screen.findByRole("heading", { level: 1, name: "Settings" }, LOADED);

    expect(container.querySelector(".app-shell__inspector")).toBe(before);
  });

  // Round 3 (M501): the window and task bar name the page, or the track while one plays.
  it("names the page in the window title", async () => {
    const user = userEvent.setup();
    render(<App />);
    await user.click(navLink("Settings"));
    await screen.findByRole("heading", { level: 1, name: "Settings" }, LOADED);

    await waitFor(() => expect(document.title).toBe("Settings - CuePoint"));
  });

  it("draws no player bar before anything has played (I6, DEC-053)", async () => {
    const idle = {
      status: { available: true, running: true, reconnecting: false, restartAttempts: 0 },
      playback: { filePath: null, playing: false, paused: false, positionSeconds: null, durationSeconds: null, volume: 80, muted: false },
      queue: { length: 0, currentId: null, currentIndex: 0, currentItem: null, shuffle: false, repeat: "off" },
    };
    const previous = window.cuepoint;
    const getState = vi.fn().mockResolvedValue(idle);
    window.cuepoint = {
      ...(previous ?? {}),
      player: { getState, subscribeState: vi.fn((cb: (s: unknown) => void) => { cb(idle); return vi.fn(); }) },
    } as unknown as typeof window.cuepoint;
    try {
      const { container } = render(<App />);
      await waitFor(() => expect(getState).toHaveBeenCalled());

      const player = container.querySelector(".app-shell__player");
      expect(player).not.toBeNull();
      expect(container.querySelector(".cp-player-bar")).toBeNull();
      expect(player).not.toHaveTextContent("Nothing playing");
    } finally {
      window.cuepoint = previous as typeof window.cuepoint;
    }
  });

  it("offers no Details toggle on a page with nothing to inspect (M490)", async () => {
    const user = userEvent.setup();
    render(<App />);
    await user.click(navLink("Settings"));
    await screen.findByRole("heading", { level: 1, name: "Settings" }, LOADED);

    const header = screen.getByRole("heading", { level: 1, name: "Settings" }).closest(".cp-screen-header")!;
    expect(within(header as HTMLElement).queryByRole("button", { name: "Track details" })).toBeNull();
    expect(screen.queryByRole("complementary", { name: "Track details" })).toBeNull();
  });

  it("opens the playing track in the Library, and its artist in Discover, from the bar (BAR-4)", async () => {
    const user = userEvent.setup();
    const playing = {
      id: "q1",
      trackId: 7,
      filePath: "/music/strobe.flac",
      title: "Strobe",
      artist: "deadmau5",
      key: "8A",
      bpm: 128,
      durationSeconds: 600,
      status: "playing",
    };
    const state = {
      status: { available: true, running: true, reconnecting: false, restartAttempts: 0 },
      playback: {
        filePath: playing.filePath,
        playing: true,
        paused: false,
        positionSeconds: 1,
        durationSeconds: 600,
        volume: 80,
        muted: false,
      },
      queue: {
        length: 1,
        currentId: "q1",
        currentIndex: 0,
        currentItem: playing,
        shuffle: false,
        repeat: "off",
      },
      audio: {},
    };
    window.cuepoint = {
      player: {
        getState: vi.fn().mockResolvedValue(state),
        subscribeState: vi.fn((onState: (s: unknown) => void) => {
          onState(state);
          return vi.fn();
        }),
      },
    } as unknown as typeof window.cuepoint;
    try {
      render(<App />);
      await user.click(navLink("Settings"));
      await screen.findByRole("heading", { level: 1, name: "Settings" }, LOADED);

      await user.click(await screen.findByRole("button", { name: "Strobe" }));
      expect(window.location.hash).toBe("#/library");

      await user.click(await screen.findByRole("button", { name: "deadmau5" }));
      expect(window.location.hash).toBe(`#/discover/artist/${encodeURIComponent("name:deadmau5")}`);
    } finally {
      delete (window as { cuepoint?: unknown }).cuepoint;
    }
  });

  it("renders the status strip", () => {
    const { container } = render(<App />);

    expect(container.querySelector(".app-shell__status .cp-status")).not.toBeNull();
  });

  it("reports engine state in one place, not two", () => {
    // The floating banner was retired in SHELL-07 rather than left alongside
    // the strip: two reporters of the same state can disagree.
    const { container } = render(<App />);

    expect(container.querySelector(".engine-status")).toBeNull();
    expect(container.querySelectorAll(".cp-status__engine")).toHaveLength(1);
  });

  it.each(ROUTES)("renders the $link screen inside the content region", async ({ link, marker }) => {
    const user = userEvent.setup();
    const { container } = render(<App />);

    await user.click(navLink(link));

    const main = container.querySelector("main.app-main");
    await waitFor(() => {
      expect(main?.querySelector(".screen")).not.toBeNull();
    });
    expect(within(main as HTMLElement).getByText(marker)).toBeInTheDocument();
  });

  it("navigates every route without a console error", async () => {
    const user = userEvent.setup();
    render(<App />);

    for (const route of ROUTES) {
      await user.click(navLink(route.link));
    }

    expect(consoleError).not.toHaveBeenCalled();
  });

  describe("launch destination (DEC-027)", () => {
    it("opens on the Library when nothing is stored (DEC-100)", async () => {
      render(<App />);

      expect(await screen.findByText(HOME)).toBeInTheDocument();
      expect(window.location.hash).toBe("#/library");
      expect(navLink("Library")).toHaveAttribute("aria-current", "page");
    });

    it("reopens on the last-visited destination", async () => {
      const user = userEvent.setup();
      const first = render(<App />);
      await user.click(navLink("Settings"));
      await screen.findByRole("heading", { level: 1, name: "Settings" }, LOADED);
      first.unmount();

      // A fresh mount stands in for a fresh launch: the router starts at "/"
      // either way, and only what is stored can bring it back.
      render(<App />);

      expect(await screen.findByRole("heading", { level: 1, name: "Settings" }, LOADED)).toBeInTheDocument();
    });

    it.each([
      ["a destination that no longer exists", "a-page-that-was-removed"],
      ["a malformed value", "{}"],
      ["an empty value", ""],
    ])("falls back to home given %s, without a blank content area", async (_case, stored) => {
      localStorage.setItem(LAST_DESTINATION_STORAGE_KEY, stored);

      const { container } = render(<App />);

      expect(await screen.findByText(HOME)).toBeInTheDocument();
      // The failure this step exists to fix is chrome with an empty content
      // area, which "did it render home" alone would not catch.
      expect(container.querySelector("main.app-main .screen")).not.toBeNull();
      expect(consoleError).not.toHaveBeenCalled();
    });

    it("does not drag the user back to the restored page after navigating", async () => {
      const user = userEvent.setup();
      localStorage.setItem(LAST_DESTINATION_STORAGE_KEY, "settings");
      render(<App />);
      await screen.findByRole("heading", { level: 1, name: "Settings" }, LOADED);

      await user.click(navLink("Discover"));

      expect(await screen.findByText(/^Discover could not open$/)).toBeInTheDocument();
    });

    it("remembers the destination it navigated to", async () => {
      const user = userEvent.setup();
      render(<App />);

      await user.click(navLink("Discover"));
      await screen.findByText(/^Discover could not open$/);

      expect(localStorage.getItem(LAST_DESTINATION_STORAGE_KEY)).toBe("discover");
    });

    it("reopens on Clean for someone who was last on inKey (DEC-071)", async () => {
      localStorage.setItem(LAST_DESTINATION_STORAGE_KEY, "match");
      const { container } = render(<App />);

      await waitFor(() => expect(window.location.hash).toBe("#/clean"));
      expect(within(container.querySelector("main.app-main") as HTMLElement).getByText(/^Clean$/)).toBeInTheDocument();
      expect(consoleError).not.toHaveBeenCalled();
    });
  });

  /** K3: Clean lost its Health and Fix values tabs; their old addresses go where they went. */
  describe("the removed Clean tabs", () => {
    it.each([
      ["#/clean?section=health", "#/statistics"],
      ["#/clean?section=fix", "#/library"],
    ])("send %s to %s", async (from, to) => {
      render(<App />);
      await screen.findByText(HOME);

      act(() => {
        window.location.hash = from;
      });

      await waitFor(() => expect(window.location.hash).toBe(to));
      expect(consoleError).not.toHaveBeenCalled();
    });
  });

  /**
   * DEC-071: inKey and Results are gone from Tools, and their paths land on
   * Clean rather than on home, so a bookmark still arrives where matching is.
   */
  describe("the retired inKey and Results pages", () => {
    it("are not in the sidebar", () => {
      render(<App />);
      const nav = screen.getByRole("navigation", { name: /main navigation/i });
      expect(within(nav).queryByRole("link", { name: "inKey" })).toBeNull();
      expect(within(nav).queryByRole("link", { name: "Results" })).toBeNull();
      expect(within(nav).getByRole("link", { name: "Clean" })).toBeInTheDocument();
    });

    it.each(["#/match", "#/results"])("redirect %s to Clean", async (hash) => {
      const { container } = render(<App />);
      await screen.findByText(HOME);

      // After mounting: launch points the URL at the remembered page, so a
      // link followed inside the running app is what reaches the router.
      act(() => {
        window.location.hash = hash;
      });

      await waitFor(() => expect(window.location.hash).toBe("#/clean"));
      const main = container.querySelector("main.app-main") as HTMLElement;
      expect(await within(main).findByText(/^Clean$/)).toBeInTheDocument();
      expect(onScreen(within(main).queryAllByText(HOME))).toEqual([]);
      expect(consoleError).not.toHaveBeenCalled();
    });

    it("remembers Clean, not the retired page, after a redirect", async () => {
      render(<App />);
      await screen.findByText(HOME);

      act(() => {
        window.location.hash = "#/results";
      });

      await waitFor(() =>
        expect(localStorage.getItem(LAST_DESTINATION_STORAGE_KEY)).toBe("clean"),
      );
    });
  });

  /**
   * DEC-100: Tools and inCrate are gone from the sidebar. `/` was Tools'
   * landing page and now lands on the Library; `/incrate` lands on Discover;
   * a remembered `tools` or `incrate` does the same on launch.
   */
  describe("the retired Tools and inCrate pages (DISCOVER-12)", () => {
    it("are not in the sidebar", () => {
      render(<App />);
      const nav = screen.getByRole("navigation", { name: /main navigation/i });
      expect(within(nav).queryByRole("link", { name: "Tools" })).toBeNull();
      expect(within(nav).queryByRole("link", { name: "inCrate" })).toBeNull();
      expect(within(nav).queryByText("Tools")).toBeNull();
    });

    it.each([
      ["#/incrate", "#/discover", /^Discover could not open$/],
      ["#/", "#/library", HOME],
      ["#/not-a-page", "#/library", HOME],
    ])("sends %s to %s", async (hash, target, marker) => {
      const { container } = render(<App />);
      await screen.findByText(HOME);
      act(() => {
        window.location.hash = "#/settings";
      });
      await screen.findByRole("heading", { level: 1, name: "Settings" }, LOADED);

      act(() => {
        window.location.hash = hash;
      });

      await waitFor(() => expect(window.location.hash).toBe(target));
      const main = container.querySelector("main.app-main") as HTMLElement;
      expect(await within(main).findByText(marker)).toBeInTheDocument();
      expect(consoleError).not.toHaveBeenCalled();
    });

    it.each([
      ["incrate", "#/discover", /^Discover could not open$/],
      ["tools", "#/library", HOME],
    ])("reopens a remembered %s on %s", async (stored, target, marker) => {
      localStorage.setItem(LAST_DESTINATION_STORAGE_KEY, stored);
      const { container } = render(<App />);

      await waitFor(() => expect(window.location.hash).toBe(target));
      const main = container.querySelector("main.app-main") as HTMLElement;
      expect(await within(main).findByText(marker)).toBeInTheDocument();
      expect(consoleError).not.toHaveBeenCalled();
    });

    it("remembers the page the redirect reached, not the retired id", async () => {
      render(<App />);
      await screen.findByText(HOME);

      act(() => {
        window.location.hash = "#/incrate";
      });

      await waitFor(() =>
        expect(localStorage.getItem(LAST_DESTINATION_STORAGE_KEY)).toBe("discover"),
      );
    });
  });

  /**
   * DISCOVER-11: Artist and Label pages and Similar tracks are routes under
   * Discover (DEC-094), not destinations: Discover stays lit on them, and the
   * app remembers Discover, not the page.
   */
  describe("the pages under Discover (DISCOVER-11)", () => {
    it.each([
      ["#/discover/artist/name%3AKiko", /This page could not open/],
      ["#/discover/label/bp%3A40211", /This page could not open/],
      ["#/discover/similar/12", /Similar tracks could not open/],
    ])("routes %s to its page, with Discover lit", async (hash, marker) => {
      const { container } = render(<App />);
      await screen.findByText(HOME);

      act(() => {
        window.location.hash = hash;
      });

      const main = container.querySelector("main.app-main") as HTMLElement;
      expect(await within(main).findByText(marker)).toBeInTheDocument();
      expect(onScreen(within(main).queryAllByText(HOME))).toEqual([]);
      expect(navLink("Discover")).toHaveAttribute("aria-current", "page");
      await waitFor(() =>
        expect(localStorage.getItem(LAST_DESTINATION_STORAGE_KEY)).toBe("discover"),
      );
      expect(consoleError).not.toHaveBeenCalled();
    });

    it("reopens on Discover, not on the page", async () => {
      const first = render(<App />);
      await screen.findByText(HOME);
      act(() => {
        window.location.hash = "#/discover/artist/name%3AKiko";
      });
      await waitFor(() =>
        expect(localStorage.getItem(LAST_DESTINATION_STORAGE_KEY)).toBe("discover"),
      );
      first.unmount();
      window.location.hash = "";

      render(<App />);

      expect(window.location.hash).toBe("#/discover");
    });
  });

  /**
   * PREP-10: a Set is a page of Prepare (DEC-104), as an Artist page is of
   * Discover: Prepare stays lit on it, and the app remembers Prepare, which
   * reopens its own last Set.
   */
  describe("a Set on the Prepare page (PREP-10)", () => {
    it("routes a Set's address to Prepare, with Prepare lit and remembered", async () => {
      const { container } = render(<App />);
      await screen.findByText(HOME);

      act(() => {
        window.location.hash = "#/prepare/12";
      });

      const main = container.querySelector("main.app-main") as HTMLElement;
      expect(await within(main).findByText(/^Prepare$/)).toBeInTheDocument();
      expect(navLink("Prepare")).toHaveAttribute("aria-current", "page");
      await waitFor(() =>
        expect(localStorage.getItem(LAST_DESTINATION_STORAGE_KEY)).toBe("prepare"),
      );
      expect(consoleError).not.toHaveBeenCalled();
    });

    it("reopens on Prepare, not on the Set", async () => {
      const first = render(<App />);
      await screen.findByText(HOME);
      act(() => {
        window.location.hash = "#/prepare/12";
      });
      await waitFor(() =>
        expect(localStorage.getItem(LAST_DESTINATION_STORAGE_KEY)).toBe("prepare"),
      );
      first.unmount();
      window.location.hash = "";

      render(<App />);

      expect(window.location.hash).toBe("#/prepare");
    });
  });

  /**
   * DEC-244: Collections left the sidebar; its tree is the Library's left pane, and the old
   * path and a stored id are retired to the Library.
   */
  describe("the retired Collections destination (DEC-244)", () => {
    // Home is the Library, so the two redirect tests below would also pass through the catch-all;
    // the retirement itself is proved in navRegistry.test.ts and lastDestination.test.ts.
    it("has no sidebar link", () => {
      render(<App />);
      expect(navLink("Library")).toBeInTheDocument();
      expect(
        within(screen.getByRole("navigation", { name: /main navigation/i })).queryByRole("link", {
          name: "Collections",
        }),
      ).toBeNull();
    });

    it("sends #/collections to the Library", async () => {
      window.location.hash = "#/collections";
      render(<App />);

      await waitFor(() => expect(window.location.hash).toBe("#/library"));
      expect(await screen.findByText(/No library yet/i)).toBeInTheDocument();
    });

    it("reopens on the Library for a stored collections id", async () => {
      localStorage.setItem(LAST_DESTINATION_STORAGE_KEY, "collections");

      render(<App />);

      await waitFor(() => expect(window.location.hash).toBe("#/library"));
    });
  });
});

describe("the Library page inside the shell (LIBUI-10)", () => {
  /*
   * The other App tests run without `window.cuepoint`, so the Library page
   * shows its import prompt and never becomes a browser. That is exactly the
   * gap a packaged build fell into: the page filled the Track Inspector, the
   * shell re-rendered, the page rebuilt its content, and React gave up with
   * "Maximum update depth exceeded" — while every renderer test passed.
   *
   * So this mounts the whole App with a library behind it. If the Inspector
   * slot ever re-renders the page again, this test does not fail neatly — it
   * times out, which is what a hang looks like from here.
   */
  const TRACK = {
    id: 1,
    rekordbox_track_id: "1",
    title: "Contact",
    artist: "Someone",
    remixer: null,
    album: "An Album",
    label: "A Label",
    genre: "Techno",
    key: "8A",
    bpm: 128,
    year: 2024,
    duration_seconds: 300,
    rating: 4,
    play_count: 2,
    colour: null,
    date_added: "2026-01-01",
    comment: null,
    bitrate: 320,
    file_path: "C:\\music\\1.mp3",
  };

  // Track details folds itself in a window too narrow for the table beside it (D16); these
  // look at the panel shown, so the window is wide enough for both (every element, the sidebar
  // too, is 1200 wide below).
  const width = window.innerWidth;
  afterEach(() => {
    window.innerWidth = width;
  });

  beforeEach(() => {
    // The Get started guide would otherwise take Track details' place in the column.
    localStorage.setItem("cuepoint-onboarding-complete", "1");
    window.innerWidth = 3200;
    globalThis.ResizeObserver ??= class {
      observe() {}
      unobserve() {}
      disconnect() {}
    } as unknown as typeof ResizeObserver;
    Object.defineProperty(HTMLElement.prototype, "offsetWidth", {
      configurable: true,
      get: () => 1200,
    });
    Object.defineProperty(HTMLElement.prototype, "offsetHeight", {
      configurable: true,
      get: () => 600,
    });

    (window as unknown as { cuepoint?: unknown }).cuepoint = {
      getLibrarySummary: vi.fn().mockResolvedValue({
        track_count: 1,
        playlist_count: 0,
        playlist_entry_count: 0,
        library_empty: false,
        source: {
          xml_path: "C:\\dj\\collection.xml",
          imported_at: "2026-09-03T10:00:00Z",
          xml_modified_at: "2026-09-03T09:00:00Z",
          xml_size_bytes: 2048,
          track_count: 1,
          playlist_count: 0,
          exists: true,
          changed: false,
        },
      }),
      browseLibrary: vi.fn(async (params: Record<string, unknown>) => ({
        query: "",
        total: 1,
        limit: Number(params.limit ?? 100),
        offset: Number(params.offset ?? 0),
        tracks: params.fields === "id" ? [] : [TRACK],
        track_ids: params.fields === "id" ? [1] : undefined,
        library_empty: false,
        mode: "browse",
        scope: null,
        sort: params.sort,
        dir: params.dir,
        filters: null,
      })),
      getLibraryPlaylists: vi.fn().mockResolvedValue({ playlists: [], total: 0 }),
      // One Collection, so the tree the Collections destination aims at has a
      // row in it to land on (ORG-13).
      getCollections: vi.fn().mockResolvedValue({
        collections: [
          {
            id: 4,
            parent_id: null,
            kind: "collection",
            name: "Openers",
            position: 0,
            depth: 0,
            rules: null,
            sort: null,
            dir: null,
            frozen_from_id: null,
            frozen_at: null,
            entry_count: 0,
            track_count: 0,
            broken: false,
            problem: null,
            created_at: "2026-01-01",
            updated_at: "2026-01-01",
          },
        ],
        total: 1,
      }),
      getLibraryFilterFields: vi
        .fn()
        .mockResolvedValue({ fields: [], operators: {}, facetable: [], sortable: ["artist"] }),
      getLibraryTrack: vi.fn().mockResolvedValue({
        track: TRACK,
        playlists: [],
        playlist_count: 0,
        // CuePoint's own layer (ORG-08), which ORG-10 made the Inspector's
        // first zone. Empty rather than absent: the panel draws it either way.
        metadata: {
          track_id: TRACK.id,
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
      }),
    };
  });

  afterEach(() => {
    delete (window as unknown as { cuepoint?: unknown }).cuepoint;
    Reflect.deleteProperty(HTMLElement.prototype, "offsetWidth");
    Reflect.deleteProperty(HTMLElement.prototype, "offsetHeight");
  });

  it("browses, and fills the shell's Inspector without looping", async () => {
    render(<App />);
    await userEvent.click(navLink("Library"));

    expect(await screen.findByRole("grid", { name: "Library tracks" })).toBeInTheDocument();
    await userEvent.click(await screen.findByText("Contact"));

    // The Inspector is the shell's, and the page reached it.
    // A selection opens the panel after the double-click window (K1).
    const inspector = await screen.findByRole("complementary", { name: /track details/i }, { timeout: 3000 });
    await waitFor(() => expect(within(inspector).getByText("Contact")).toBeInTheDocument());
  });

  it("empties the Inspector when the user leaves the page", async () => {
    render(<App />);
    await userEvent.click(navLink("Library"));
    await screen.findByRole("grid", { name: "Library tracks" });
    await userEvent.click(await screen.findByText("Contact"));
    // A selection opens the panel after the double-click window (K1).
    const inspector = await screen.findByRole("complementary", { name: /track details/i }, { timeout: 3000 });
    await waitFor(() => expect(within(inspector).getByText("Contact")).toBeInTheDocument());

    await userEvent.click(navLink("Settings"));

    // What the Inspector was describing does not survive navigation, because that track
    // belongs to a page the user has left; with the selection gone the panel folds (K1).
    await waitFor(() =>
      expect(screen.queryByRole("complementary", { name: /track details/i })).toBeNull(),
    );
    // The Library itself is kept alive, hidden (C19e), so its row can still be in the
    // document; the panel describing it is not.
    expect(inspector).not.toBeInTheDocument();
  });
});

describe("the whole shell accessibility (HARDEN-08)", () => {
  beforeEach(() => {
    localStorage.clear();
    localStorage.setItem("cuepoint-onboarding-complete", "1");
    localStorage.setItem("cuepoint-phase14-note-seen", "1");
    window.location.hash = "";
    window.scrollTo = vi.fn();
    Element.prototype.scrollTo = vi.fn();
    vi.spyOn(console, "error").mockImplementation(() => {});
  });

  afterEach(() => {
    localStorage.clear();
  });

  it("has no WCAG 2.2 A or AA violations on the Library's import prompt, in the sidebar, the page, the status strip and the player bar", async () => {
    render(<App />);
    await screen.findByText(HOME);
    await expectNoAxeViolations();
  });

  it.each(["Clean", "Discover", "Prepare", "Settings"])("has none on %s", async (name) => {
    const user = userEvent.setup();
    render(<App />);
    await user.click(navLink(name));
    await screen.findByRole("heading", { level: 1 }, LOADED);
    await expectNoAxeViolations();
  });

  it("has none with the keyboard shortcuts dialog open over the shell", async () => {
    render(<App />);
    fireEvent.keyDown(window, { key: "F1" });
    await screen.findByRole("dialog", { name: /keyboard shortcuts/i });
    await expectNoAxeViolations();
  });
});
