import { useEffect, useRef } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { MENU_COMMAND_IDS, sizeAfterCommand } from "../../api/menuCommands";
import { useScale } from "../../tokens/ScaleContext";
import { findDestinationById, findOwningDestination } from "./navRegistry";
import { isDialogOpen } from "./shellKeyboard";
import { cleanPlaylistsState } from "../../screens/clean/cleanLink";
import { emitShellCommand } from "./shellCommands";

type MenuCommandId = (typeof MENU_COMMAND_IDS)[number];

/**
 * The actions that must not run behind an open dialog: the shortcuts list would open on top of it,
 * and the others navigate or start work under it. The keys App answers itself are guarded the same
 * way (C201).
 */
const NOT_BEHIND_A_DIALOG: ReadonlySet<string> = new Set(["shortcuts", "export-rekordbox", "check-rekordbox", "import"]);

/**
 * The commands App answers. The size ones, the Go pages and the two actions that belong to a page
 * (Match ticked playlists, Sync to files) are answered here, so App's record needs none of them.
 */
export type ActionCommandId = Exclude<MenuCommandId, `size-${string}` | `go-${string}` | "match-ticked" | "sync-to-files">;

/**
 * Answer the native menu's commands (FLW-20, DEC-204).
 *
 * Main builds the menu and sends the id of the item picked. A page or dialog command is
 * the caller's to run; a size command (Bigger, Smaller, Default size, or a size picked
 * in View → Size) steps the Size setting, so the menu and Settings → Appearance are one
 * setting. Go → page opens the page (not behind a dialog); Match ticked playlists says so to Clean,
 * and Sync to files does the same.
 * An id nothing here knows is ignored: the page never runs what it was not given.
 */
export function useMenuCommands(actions: Record<ActionCommandId, () => void>): void {
  const { scale, setScale } = useScale();
  const navigate = useNavigate();
  const pathname = useLocation().pathname;
  const latest = useRef({ actions, scale, setScale, navigate, pathname });
  latest.current = { actions, scale, setScale, navigate, pathname };

  useEffect(() => {
    const menu = window.cuepoint?.menu;
    if (!menu) return undefined;
    return menu.onCommand((id) => {
      const { actions: run, scale: current, setScale: set, navigate: go, pathname: here } = latest.current;
      if (id.startsWith("go-")) {
        const page = findDestinationById(id.slice("go-".length));
        // Not behind an open dialog, as the keys the page answers itself are not (C201).
        if (page?.enabled && !isDialogOpen()) go(page.path);
        return;
      }
      if (id === "match-ticked" || id === "sync-to-files") {
        if (isDialogOpen()) return;
        // Both are Clean's buttons, and only the part that is showing listens (H3).
        const taken = findOwningDestination(here)?.id === "clean" && emitShellCommand(id);
        if (taken) return;
        // Match: open Clean's Playlists, where the button is. Sync needs the open review, so Clean
        // comes back as it was left: opening Playlists would close it.
        if (id === "match-ticked") go("/clean", { state: cleanPlaylistsState() });
        else if (findOwningDestination(here)?.id !== "clean") go("/clean");
        return;
      }
      if (Object.prototype.hasOwnProperty.call(run, id)) {
        if (NOT_BEHIND_A_DIALOG.has(id) && isDialogOpen()) return;
        run[id as ActionCommandId]();
        return;
      }
      const size = sizeAfterCommand(id, current);
      if (size === null) return;
      set(size);
      // The next command steps from this size, not from the last render's. Two presses
      // of Smaller can arrive before React renders the first (each IPC message is its own
      // task, the render another), and both would otherwise step from the same size.
      latest.current.scale = size;
    });
  }, []);
}
