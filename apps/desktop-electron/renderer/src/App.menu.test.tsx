/**
 * The menu's commands, answered by the renderer (FLW-20, DEC-204).
 *
 * The menu is built in main and sends fixed ids; this is the other half. The bridge is a
 * fake whose `menu.onCommand` hands the test the callback, so each command can be sent
 * as main would send it.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import App from "./App";
import { closeActivity } from "./components/shell/activityState";

type Send = (id: string) => void;

let send: Send;
let unsubscribe: ReturnType<typeof vi.fn>;
let menu: { setSizeState: ReturnType<typeof vi.fn>; onCommand: ReturnType<typeof vi.fn> };
let bridge: Record<string, unknown>;

const nav = () => screen.getByRole("navigation", { name: /main navigation/i });

function command(id: string) {
  act(() => send(id));
}

beforeEach(() => {
  localStorage.setItem("cuepoint-onboarding-complete", "1");
  localStorage.setItem("cuepoint-phase14-note-seen", "1");
  window.location.hash = "";
  window.scrollTo = vi.fn();
  Element.prototype.scrollTo = vi.fn();
  vi.spyOn(console, "error").mockImplementation(() => {});
  unsubscribe = vi.fn();
  menu = {
    setSizeState: vi.fn().mockResolvedValue(undefined),
    onCommand: vi.fn((callback: Send) => {
      send = callback;
      return unsubscribe;
    }),
  };
  bridge = {
    menu,
    openXmlFileDialog: vi.fn().mockResolvedValue({ canceled: true }),
    startLibraryImport: vi.fn(),
    startLibraryRefreshPreview: vi.fn().mockRejectedValue(new Error("stopped")),
    getJobResults: vi.fn(),
  };
  (window as unknown as { cuepoint?: unknown }).cuepoint = bridge;
});

afterEach(() => {
  // The Activity panel's open state is the module's own: a test that opens it must not leave it
  // open, a modal dialog, over the next test (whose menu commands then wait behind it, C201).
  act(() => closeActivity());
  vi.restoreAllMocks();
  delete (window as unknown as { cuepoint?: unknown }).cuepoint;
  localStorage.clear();
  delete document.documentElement.dataset.scale;
});

describe("the in-window menu bar is gone", () => {
  it("renders no Help menu and no menu bar region", () => {
    const { container } = render(<App />);
    expect(screen.queryByRole("button", { name: "Help" })).not.toBeInTheDocument();
    expect(container.querySelector(".app-menu-bar, .app-shell__menubar")).toBeNull();
  });
});

describe("listening", () => {
  it("subscribes once, and lets go when the window goes", () => {
    const view = render(<App />);
    expect(menu.onCommand).toHaveBeenCalledTimes(1);
    view.unmount();
    expect(unsubscribe).toHaveBeenCalled();
  });

  it("tolerates a bridge with no menu (a browser tab, an older main)", () => {
    delete bridge.menu;
    expect(() => render(<App />)).not.toThrow();
  });
});

describe("pages and dialogs", () => {
  it("opens Settings", async () => {
    render(<App />);
    command("settings");
    expect(await screen.findByRole("heading", { level: 1, name: "Settings" })).toBeInTheDocument();
    expect(window.location.hash).toBe("#/settings");
  });

  it("opens Settings at Privacy", async () => {
    render(<App />);
    command("privacy");
    expect(await screen.findByRole("heading", { level: 1, name: "Settings" })).toBeInTheDocument();
    expect(window.location.hash).toBe("#/settings");
    // No dialog: the choices are in Settings, and the dialog only explains.
    expect(screen.queryByRole("dialog", { name: "Privacy" })).not.toBeInTheDocument();
  });

  it.each([
    ["words", "Words CuePoint uses"],
    ["shortcuts", "Keyboard shortcuts"],
    ["get-help", "Get help"],
    ["diagnostics", "Diagnostics"],
    ["log-viewer", "Log viewer"],
    ["rekordbox-help", "How to get your Rekordbox file"],
    ["about", "About CuePoint"],
  ])("opens a dialog for %s", async (id, title) => {
    render(<App />);
    command(id);
    expect(await screen.findByRole("dialog", { name: new RegExp(title, "i") })).toBeInTheDocument();
  });

  it("opens the Get started panel, not a dialog, for getting-started", async () => {
    render(<App />);
    command("getting-started");
    expect(await screen.findByRole("complementary", { name: "Get started" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: /getting started/i })).not.toBeInTheDocument();
  });

  it("shows a dialog titled with the Help label for every Help item that opens one", async () => {
    // Labels are the ones electron/appMenu.ts gives its Help items.
    const help: Array<[string, string]> = [
      ["shortcuts", "Keyboard shortcuts"],
      // No "…": neither dialog asks for input first (D33, M404).
      ["get-help", "Get help"],
      ["rekordbox-help", "How to get your Rekordbox file"],
      ["about", "About CuePoint"],
      ["words", "Words CuePoint uses"],
    ];
    for (const [id, label] of help) {
      const view = render(<App />);
      command(id);
      expect(await screen.findByRole("dialog", { name: label })).toBeInTheDocument();
      view.unmount();
    }
  });

  it("closes Get help and opens Diagnostics or the log viewer from its support details", async () => {
    render(<App />);
    command("get-help");
    await screen.findByRole("dialog", { name: "Get help" });
    await userEvent.click(screen.getByRole("button", { name: "Details for support" }));
    await userEvent.click(screen.getByRole("button", { name: "Diagnostics" }));
    expect(await screen.findByRole("dialog", { name: "Diagnostics" })).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Get help" })).not.toBeInTheDocument();
  });

  it("opens the Library for Export to Rekordbox (M497)", async () => {
    render(<App />);
    command("export-rekordbox");
    await waitFor(() => expect(window.location.hash).toBe("#/library"));
  });

  it("undoes typing in a focused field with Undo, and leaves the page alone (M456)", () => {
    render(<App />);
    const field = document.createElement("input");
    document.body.append(field);
    field.focus();
    const exec = vi.fn(() => true);
    Object.defineProperty(document, "execCommand", { value: exec, configurable: true });
    command("undo");
    expect(exec).toHaveBeenCalledWith("undo");
    field.remove();
  });

  it("ignores an id it does not know", () => {
    render(<App />);
    expect(() => command("format-disk")).not.toThrow();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

describe("the Shortcuts key", () => {
  it("opens on Ctrl+? and, on macOS, Cmd+?", async () => {
    const { fireEvent } = await import("@testing-library/react");
    render(<App />);
    fireEvent.keyDown(window, { key: "?", ctrlKey: true });
    expect(await screen.findByRole("dialog", { name: /keyboard shortcuts/i })).toBeInTheDocument();
    fireEvent.keyDown(document.activeElement ?? window, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    vi.spyOn(navigator, "platform", "get").mockReturnValue("MacIntel");
    fireEvent.keyDown(window, { key: "?", metaKey: true });
    expect(await screen.findByRole("dialog", { name: /keyboard shortcuts/i })).toBeInTheDocument();
  });
});

describe("panels", () => {
  it("toggles the sidebar", async () => {
    render(<App />);
    expect(nav()).toHaveAttribute("data-collapsed", "false");
    command("toggle-sidebar");
    await waitFor(() => expect(nav()).toHaveAttribute("data-collapsed", "true"));
    command("toggle-sidebar");
    await waitFor(() => expect(nav()).toHaveAttribute("data-collapsed", "false"));
  });

  it("toggles Track details", async () => {
    render(<App />);
    // With nothing selected the panel is folded to its tab (K1), so the first toggle opens it.
    expect(screen.queryByRole("complementary", { name: /track details/i })).not.toBeInTheDocument();
    command("toggle-inspector");
    expect(await screen.findByRole("complementary", { name: /track details/i })).toBeInTheDocument();
    command("toggle-inspector");
    await waitFor(() =>
      expect(screen.queryByRole("complementary", { name: /track details/i })).not.toBeInTheDocument(),
    );
  });
});

describe("search and activity", () => {
  it("opens the search dialog", async () => {
    render(<App />);
    command("search-library");
    expect(await screen.findByRole("dialog", { name: "Search library" })).toBeInTheDocument();
  });

  it("opens the Activity panel", async () => {
    render(<App />);
    command("activity");
    expect(await screen.findByRole("dialog", { name: "Activity" })).toBeInTheDocument();
  });
});

describe("size", () => {
  const scale = () => document.documentElement.dataset.scale;
  const lastReported = () => menu.setSizeState.mock.calls.at(-1)![0] as { current: number };

  it("tells main the sizes and the current one when it starts", async () => {
    render(<App />);
    await waitFor(() => expect(menu.setSizeState).toHaveBeenCalled());
    const first = menu.setSizeState.mock.calls[0]![0] as {
      options: { value: number; label: string }[];
      current: number;
    };
    expect(first.current).toBe(1.5);
    expect(first.options).toEqual([
      { value: 1, label: "Extra small (1×)" },
      { value: 1.25, label: "Small (1.25×)" },
      { value: 1.5, label: "Medium (1.5×) - default" },
      { value: 2, label: "Large (2×)" },
      { value: 3, label: "Extra large (3×)" },
    ]);
  });

  it("steps up and down, and tells main each time", async () => {
    render(<App />);
    command("size-bigger");
    await waitFor(() => expect(scale()).toBe("2"));
    expect(lastReported().current).toBe(2);
    command("size-smaller");
    command("size-smaller");
    command("size-smaller");
    await waitFor(() => expect(scale()).toBe("1"));
    expect(lastReported().current).toBe(1);
  });

  it("steps from the size the last command set, though nothing has rendered since", async () => {
    render(<App />);
    command("size:2");
    await waitFor(() => expect(scale()).toBe("2"));
    // Two presses of Smaller delivered before React renders the first, as two IPC
    // messages can be: the second must step from 1.5, not from 2 again.
    act(() => {
      send("size-smaller");
      send("size-smaller");
    });
    await waitFor(() => expect(scale()).toBe("1.25"));
    expect(lastReported().current).toBe(1.25);
  });

  it("sets a size by value and returns to the default", async () => {
    render(<App />);
    command("size:3");
    await waitFor(() => expect(scale()).toBe("3"));
    command("size-default");
    await waitFor(() => expect(scale()).toBe("1.5"));
    expect(lastReported().current).toBe(1.5);
  });

  it("changes the stored size Settings reads", async () => {
    render(<App />);
    command("size:2");
    await waitFor(() => expect(localStorage.getItem("cuepoint-ui-lab-scale")).toBe("2"));
  });
});

describe("the Library's own actions", () => {
  it("import opens the Library and asks for a file, as its button does", async () => {
    render(<App />);
    command("settings");
    await screen.findByRole("heading", { level: 1, name: "Settings" });

    command("import");

    await waitFor(() => expect(bridge.openXmlFileDialog).toHaveBeenCalledTimes(1));
    expect(window.location.hash).toBe("#/library");
    expect(within(nav()).getByRole("link", { name: "Library" })).toHaveAttribute("aria-current", "page");
  });

  it("import works again from the Library itself", async () => {
    render(<App />);
    await screen.findByText(/No library yet/i);
    command("import");
    await waitFor(() => expect(bridge.openXmlFileDialog).toHaveBeenCalledTimes(1));
    command("import");
    await waitFor(() => expect(bridge.openXmlFileDialog).toHaveBeenCalledTimes(2));
  });

  it("check-rekordbox opens the Library and starts the check", async () => {
    render(<App />);
    command("settings");
    await screen.findByRole("heading", { level: 1, name: "Settings" });

    command("check-rekordbox");

    await waitFor(() => expect(bridge.startLibraryRefreshPreview).toHaveBeenCalledTimes(1));
    expect(window.location.hash).toBe("#/library");
  });
});
