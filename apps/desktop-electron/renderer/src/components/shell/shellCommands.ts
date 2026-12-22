import { useEffect } from "react";

/**
 * Commands the menu sends to a part of the shell that owns its own state (FLW-20).
 *
 * The search dialog (K8) is opened this way by the sidebar's button. The sidebar and the Inspector each keep their open/closed state to themselves, and
 * `App.tsx` answering "toggle-sidebar" must not reach into either. It says the command
 * here and whichever part listens does the toggling, the way its own shortcut does.
 */
type ShellCommand =
  | "toggle-sidebar"
  | "toggle-inspector"
  | "open-search"
  // File → Match ticked playlists and Sync to files… (E3): the page that owns the button listens.
  | "match-ticked"
  | "sync-to-files";

const EVENT = "cuepoint:shell-command";

/** Say a command. True when a part of the shell that listens for it was there to take it. */
export function emitShellCommand(command: ShellCommand): boolean {
  return !window.dispatchEvent(new CustomEvent<ShellCommand>(EVENT, { detail: command, cancelable: true }));
}

export function useShellCommand(command: ShellCommand, run: () => void): void {
  useEffect(() => {
    const onCommand = (event: Event) => {
      if ((event as CustomEvent<ShellCommand>).detail !== command) return;
      event.preventDefault();
      run();
    };
    window.addEventListener(EVENT, onCommand);
    return () => window.removeEventListener(EVENT, onCommand);
  }, [command, run]);
}
