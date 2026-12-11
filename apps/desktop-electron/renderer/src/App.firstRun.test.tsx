/**
 * The first run, wired: a fresh install opens the Get started guide in the right column, its
 * actions reach the Library's import and Settings, Hide leaves the sidebar entry that brings it
 * back, and someone who finished the old tour is not shown it and is told once what changed.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import App from "./App";
import { expectNoAxeViolations } from "./test/axe";
import { installUpdates, updateState } from "./test/updatesBridge";

type Send = (id: string) => void;
let send: Send;
let bridge: Record<string, unknown>;

const guide = () => screen.queryByRole("complementary", { name: "Get started" });
const entry = () => screen.queryByRole("button", { name: /^Get started, \d of 6 done$/ });
const note = () => screen.queryByRole("dialog", { name: "What changed" });

beforeEach(() => {
  localStorage.clear();
  window.location.hash = "";
  window.scrollTo = vi.fn();
  Element.prototype.scrollTo = vi.fn();
  Element.prototype.scrollIntoView = vi.fn();
  vi.spyOn(console, "error").mockImplementation(() => {});
  bridge = {
    menu: {
      setSizeState: vi.fn().mockResolvedValue(undefined),
      onCommand: vi.fn((callback: Send) => {
        send = callback;
        return vi.fn();
      }),
    },
    openXmlFileDialog: vi.fn().mockResolvedValue({ canceled: true }),
    startLibraryImport: vi.fn(),
    getLibraryHealth: vi.fn().mockResolvedValue({
      track_count: 12,
      counts: [{ id: "missing_key", label: "No Beatport key", count: 4, rules: { match: "all", rules: [] } }],
      detections: [],
      unavailable_roots: [],
    }),
    getBeatportTokenStatus: vi.fn().mockResolvedValue({ configured: false, masked: null }),
    getBeatportAuth: vi
      .fn()
      .mockResolvedValue({ state: "signed_out", masked: null, expires_at: null, secure_storage: true }),
    onBeatportAuthChanged: vi.fn(() => vi.fn()),
  };
  (window as unknown as { cuepoint?: unknown }).cuepoint = bridge;
});

afterEach(() => {
  vi.restoreAllMocks();
  delete (window as unknown as { cuepoint?: unknown }).cuepoint;
  localStorage.clear();
  delete document.documentElement.dataset.scale;
});

describe("a fresh install", () => {
  it("opens the guide in the right column, and not the update note", async () => {
    render(<App />);
    expect(guide()).toBeInTheDocument();
    expect(within(guide()!).getByText("0 of 6")).toBeInTheDocument();
    expect(within(guide()!).getByRole("button", { name: "Choose the file…" })).toBeInTheDocument();
    expect(note()).toBeNull();
    // It is in Track details' place.
    expect(screen.queryByRole("complementary", { name: "Track details" })).toBeNull();
  });

  it("Choose the file… reaches the Library's import", async () => {
    bridge.getLibraryHealth = vi.fn().mockResolvedValue({ track_count: 0, counts: [], detections: [], unavailable_roots: [] });
    render(<App />);
    await userEvent.click(within(guide()!).getByRole("button", { name: "Choose the file…" }));
    await waitFor(() => expect(bridge.openXmlFileDialog).toHaveBeenCalledTimes(1));
    expect(window.location.hash).toBe("#/library");
    // The panel stays: it ticks when the import is done.
    expect(guide()).toBeInTheDocument();
  });

  it("imports a file dropped on it, from the path the bridge gives, without the file dialog", async () => {
    bridge.getLibraryHealth = vi.fn().mockResolvedValue({ track_count: 0, counts: [], detections: [], unavailable_roots: [] });
    bridge.resolveDroppedFilePath = vi.fn().mockReturnValue("/Users/dj/Downloads/rekordbox.xml");
    bridge.startLibraryImport = vi.fn().mockRejectedValue(new Error("stopped here"));
    render(<App />);
    const file = new File(["<DJ_PLAYLISTS/>"], "rekordbox.xml", { type: "text/xml" });
    fireEvent.drop(screen.getByText("Drop rekordbox.xml here"), { dataTransfer: { files: [file], types: ["Files"] } });
    await waitFor(() =>
      expect(bridge.startLibraryImport).toHaveBeenCalledWith({ xml_path: "/Users/dj/Downloads/rekordbox.xml" }),
    );
    expect(bridge.openXmlFileDialog).not.toHaveBeenCalled();
  });

  it("the empty Library keeps its Import button", async () => {
    bridge.getLibraryHealth = vi.fn().mockResolvedValue({ track_count: 0, counts: [], detections: [], unavailable_roots: [] });
    render(<App />);
    // One, in the header: the empty state does not draw a second.
    expect(await screen.findAllByRole("button", { name: "Import a Rekordbox file…" })).toHaveLength(1);
  });

  it("Sign in to Beatport starts the sign-in and leaves the guide open", async () => {
    const signIn = vi.fn().mockResolvedValue({ state: "signed_in" });
    bridge.beatportSignIn = signIn;
    render(<App />);
    await userEvent.click(await within(guide()!).findByRole("button", { name: "Sign in to Beatport" }));
    expect(signIn).toHaveBeenCalledTimes(1);
    expect(guide()).toBeInTheDocument();
  });

  it("Sign in to Beatport swallows a failed sign-in: Settings reports it", async () => {
    bridge.beatportSignIn = vi.fn().mockRejectedValue(new Error("closed"));
    render(<App />);
    await userEvent.click(await within(guide()!).findByRole("button", { name: "Sign in to Beatport" }));
    expect(guide()).toBeInTheDocument();
  });

  it("Sign in to Beatport opens Settings when the bridge cannot sign in", async () => {
    render(<App />);
    await userEvent.click(await within(guide()!).findByRole("button", { name: "Sign in to Beatport" }));
    await waitFor(() => expect(window.location.hash).toBe("#/settings"));
  });

  it("Hide puts the guide away, leaves 'Get started N/6' in the sidebar, and the entry brings it back", async () => {
    const first = render(<App />);
    expect(entry()).toBeInTheDocument();
    await userEvent.click(within(guide()!).getByRole("button", { name: "Hide" }));
    expect(guide()).toBeNull();
    expect(entry()).toHaveTextContent(/Get started\s*\d\/6/);
    // Focus does not fall to the page: it is on the entry that brings the panel back.
    expect(entry()).toHaveFocus();
    // The entry opens the panel; it is a button, not a toggle, so it carries no pressed state.
    expect(entry()).not.toHaveAttribute("aria-pressed");

    // Hidden stays hidden at the next start, and the entry is still there.
    first.unmount();
    render(<App />);
    expect(guide()).toBeNull();
    await userEvent.click(entry()!);
    expect(guide()).toBeInTheDocument();
  });

  it("Skip all with no library only hides the guide", async () => {
    bridge.getLibraryHealth = vi.fn().mockResolvedValue({ track_count: 0, counts: [], detections: [], unavailable_roots: [] });
    render(<App />);
    await userEvent.click(within(guide()!).getByRole("button", { name: "Skip all, I know CuePoint" }));
    expect(guide()).toBeNull();
    expect(entry()).toHaveTextContent(/0\/6/);
  });

  it("Skip all with a library skips everything but Import, finishes the guide for good, and puts the panel away", async () => {
    render(<App />);
    await within(guide()!).findByText("1 of 6");
    await userEvent.click(within(guide()!).getByRole("button", { name: "Skip all, I know CuePoint" }));
    await waitFor(() => expect(guide()).toBeNull());
    await waitFor(() => expect(entry()).toBeNull());
    expect(localStorage.getItem("cuepoint-onboarding-complete")).toBe("1");
    expect(JSON.parse(localStorage.getItem("cuepoint-guide")!).skipped).toEqual(["sign-in", "match", "check", "sync", "rekordbox"]);
  });

  it("does not hold What's new back: the guide is a panel, not a dialog", async () => {
    installUpdates(updateState(), { whatsNew: { version: "1.0.0-test.2", notes: "- A new thing", releaseUrl: null } });
    render(<App />);
    expect(guide()).toBeInTheDocument();
    expect(await screen.findByRole("dialog", { name: /What's new in CuePoint/ })).toBeInTheDocument();
  });
});

describe("Help", () => {
  it("› Getting started opens the guide, and › Words CuePoint uses its list of words", async () => {
    localStorage.setItem("cuepoint-onboarding-complete", "1");
    localStorage.setItem("cuepoint-phase14-note-seen", "1");
    render(<App />);
    expect(guide()).toBeNull();
    // Someone who finished the old tour has no sidebar entry.
    expect(entry()).toBeNull();

    act(() => send("getting-started"));
    expect(await screen.findByRole("complementary", { name: "Get started" })).toBeInTheDocument();

    act(() => send("words"));
    const words = await screen.findByRole("dialog", { name: "Words CuePoint uses" });
    expect(within(words).getByText("Reload Tag")).toBeInTheDocument();
    expect(within(words).getByText("Wantlist")).toBeInTheDocument();
  });
});

describe("someone who finished the old tour", () => {
  beforeEach(() => localStorage.setItem("cuepoint-onboarding-complete", "1"));

  it("sees the note once, with the size and the key count, and no guide", async () => {
    const first = render(<App />);
    expect(guide()).toBeNull();
    expect(entry()).toBeNull();
    expect(await screen.findByRole("dialog", { name: "What changed" })).toBeInTheDocument();
    expect(screen.getByText("Keys now come only from Beatport. 8 of your tracks have a key.")).toBeInTheDocument();
    await userEvent.click(footerClose());
    first.unmount();

    render(<App />);
    await act(async () => {});
    expect(note()).toBeNull();
    expect(guide()).toBeNull();
  });

  it("Change size opens Settings", async () => {
    render(<App />);
    await userEvent.click(await screen.findByRole("button", { name: "Change size" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Settings" })).toBeInTheDocument();
    expect(window.location.hash).toBe("#/settings");
    await waitFor(() => expect(screen.getByLabelText("Size of text and controls")).toHaveFocus());
  });

  it("Match tracks… opens Clean", async () => {
    render(<App />);
    await userEvent.click(await screen.findByRole("button", { name: "Match tracks…" }));
    await waitFor(() => expect(window.location.hash).toBe("#/clean"));
  });
});

/** The grey Close of the footer; the title bar has a close button of the same name. */
function footerClose(): HTMLElement {
  return screen.getAllByRole("button", { name: "Close" }).find((b) => !b.classList.contains("cp-close"))!;
}

describe("the guide in the whole app accessibility (HARDEN-08)", () => {
  it("has no WCAG 2.2 A or AA violations with the guide open over the shell", async () => {
    render(<App />);
    await screen.findByRole("complementary", { name: "Get started" });
    await expectNoAxeViolations();
  });
});
