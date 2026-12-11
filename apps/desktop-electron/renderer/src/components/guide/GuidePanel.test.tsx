import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ScaleProvider } from "../../tokens/ScaleContext";
import { GuidePanel, type GuidePanelProps } from "./GuidePanel";
import { buildGuideSteps, guideDoneCount, type GuideState } from "./guideSteps";

const FRESH: GuideState = {
  trackCount: null,
  signedIn: false,
  chosenPlaylist: null,
  matchedInChosen: null,
  toCheckInChosen: null,
  syncedFiles: null,
  syncedAny: false,
  seenInRekordbox: false,
  skipped: new Set(),
};

const SUNSET = { id: 3, name: "Sunset", trackCount: 28, withoutKey: 17 };
const PEAK = { id: 2, name: "Peak time", trackCount: 36, withoutKey: 5 };

function renderPanel(patch: Partial<GuideState> = {}, extra: Partial<GuidePanelProps> = {}) {
  const steps = buildGuideSteps({ ...FRESH, ...patch });
  const handlers = {
    onHide: vi.fn(),
    onSkip: vi.fn(),
    onSkipAll: vi.fn(),
    onImport: vi.fn(),
    onSignIn: vi.fn(),
    onChoosePlaylist: vi.fn(),
    onMatch: vi.fn(),
    onOpenClean: vi.fn(),
    onOpenReview: vi.fn(),
    onOpenExport: vi.fn(),
    onSeen: vi.fn(),
    onShowMe: vi.fn(),
    onTry: vi.fn(),
  };
  const props: GuidePanelProps = {
    steps,
    doneCount: guideDoneCount(steps),
    chosen: SUNSET,
    playlists: [PEAK, SUNSET],
    toCheck: null,
    matching: false,
    ...handlers,
    ...extra,
  };
  render(
    <ScaleProvider>
      <GuidePanel {...props} />
    </ScaleProvider>,
  );
  return handlers;
}

afterEach(() => {
  delete (window as { cuepoint?: unknown }).cuepoint;
  vi.restoreAllMocks();
});

const dropZone = () => screen.getByText("Drop rekordbox.xml here").closest("div")!;

function drop(file: File) {
  fireEvent.drop(dropZone(), { dataTransfer: { files: [file], types: ["Files"] } });
}

describe("the Get started panel", () => {
  it("shows the step to do with its buttons, and the rest as a list", () => {
    renderPanel();

    expect(screen.getByRole("heading", { name: "Get started" })).toBeInTheDocument();
    expect(screen.getByText("Import your Rekordbox file")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Choose the file…" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Show me" })).toBeInTheDocument();
    expect(screen.getByText(/CuePoint never writes to Rekordbox/)).toBeInTheDocument();
    expect(screen.getByText("Drop rekordbox.xml here")).toBeInTheDocument();
    // The others wait, unexpanded.
    for (const title of ["Sign in to Beatport", "Match one playlist", "Check the matches", "Sync into your files", "See it in Rekordbox"]) {
      expect(screen.getByText(title)).toBeInTheDocument();
    }
    expect(screen.queryByRole("button", { name: "Match this playlist" })).toBeNull();
    // Import cannot be skipped.
    expect(screen.queryByRole("button", { name: "Skip" })).toBeNull();
  });

  it("says how many steps are done, as N of 6", () => {
    renderPanel({ trackCount: 300, signedIn: true });
    expect(screen.getByText("2 of 6")).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Get started" })).toHaveAttribute("aria-valuenow", "2");
  });

  it("says 0 of 6 before anything is done", () => {
    renderPanel();
    expect(screen.getByText("0 of 6")).toBeInTheDocument();
  });

  it("shows what a done step made", () => {
    renderPanel({ trackCount: 300 });
    expect(screen.getByText("300 tracks")).toBeInTheDocument();
  });

  it("closes with Hide", async () => {
    const handlers = renderPanel();
    await userEvent.click(screen.getByRole("button", { name: "Hide" }));
    expect(handlers.onHide).toHaveBeenCalledTimes(1);
  });

  it("asks for Skip all at the foot, with no question", async () => {
    const handlers = renderPanel();
    await userEvent.click(screen.getByRole("button", { name: "Skip all, I know CuePoint" }));
    expect(handlers.onSkipAll).toHaveBeenCalledTimes(1);
  });

  it("shows the word card of the step", () => {
    renderPanel();
    expect(screen.getByText("Rekordbox file")).toBeInTheDocument();
    expect(screen.getByText(/The list of your tracks and playlists that Rekordbox writes out/)).toBeInTheDocument();
  });
});

describe("step 1, import", () => {
  it("chooses the file with a dialog", async () => {
    const handlers = renderPanel();
    await userEvent.click(screen.getByRole("button", { name: "Choose the file…" }));
    expect(handlers.onImport).toHaveBeenCalledWith(null);
  });

  it("imports a dropped .xml file from the path the bridge resolves", () => {
    const resolveDroppedFilePath = vi.fn().mockReturnValue("/Users/dj/Downloads/rekordbox.xml");
    (window as { cuepoint?: unknown }).cuepoint = { resolveDroppedFilePath };
    const handlers = renderPanel();
    const file = new File(["<DJ_PLAYLISTS/>"], "rekordbox.xml", { type: "text/xml" });

    drop(file);

    expect(resolveDroppedFilePath).toHaveBeenCalledWith(file);
    expect(handlers.onImport).toHaveBeenCalledWith("/Users/dj/Downloads/rekordbox.xml");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("rejects a file that is not .xml with a plain line, and imports nothing", () => {
    const resolveDroppedFilePath = vi.fn().mockReturnValue("/Users/dj/notes.txt");
    (window as { cuepoint?: unknown }).cuepoint = { resolveDroppedFilePath };
    const handlers = renderPanel();

    drop(new File(["hello"], "notes.txt", { type: "text/plain" }));

    expect(handlers.onImport).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent("That is not a Rekordbox file. Drop the .xml file Rekordbox saved.");
  });

  it("says so when the path of a dropped file cannot be read", () => {
    (window as { cuepoint?: unknown }).cuepoint = { resolveDroppedFilePath: vi.fn().mockReturnValue(null) };
    const handlers = renderPanel();

    drop(new File(["<x/>"], "rekordbox.xml"));

    expect(handlers.onImport).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent("CuePoint could not find where that file is. Choose the file instead.");
  });

  it("changes only the line about where the menu is when Windows or Mac is chosen", async () => {
    renderPanel();
    const group = screen.getByRole("group", { name: "Your system" });
    await userEvent.click(within(group).getByRole("button", { name: "Mac" }));
    expect(screen.getByText("On a Mac it's in the Rekordbox menu bar.")).toBeInTheDocument();
    expect(within(group).getByRole("button", { name: "Mac" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(within(group).getByRole("button", { name: "Windows" }));
    expect(screen.getByText("On Windows it's at the top of the Rekordbox window.")).toBeInTheDocument();
    // The instruction is one sentence for both.
    expect(screen.getByText(/save it to Downloads/)).toBeInTheDocument();
  });

  it("opens the Show me spotlight for the step", async () => {
    const handlers = renderPanel();
    await userEvent.click(screen.getByRole("button", { name: "Show me" }));
    expect(handlers.onShowMe).toHaveBeenCalledWith("import");
  });
});

describe("step 2, Beatport", () => {
  it("signs in, or skips with what that costs", async () => {
    const handlers = renderPanel({ trackCount: 300 });
    expect(screen.getByText("Without it, matching and Discover do not work.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Sign in to Beatport" }));
    expect(handlers.onSignIn).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole("button", { name: "Skip" }));
    expect(handlers.onSkip).toHaveBeenCalledWith("sign-in");
  });
});

describe("step 3, match one playlist", () => {
  const ready = { trackCount: 300, signedIn: true };

  it("suggests the playlist with its counts, and matches it", async () => {
    const handlers = renderPanel(ready);
    expect(screen.getByText(/28 tracks, 17 without a key/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Match this playlist" }));
    expect(handlers.onMatch).toHaveBeenCalledTimes(1);
  });

  it("lets another playlist be picked from a list", async () => {
    const handlers = renderPanel(ready);
    await userEvent.click(screen.getByRole("button", { name: "Pick another" }));
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Playlist" }), "2");
    expect(handlers.onChoosePlaylist).toHaveBeenCalledWith(2);
  });

  it("holds Match this playlist while a match runs", () => {
    renderPanel(ready, { matching: true });
    expect(screen.getByRole("button", { name: "Match this playlist" })).toBeDisabled();
  });

  it("sends to Clean when there is no playlist to suggest", async () => {
    const handlers = renderPanel(ready, { chosen: null, playlists: [] });
    expect(screen.queryByRole("button", { name: "Match this playlist" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Open Clean" }));
    expect(handlers.onOpenClean).toHaveBeenCalledTimes(1);
  });

  it("shows the Match word card", () => {
    renderPanel(ready);
    expect(screen.getByText(/looks each track up on Beatport/)).toBeInTheDocument();
  });
});

describe("the later steps", () => {
  const matched = { trackCount: 300, signedIn: true, chosenPlaylist: 3, matchedInChosen: 20 };

  it("step 4 says how many are left to check, and has both its word cards", () => {
    renderPanel({ ...matched, toCheckInChosen: 2 }, { toCheck: 2 });
    expect(screen.getByText(/2 to check/)).toBeInTheDocument();
    expect(screen.getByText("Confirmed")).toBeInTheDocument();
  });

  it("steps 4 and 5 open the chosen playlist's review, not Clean's list: that is where their buttons are", async () => {
    const four = renderPanel({ ...matched, toCheckInChosen: 2 }, { toCheck: 2 });
    await userEvent.click(screen.getByRole("button", { name: "Open the review" }));
    expect(four.onOpenReview).toHaveBeenCalledTimes(1);
    expect(four.onOpenClean).not.toHaveBeenCalled();
    cleanup();
    const five = renderPanel({ ...matched, toCheckInChosen: 0 });
    await userEvent.click(screen.getByRole("button", { name: "Open the review" }));
    expect(five.onOpenReview).toHaveBeenCalledTimes(1);
  });

  it("step 5 offers to keep everything in CuePoint", async () => {
    const handlers = renderPanel({ ...matched, toCheckInChosen: 0 });
    await userEvent.click(screen.getByRole("button", { name: "Not now, keep everything in CuePoint" }));
    expect(handlers.onSkip).toHaveBeenCalledWith("sync");
  });

  it("step 6 ends in Rekordbox, with the Export to Rekordbox link", async () => {
    const handlers = renderPanel({ ...matched, toCheckInChosen: 0, syncedFiles: 22 });
    expect(screen.getByText("22 files")).toBeInTheDocument();
    expect(screen.getByText(/Reload Tag/, { selector: "strong" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "I see them in Rekordbox" }));
    expect(handlers.onSeen).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole("button", { name: "Export to Rekordbox" }));
    expect(handlers.onOpenExport).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole("button", { name: "Not now" }));
    expect(handlers.onSkip).toHaveBeenCalledWith("rekordbox");
  });

  it("lists the things to try next as links", async () => {
    const handlers = renderPanel({ ...matched, toCheckInChosen: 0, syncedFiles: 22 });
    expect(screen.getByText("Then try")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Plan a Set on Prepare" }));
    expect(handlers.onTry).toHaveBeenCalledWith("prepare");
    expect(screen.getByRole("button", { name: "Play a track and open the key wheel" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Dig for new music on Discover" })).toBeInTheDocument();
  });
});

describe("how the panel is laid out (mockups n-guide-1, n-guide-3, n-guide-6)", () => {
  it("says 'needed to match' beside Sign in to Beatport while it is still to do later", () => {
    renderPanel();
    const item = screen.getByText("Sign in to Beatport").closest("li")!;
    expect(item).toHaveAttribute("data-status", "todo");
    expect(within(item).getByText("needed to match")).toBeInTheDocument();
  });

  it("puts step 6 in the order: button, Not now, word card, Export line", () => {
    renderPanel({ trackCount: 300, signedIn: true, chosenPlaylist: 3, matchedInChosen: 20, toCheckInChosen: 0, syncedFiles: 22 });
    const body = document.querySelector(".cp-guide__step-body")!;
    const at = (node: Element | null) => [...body.children].findIndex((child) => child === node || child.contains(node));
    const button = at(screen.getByRole("button", { name: "I see them in Rekordbox" }));
    const notNow = at(screen.getByRole("button", { name: "Not now" }));
    const card = at(screen.getByRole("note", { name: "Word: Reload Tag" }));
    const exportLine = at(screen.getByRole("button", { name: "Export to Rekordbox" }));
    expect([button, notNow, card, exportLine]).toEqual([...[button, notNow, card, exportLine]].sort((a, b) => a - b));
    expect(new Set([button, notNow, card, exportLine]).size).toBe(4);
  });

  it("draws each word card as a note, not an aside inside the panel's aside", () => {
    renderPanel();
    const card = screen.getByRole("note", { name: "Word: Rekordbox file" });
    expect(card.tagName).toBe("DIV");
    expect(screen.getAllByRole("complementary")).toHaveLength(1);
  });

  it("is 320 wide at the smallest text size, and 320 times the size above it", () => {
    localStorage.setItem("cuepoint-ui-lab-scale", "1");
    renderPanel();
    expect(screen.getByRole("complementary", { name: "Get started" })).toHaveStyle({ width: "320px" });
    cleanup();
    localStorage.setItem("cuepoint-ui-lab-scale", "1.5");
    renderPanel();
    expect(screen.getByRole("complementary", { name: "Get started" })).toHaveStyle({ width: "480px" });
    localStorage.removeItem("cuepoint-ui-lab-scale");
  });

  it("is held to the room the window has at a large text size, as Track details is", () => {
    localStorage.setItem("cuepoint-ui-lab-scale", "3");
    Object.defineProperty(window, "innerWidth", { configurable: true, value: 1200 });
    try {
      renderPanel();
      const width = parseInt((screen.getByRole("complementary", { name: "Get started" }) as HTMLElement).style.width, 10);
      expect(width).toBeLessThan(960);
      expect(width).toBeLessThanOrEqual(Math.floor(1200 * 0.5));
    } finally {
      localStorage.removeItem("cuepoint-ui-lab-scale");
      Object.defineProperty(window, "innerWidth", { configurable: true, value: 1024 });
    }
  });
});
