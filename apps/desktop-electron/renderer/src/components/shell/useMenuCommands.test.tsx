/**
 * The menu's page and action commands (E3): Go → page, Match ticked playlists and Sync to files.
 * The hook answers the go-* ids and the two action ids itself, so App's own actions record needs
 * none of them.
 */
import { act, render } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { cleanReviewOpening } from "../../screens/clean/cleanLink";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ScaleProvider } from "../../tokens/ScaleContext";
import { NAV_DESTINATIONS } from "./navRegistry";
import { useMenuCommands, type ActionCommandId } from "./useMenuCommands";
import { useShellCommand } from "./shellCommands";

let send: (id: string) => void = () => {};
let seen = "";
let seenState: unknown = null;

function Harness({ actions }: { actions: Record<ActionCommandId, () => void> }) {
  useMenuCommands(actions);
  const location = useLocation();
  seen = location.pathname;
  seenState = location.state;
  return null;
}

function Listener({ onMatch, onSync }: { onMatch: () => void; onSync: () => void }) {
  useShellCommand("match-ticked", onMatch);
  useShellCommand("sync-to-files", onSync);
  return null;
}

function setup(path = "/library") {
  const onMatch = vi.fn();
  const onSync = vi.fn();
  const settings = vi.fn();
  // Only the ids App answers: a go-* id in this record would not type-check.
  const actions = { settings } as unknown as Record<ActionCommandId, () => void>;
  render(
    <ScaleProvider>
      <MemoryRouter initialEntries={[path]}>
        <Harness actions={actions} />
        <Listener onMatch={onMatch} onSync={onSync} />
      </MemoryRouter>
    </ScaleProvider>,
  );
  return { onMatch, onSync, settings };
}

const press = (id: string) => act(() => send(id));

beforeEach(() => {
  (window as unknown as { cuepoint?: unknown }).cuepoint = {
    menu: {
      setSizeState: () => Promise.resolve(),
      onCommand: (handler: (id: string) => void) => {
        send = handler;
        return () => {};
      },
    },
  };
});

afterEach(() => {
  delete (window as unknown as { cuepoint?: unknown }).cuepoint;
  document.body.innerHTML = "";
});

function openDialog() {
  const dialog = document.createElement("div");
  dialog.setAttribute("role", "dialog");
  dialog.setAttribute("aria-modal", "true");
  document.body.appendChild(dialog);
}

describe("Go → page", () => {
  it.each(NAV_DESTINATIONS.filter((d) => d.id !== "settings").map((d) => [d.id, d.path] as const))(
    "go-%s opens %s",
    (id, path) => {
      setup(id === "library" ? "/clean" : "/library");
      press(`go-${id}`);
      expect(seen).toBe(path);
    },
  );

  it("does nothing behind an open dialog", () => {
    setup("/library");
    openDialog();
    press("go-clean");
    expect(seen).toBe("/library");
  });

  it("ignores a go id that names no page", () => {
    setup("/library");
    press("go-nowhere");
    expect(seen).toBe("/library");
  });

  it.each(["shortcuts", "export-rekordbox", "check-rekordbox", "import"])(
    "does not run %s behind an open dialog, and runs it when none is open",
    (id) => {
      const action = vi.fn();
      const actions = { [id]: action } as unknown as Record<ActionCommandId, () => void>;
      render(
        <ScaleProvider>
          <MemoryRouter>
            <Harness actions={actions} />
          </MemoryRouter>
        </ScaleProvider>,
      );
      openDialog();
      press(id);
      expect(action).not.toHaveBeenCalled();
      document.body.innerHTML = "";
      press(id);
      expect(action).toHaveBeenCalledOnce();
    },
  );

  it("still hands the ids App answers to App", () => {
    const { settings } = setup();
    press("settings");
    expect(settings).toHaveBeenCalledOnce();
  });
});

describe("Match ticked playlists", () => {
  it("tells Clean to match when Clean is open", () => {
    const { onMatch } = setup("/clean");
    press("match-ticked");
    expect(onMatch).toHaveBeenCalledOnce();
    expect(seen).toBe("/clean");
  });

  it("opens Clean instead from any other page, and does not match yet", () => {
    const { onMatch } = setup("/library");
    press("match-ticked");
    expect(seen).toBe("/clean");
    // On Clean's Playlists, not the section Clean remembers (H3).
    expect(cleanReviewOpening({ state: seenState, key: "k" })).toEqual({ target: null, token: "k" });
    expect(onMatch).not.toHaveBeenCalled();
  });

  it("opens Clean's Playlists when Clean is open on a part that has no Match button", () => {
    render(
      <ScaleProvider>
        <MemoryRouter initialEntries={["/clean"]}>
          <Harness actions={{} as Record<ActionCommandId, () => void>} />
        </MemoryRouter>
      </ScaleProvider>,
    );
    press("match-ticked");
    expect(seen).toBe("/clean");
    expect(cleanReviewOpening({ state: seenState, key: "k" })).toEqual({ target: null, token: "k" });
  });

  it("does nothing behind an open dialog", () => {
    const { onMatch } = setup("/clean");
    openDialog();
    press("match-ticked");
    expect(onMatch).not.toHaveBeenCalled();
    expect(seen).toBe("/clean");
  });
});

describe("Sync to files", () => {
  it("tells Clean to sync when Clean is open", () => {
    const { onSync } = setup("/clean");
    press("sync-to-files");
    expect(onSync).toHaveBeenCalledOnce();
    expect(seen).toBe("/clean");
  });

  it("opens Clean instead from any other page, and does not sync yet", () => {
    const { onSync } = setup("/library");
    press("sync-to-files");
    expect(seen).toBe("/clean");
    // Plain: Clean comes back as it was left, with the open review Sync needs (H3 review).
    expect(seenState).toBeNull();
    expect(onSync).not.toHaveBeenCalled();
  });

  it("does nothing behind an open dialog", () => {
    const { onSync } = setup("/clean");
    openDialog();
    press("sync-to-files");
    expect(onSync).not.toHaveBeenCalled();
    expect(seen).toBe("/clean");
  });

  it("does not leave the page behind an open dialog", () => {
    const { onSync } = setup("/library");
    openDialog();
    press("sync-to-files");
    expect(onSync).not.toHaveBeenCalled();
    expect(seen).toBe("/library");
  });
});
