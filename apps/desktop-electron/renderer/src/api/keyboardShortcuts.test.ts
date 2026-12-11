import { describe, expect, it } from "vitest";
import { filterShortcuts, KEYBOARD_SHORTCUTS, KEYS } from "./keyboardShortcuts";
import { MATCH_KEYS, NEXT_TO_CHECK_KEY } from "../screens/clean/match/matchKeyboard";
import reviewTabSource from "../screens/clean/match/ReviewTab.tsx?raw";
import reviewTableSource from "../screens/clean/match/ReviewTable.tsx?raw";
import matchKeyboardSource from "../screens/clean/match/matchKeyboard.ts?raw";
import candidatePanelSource from "../screens/clean/match/CandidatePanel.tsx?raw";
import appSource from "../App.tsx?raw";
import modalSource from "../components/Modal.tsx?raw";
import globalSearchSource from "../components/shell/GlobalSearch.tsx?raw";
import inspectorSource from "../components/shell/TrackInspector.tsx?raw";
import sidebarSource from "../components/shell/Sidebar.tsx?raw";
import statusStripSource from "../components/shell/StatusStrip.tsx?raw";
import shellKeyboardSource from "../components/shell/shellKeyboard.ts?raw";
import playerShortcutsSource from "../components/player/usePlayerShortcuts.ts?raw";
import queuePanelSource from "../components/player/QueuePanel.tsx?raw";
import pageSearchSource from "../components/usePageSearch.ts?raw";
import libraryScreenSource from "../screens/library/LibraryScreen.tsx?raw";
import trackTableSource from "../components/table/TrackTable.tsx?raw";
import trackTableKeysSource from "../components/table/trackTableKeys.ts?raw";
import collectionsPaneSource from "../screens/library/CollectionsPane.tsx?raw";
import prepareLayoutSource from "../screens/prepare/PrepareLayout.tsx?raw";
import sourcePanelSource from "../screens/prepare/SourcePanel.tsx?raw";
import entryZoneSource from "../screens/prepare/SetEntryZone.tsx?raw";
import prepareScreenSource from "../screens/prepare/PrepareScreen.tsx?raw";
import timeCellSource from "../screens/prepare/prepareEditing.tsx?raw";
import keysScreenSource from "../screens/keys/KeysScreen.tsx?raw";
import appMenuSource from "../../../electron/appMenu.ts?raw";
import { NAV_DESTINATIONS } from "../components/shell/navRegistry";

describe("keyboardShortcuts", () => {
  it("filters by action name", () => {
    const rows = filterShortcuts(KEYBOARD_SHORTCUTS, "search");
    expect(rows.some((r) => r.action.includes("Search library"))).toBe(true);
    expect(rows.length).toBeLessThan(KEYBOARD_SHORTCUTS.length);
  });

  it("returns all when query empty", () => {
    expect(filterShortcuts(KEYBOARD_SHORTCUTS, "")).toHaveLength(KEYBOARD_SHORTCUTS.length);
  });
});

describe("the Library's shortcuts (LIBUI-10)", () => {
  it("documents the keys the page binds", () => {
    const library = KEYBOARD_SHORTCUTS.filter((row) => row.context === "Library");

    expect(library.map((row) => row.shortcut).sort()).toEqual(
      ["Alt+Up / Alt+Down", "Ctrl+A", "Ctrl+F", "Delete", "Enter", "Esc", "F2", "Shift+F10"].sort(),
    );
  });

  it("says what each one does, in the words LIB-12 chose", () => {
    const action = (shortcut: string) =>
      KEYBOARD_SHORTCUTS.find((row) => row.context === "Library" && row.shortcut === shortcut)
        ?.action;

    expect(action("Enter")).toBe("Play the selected track");
    expect(action("Esc")).toBe("Clear the selection");
    expect(action("Shift+F10")).toBe("Open the track menu");
    expect(action("F2")).toBe("Rename the selected Collection");
    expect(action("Delete")).toBe("Delete the selected Collection");
  });

  it("lists Ctrl+F for the Library and Prepare only: the Results screen it was shared with is gone", () => {
    const focus = KEYBOARD_SHORTCUTS.filter((row) => row.shortcut === "Ctrl+F");

    // M480: Prepare answers it too, with its Library tab's search.
    expect(focus.map((row) => row.context)).toEqual(["Library", "Prepare"]);
  });
});

describe("the Match area's shortcuts (CLEAN-12, C14)", () => {
  const clean = KEYBOARD_SHORTCUTS.filter((row) => row.context === "Clean");

  it("documents every key the review binds, as it names them", () => {
    const keys = Object.values(MATCH_KEYS);

    // Each command's key appears in the dialog: the arrows as a pair.
    for (const key of [...keys, NEXT_TO_CHECK_KEY]) {
      expect(clean.some((row) => row.shortcut.split(" / ").includes(key)), key).toBe(true);
    }
    // Six, and N for the next track still to check (M508, moved from six with no N).
    expect(clean).toHaveLength(7);
  });

  it("lists Enter as Play and Ctrl+Space as Tick, answered on the review's row", () => {
    const action = (shortcut: string) => clean.find((row) => row.shortcut === shortcut)?.action;
    expect(action("Enter")).toBe("Play the track");
    // Moved for M465/M482 (D34): Space plays everywhere, Ctrl+Space ticks.
    expect(action("Ctrl+Space")).toBe("Tick or untick the track");
    expect(action("Space")).toBeUndefined();
    expect(MATCH_KEYS.play).toBe("Enter");
    // Moved for M482: the review's tick key is Ctrl+Space, so its row matches the dialog's again.
    expect(MATCH_KEYS.tick).toBe("Ctrl+Space");
    expect(reviewTableSource).toMatch(/event\.key === "Enter"/);
    expect(reviewTableSource).toMatch(/event\.key === " " && \(event\.ctrlKey \|\| event\.metaKey\)/);
  });

  it("lists no decision key beyond the tick: N only moves to the next track to check (M508)", () => {
    expect(clean.find((row) => row.shortcut === "N")?.action).toBe("Next track still to check");
    expect(clean.map((row) => row.shortcut)).not.toContain("S");
  });

  it("lists the side panel's keys under its own name (M508)", () => {
    const panel = KEYBOARD_SHORTCUTS.filter((row) => row.context === "Check the match");
    expect(panel.map((row) => row.shortcut)).toEqual(["Left / Right", "1–9", "Enter", "Shift+Enter", "Backspace"]);
  });

  it("binds no modified key but Select all, so none can collide with a shell shortcut", () => {
    // Ctrl+A is the Library's select all, taken only outside a field and a dialog; no shell shortcut uses it.
    // Moved for M482: the tick is Ctrl+Space, as in every track table, and no shell shortcut uses it.
    for (const row of clean.filter((r) => r.shortcut !== MATCH_KEYS["select-all"] && r.shortcut !== "Ctrl+Space")) {
      expect(row.shortcut).not.toMatch(/Ctrl|Alt|Shift|Cmd/);
    }
  });

  it("leaves Space to the player everywhere but a tickable row", () => {
    // The tick is bound on the row (ReviewTable), not in the shared key map.
    expect(matchKeyboardSource).not.toMatch(/case " "/);
    // Moved for M482 (D34): no page takes Space from the player.
    expect(KEYBOARD_SHORTCUTS.filter((row) => row.shortcut === "Space").map((row) => row.context)).toEqual([
      "Player",
    ]);
  });

  it("answers each key in the code that binds it", () => {
    expect(matchKeyboardSource).toMatch(/"Escape"/);
    expect(matchKeyboardSource).toMatch(/case "ArrowUp"/);
    expect(matchKeyboardSource).toMatch(/case "ArrowDown"/);
    expect(reviewTabSource).toMatch(/matchCommand\(event\)/);
  });
});

describe("only shortcuts that work (PAGES-03B)", () => {
  const rows = (context: string) => KEYBOARD_SHORTCUTS.filter((row) => row.context === context);
  const shortcuts = KEYBOARD_SHORTCUTS.map((row) => row.shortcut);

  it("no longer lists keys nothing answers to", () => {
    // The Qt app's, from before the Electron shell: Match and Results are gone and there is
    // no History panel. (Ctrl+E and Ctrl+R came back as the menu's Export and Check for changes, E3.)
    for (const gone of ["Ctrl+H", "Ctrl+Shift+F"]) {
      expect(shortcuts, gone).not.toContain(gone);
    }
    const contexts = new Set(KEYBOARD_SHORTCUTS.map((row) => row.context));
    for (const gone of ["Match", "Results", "History"]) expect(contexts.has(gone), gone).toBe(false);
  });

  it("lists the menu's: Open, Settings and the three size keys", () => {
    for (const key of ["Ctrl+O", "Ctrl+,", "Ctrl+=", "Ctrl+-", "Ctrl+0"]) {
      expect(shortcuts, key).toContain(key);
    }
    expect(KEYBOARD_SHORTCUTS.find((row) => row.shortcut === "Ctrl+0")?.action).toMatch(/default text size/i);
    expect(KEYBOARD_SHORTCUTS.find((row) => row.shortcut === "Ctrl+O")?.action).toMatch(/import/i);
  });

  it("lists the track tables' keys, and answers them in the table's code", () => {
    expect(rows("Tables").map((row) => row.shortcut)).toEqual([
      "Up / Down",
      "Shift+Up / Shift+Down",
      "Home / End",
      "Page Up / Page Down",
      "Ctrl+Space",
    ]);
    expect(rows("Tables").map((row) => row.action)).toEqual([
      "Select the previous or next track",
      "Extend the selection",
      "First or last track",
      "A page up or down",
      "Add or remove the focused track",
    ]);
    expect(trackTableKeysSource).toMatch(/case "ArrowDown"/);
    expect(trackTableKeysSource).toMatch(/case "PageUp"/);
    expect(trackTableKeysSource).toMatch(/case "Home"/);
    expect(trackTableKeysSource).toMatch(/key === " "/);
  });

  it("lists Prepare's", () => {
    expect(rows("Prepare").length).toBeGreaterThanOrEqual(2);
    expect(rows("Prepare").map((row) => row.shortcut).join("|")).toMatch(/Left/);
    expect(rows("Prepare").map((row) => row.shortcut).join("|")).toMatch(/Enter/);
  });

  it("lists no action twice in one context", () => {
    const seen = new Set<string>();
    for (const row of KEYBOARD_SHORTCUTS) {
      const key = `${row.context}|${row.action}`;
      expect(seen.has(key), key).toBe(false);
      seen.add(key);
    }
  });

  it("spells American, and never says engine or job", () => {
    for (const row of KEYBOARD_SHORTCUTS) {
      expect(`${row.action} ${row.context}`).not.toMatch(/\b(engine|jobs?)\b|colour|behaviour|analyse/i);
    }
  });

  // Each shortcut is read against the code that answers it. A row whose handler is renamed
  // or removed fails here instead of staying in the dialog as a promise.
  const handlers: Array<[shortcut: string, context: string, source: string, pattern: RegExp]> = [
    ["Ctrl+K", "Everywhere", globalSearchSource, /key\.toLowerCase\(\) === "k"/],
    ["Ctrl+I", "Everywhere", inspectorSource, /key\.toLowerCase\(\) === "i"/],
    ["Ctrl+B", "Everywhere", sidebarSource, /key\.toLowerCase\(\) === "b"/],
    ["Ctrl+Shift+A", "Everywhere", statusStripSource, /shiftKey && event\.key\.toLowerCase\(\) === "a"/],
    ["F6", "Everywhere", shellKeyboardSource, /key !== "F6"/],
    ["Shift+F6", "Everywhere", shellKeyboardSource, /nextPane\(shownPanes\(\), document\.activeElement, event\.shiftKey\)/],
    // One row for the two keys (M444): F1 is the page's own, Ctrl+/ is the Help item's registered accelerator (E3).
    ["Ctrl+/ / F1", "Everywhere", appSource, /key === "F1"/],
    ["Ctrl+/ / F1", "Everywhere", appMenuSource, /"Keyboard shortcuts", \{ accelerator: "CmdOrCtrl\+\/" \}/],
    ["Ctrl+E", "Everywhere", appMenuSource, /"Export to Rekordbox…", \{ accelerator: "CmdOrCtrl\+E" \}/],
    ["Ctrl+R / F5", "Everywhere", appMenuSource, /"Check for changes", \{ accelerator: "CmdOrCtrl\+R" \}[\s\S]*accelerator: "F5"/],
    ["Alt+T", "Everywhere", appSource, /event\.code !== "KeyT"[\s\S]*focusNewest\(\)/],
    ["Esc", "Everywhere", modalSource, /key === "Escape"/],
    ["Ctrl+F", "Library", pageSearchSource, /key\.toLowerCase\(\) !== "f"/],
    ["Ctrl+F", "Prepare", sourcePanelSource, /key\.toLowerCase\(\) !== "f"[\s\S]*openLibrarySearch\.current\(\)/],
    ["Ctrl+A", "Library", libraryScreenSource, /key\.toLowerCase\(\) === "a"/],
    ["Enter", "Library", trackTableSource, /key === "Enter" && onRowActivate/],
    ["Esc", "Library", trackTableSource, /key === "Escape" && onClearSelection/],
    ["Shift+F10", "Library", trackTableSource, /shiftKey && event\.key === "F10"/],
    ["Alt+Up / Alt+Down", "Library", trackTableSource, /event\.altKey &&\s+onRowMove/],
    ["F2", "Library", collectionsPaneSource, /key === "F2"/],
    ["Delete", "Library", collectionsPaneSource, /key === "Delete"/],
    ["Space", "Player", playerShortcutsSource, /event\.key === " "/],
    ["Ctrl+Right", "Player", playerShortcutsSource, /case "ArrowRight"/],
    ["Ctrl+Left", "Player", playerShortcutsSource, /case "ArrowLeft"/],
    ["Ctrl+Up", "Player", playerShortcutsSource, /case "ArrowUp"/],
    ["Ctrl+Down", "Player", playerShortcutsSource, /case "ArrowDown"/],
    ["Alt+Up / Alt+Down", "Player", queuePanelSource, /altKey && event\.key === "ArrowUp"/],
    ["Delete", "Player", queuePanelSource, /key === "Delete"/],
    ["Up / Down", "Player", queuePanelSource, /key === "ArrowUp" \|\| event\.key === "ArrowDown"/],
    ["Home / End", "Player", queuePanelSource, /key === "Home" \|\| event\.key === "End"/],
    ["Enter", "Player", queuePanelSource, /key === "Enter"/],
    ["Menu key / Shift+F10", "Player", queuePanelSource, /key === "ContextMenu"/],
    ["Enter", "Clean", reviewTableSource, /event\.key === "Enter"/],
    ["Ctrl+Space", "Clean", reviewTableSource, /event\.key === " " && \(event\.ctrlKey \|\| event\.metaKey\)/],
    ["N", "Clean", matchKeyboardSource, /case "N":[\s\S]*"next-to-check"/],
    ["Left / Right", "Check the match", candidatePanelSource, /event\.key === "ArrowLeft" \? -1 : event\.key === "ArrowRight"/],
    ["1–9", "Check the match", candidatePanelSource, /\/\^\[1-9\]\$\/\.test\(event\.key\)/],
    ["Enter", "Check the match", candidatePanelSource, /event\.key === "Enter"[\s\S]*takePicked\.current\(event\.shiftKey\)/],
    ["Shift+Enter", "Check the match", candidatePanelSource, /takePicked\.current\(event\.shiftKey\)/],
    ["Backspace", "Check the match", candidatePanelSource, /event\.key === "Backspace"/],
  ];

  it.each(handlers)("%s (%s) has a handler", (shortcut, context, source, pattern) => {
    expect(KEYBOARD_SHORTCUTS.some((row) => row.shortcut === shortcut && row.context === context)).toBe(true);
    expect(source).toMatch(pattern);
  });

  it("lists the Keys page's Ctrl, Command and Shift clicks, and answers them in its code (PAGES-16)", () => {
    const keys = rows("Keys");
    expect(keys.map((row) => row.shortcut)).toEqual(["Ctrl+Click", "Shift+Click"]);
    expect(keys[0]!.action).toBe("Add or remove a key from the choice");
    expect(keys[1]!.action).toBe("Choose every key between the last one and this one");
    expect(keysScreenSource).toMatch(/modeFromEvent/);
  });

  it("answers Prepare's keys in Prepare's code", () => {
    expect(prepareLayoutSource).toMatch(/key !== "ArrowLeft" && event\.key !== "ArrowRight"/);
    expect(entryZoneSource).toMatch(/key === "Enter"/);
    // FLW-17, FLW-18: the table's own keys, and the cell's.
    expect(prepareScreenSource).toMatch(/event\.altKey[\s\S]*"ArrowUp"[\s\S]*"ArrowDown"/);
    expect(prepareScreenSource).toMatch(/"Delete"/);
    // Enter plays from here and F2 edits the mix-in time (C188); the rows below say so.
    expect(prepareScreenSource).toMatch(/onRowActivate=[\s\S]*playFrom/);
    expect(prepareScreenSource).toMatch(/onRowEdit=[\s\S]*startTimeEdit/);
    expect(timeCellSource).toMatch(/event\.key === "Tab"/);
    expect(timeCellSource).toMatch(/event\.key === "Escape"/);
  });

  it("lists Prepare's entry keys and the cell's (FLW-17, FLW-18)", () => {
    const prepare = rows("Prepare");
    const keyOf = (action: RegExp) => prepare.find((row) => action.test(row.action))?.shortcut;
    expect(keyOf(/Move the selected tracks/)).toBe("Alt+Up / Alt+Down");
    expect(keyOf(/Remove the selected tracks/)).toBe("Delete");
    expect(keyOf(/Play from here/)).toBe("Enter");
    expect(keyOf(/Edit mix-in time/)).toBe("F2");
    expect(keyOf(/^Save a typed time$/)).toBe("Enter (while typing)");
    expect(keyOf(/Save a typed time and go to the next/)).toBe("Tab");
    expect(keyOf(/Drop a typed time/)).toBe("Esc");
  });

  it("gets the menu's keys from the menu, each with the accelerator it lists", () => {
    const accelerators: Record<string, string> = {
      "Ctrl+O": "CmdOrCtrl+O",
      "Ctrl+,": "CmdOrCtrl+,",
      "Ctrl+=": "CmdOrCtrl+=",
      "Ctrl+-": "CmdOrCtrl+-",
      "Ctrl+0": "CmdOrCtrl+0",
    };
    for (const [shown, accelerator] of Object.entries(accelerators)) {
      expect(appMenuSource, shown).toContain(`"${accelerator}"`);
    }
  });

  it("names each menu key with the menu item's own words (W1)", () => {
    const menu: Array<[shortcut: string, accelerator: string, label: string]> = [
      ["Ctrl+O", "CmdOrCtrl+O", "Import a Rekordbox file…"],
      ["Ctrl+,", "CmdOrCtrl+,", "Settings"],
      // M444: the size items say what they change, in the menu and here alike.
      ["Ctrl+=", "CmdOrCtrl+=", "Larger text"],
      ["Ctrl+-", "CmdOrCtrl+-", "Smaller text"],
      ["Ctrl+0", "CmdOrCtrl+0", "Default text size"],
    ];
    for (const [shortcut, accelerator, label] of menu) {
      // The menu item says this label with this accelerator, on one line of appMenu.ts (M404: the item's
      // trailing "…" goes with the package that owns appMenu.ts, so it is optional there).
      expect(appMenuSource, shortcut).toMatch(new RegExp(`"${label}…?"[^\\n]*accelerator: "${accelerator.replace("+", "\\+")}"`));
      const row = KEYBOARD_SHORTCUTS.find((entry) => entry.shortcut === shortcut);
      expect(row?.action, shortcut).toBe(label);
    }
    // The panels are ticked items in the menu, named by what they are; the list says what the key
    // does to them, naming the same item (M444, moved from the bare menu label).
    const panels: Array<[shortcut: string, accelerator: string, label: string, action: string]> = [
      ["Ctrl+I", "CmdOrCtrl+I", "Track details", "Show or hide Track details"],
      ["Ctrl+B", "CmdOrCtrl+B", "Sidebar", "Show or hide the sidebar"],
    ];
    for (const [shortcut, accelerator, label, action] of panels) {
      expect(appMenuSource, shortcut).toMatch(new RegExp(`"${label}"[^\\n]*accelerator: "${accelerator.replace("+", "\\+")}"`));
      expect(KEYBOARD_SHORTCUTS.find((entry) => entry.shortcut === shortcut)?.action, shortcut).toBe(action);
    }
    // Ctrl+? opens what Help calls "Keyboard shortcuts".
    expect(appMenuSource).toContain('"Keyboard shortcuts"');
    expect(KEYBOARD_SHORTCUTS.find((entry) => entry.shortcut === "Ctrl+/ / F1")?.action).toBe("Keyboard shortcuts");
  });

  it("names the File menu's actions with the menu item's own words (E3)", () => {
    for (const label of ["Export to Rekordbox…", "Check for changes"]) {
      expect(appMenuSource, label).toContain(`"${label}"`);
      expect(KEYBOARD_SHORTCUTS.some((row) => row.action === label && row.context === "Everywhere"), label).toBe(true);
    }
  });

  it("lists Match ticked playlists and Sync to files… with the menu item's words and keys", () => {
    const match = KEYBOARD_SHORTCUTS.find((row) => row.action === "Match ticked playlists");
    const sync = KEYBOARD_SHORTCUTS.find((row) => row.action === "Sync to files…");
    expect(match).toMatchObject({ context: "Everywhere", shortcut: "Ctrl+M" });
    expect(sync).toMatchObject({ context: "Everywhere", shortcut: "Ctrl+Shift+S" });
    expect(sync?.macShortcut).toBeUndefined();
    expect(appMenuSource).toMatch(/command\("match-ticked", "Match ticked playlists", \{[^}]*"CmdOrCtrl\+M"/);
    expect(appMenuSource).toMatch(/command\("sync-to-files", "Sync to files…", \{ accelerator: "CmdOrCtrl\+Shift\+S" \}/);
  });

  it("shows a Mac the Match key the menu gives it (Cmd+Shift+M, as Cmd+M is Minimize)", () => {
    const constant = /MAC_MATCH_TICKED_ACCELERATOR = "([^"]+)"/.exec(appMenuSource)?.[1];
    expect(constant).toBeDefined();
    const mac = KEYBOARD_SHORTCUTS.find((row) => row.action === "Match ticked playlists")?.macShortcut;
    expect(mac).toBe(constant!.replace("Cmd", "Ctrl"));
    expect(appMenuSource).toMatch(/accelerator: mac \? MAC_MATCH_TICKED_ACCELERATOR : "CmdOrCtrl\+M"/);
  });

  it("calls the always-on context Everywhere, not Global (W2)", () => {
    expect(KEYBOARD_SHORTCUTS.some((row) => row.context === "Global")).toBe(false);
    // The pages lead the list (E3); the keys that work on every page follow them.
    expect(KEYBOARD_SHORTCUTS[0]!.context).toBe("Pages");
    expect(KEYBOARD_SHORTCUTS.some((row) => row.context === "Everywhere")).toBe(true);
  });
});

describe("the Pages keys (E3)", () => {
  const pages = KEYBOARD_SHORTCUTS.filter((row) => row.context === "Pages");

  it("comes first in the list, with one row per page in the sidebar's order, then Settings", () => {
    expect(KEYBOARD_SHORTCUTS[0]!.context).toBe("Pages");
    expect(pages.map((row) => `${row.action} ${row.shortcut}`)).toEqual([
      "Library Ctrl+1",
      "Clean Ctrl+2",
      "Keys Ctrl+3",
      "Statistics Ctrl+4",
      "Prepare Ctrl+5",
      "Discover Ctrl+6",
      "Settings Ctrl+,",
    ]);
  });

  it("reads each row from the registry: the sidebar's hint, the menu and this list say one key", () => {
    for (const destination of NAV_DESTINATIONS) {
      const row = pages.find((entry) => entry.action === destination.label);
      expect(row?.shortcut, destination.label).toBe(destination.shortcut?.replace("Mod", "Ctrl"));
    }
    expect(appMenuSource).toContain("`CmdOrCtrl+${at + 1}`");
    NAV_DESTINATIONS.filter((d) => d.id !== "settings").forEach((destination, at) => {
      // The Go menu numbers its items in the same order, from `GO_PAGES`.
      expect(appMenuSource).toContain(`["go-${destination.id}", "${destination.label}"]`);
      expect(destination.shortcut).toBe(`Mod+${at + 1}`);
    });
  });

  it("gives no key to two rows among the pages and the keys that work everywhere", () => {
    const keys = KEYBOARD_SHORTCUTS.filter((row) => row.context === "Pages" || row.context === "Everywhere").map(
      (row) => row.shortcut,
    );
    expect(keys.filter((key, at) => keys.indexOf(key) !== at)).toEqual([]);
  });
});

describe("one source for the keys a menu shows (C127)", () => {
  it("names each shortcut once, as the list writes it", () => {
    expect(KEYS).toEqual({
      play: "Enter",
      edit: "F2",
      remove: "Delete",
      selectAll: "Ctrl+A",
      clear: "Esc",
      menu: "Shift+F10",
    });
  });

  it("uses those names in the rows", () => {
    const library = (shortcut: string) => KEYBOARD_SHORTCUTS.some((row) => row.context === "Library" && row.shortcut === shortcut);
    for (const key of [KEYS.play, KEYS.edit, KEYS.remove, KEYS.selectAll, KEYS.clear, KEYS.menu]) {
      expect(library(key), key).toBe(true);
    }
  });

  it("lists Prepare's Enter as Play from here and F2 as Edit mix-in time", () => {
    const prepare = KEYBOARD_SHORTCUTS.filter((row) => row.context === "Prepare");
    expect(prepare).toContainEqual({ context: "Prepare", action: "Play from here", shortcut: "Enter" });
    expect(prepare).toContainEqual({ context: "Prepare", action: "Edit mix-in time", shortcut: "F2" });
  });
});
