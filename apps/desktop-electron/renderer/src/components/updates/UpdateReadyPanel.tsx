import type { UpdateState } from "../../api/cuepointBridge.types";
import { useEffect, useRef } from "react";

import { Modal } from "../Modal";
import { whenWorkEnds } from "./restartStore";
import { ReleaseNotesView } from "./ReleaseNotesView";
import type { RestartFlow } from "./useRestartFlow";

interface UpdateReadyPanelProps {
  open: boolean;
  /** An update that is `ready` (restart to install) or `manual` (download it by hand). */
  state: UpdateState;
  onClose: () => void;
  /** The restart flow; given for `ready`. */
  flow?: RestartFlow;
}

/** "CuePoint 1.2.3 is ready"; a build that told no version says "A new version of CuePoint is ready" (no double space). */
export function updateTitle(version: string | null | undefined, word: "out" | "ready"): string {
  const named = version?.trim();
  return named ? `CuePoint ${named} is ${word}` : `A new version of CuePoint is ${word}`;
}

/** An update that downloaded but did not install (ELECTRON-F): its installer can be run by hand. */
export function installFailed(state: UpdateState | null | undefined): boolean {
  return state?.status === "failed" && state.error === "install-failed";
}

/** "Download 1.0.5", the button that opens the installer of the version that did not install. */
export function downloadWords(version: string | null | undefined): string {
  const named = version?.trim();
  return named ? `Download ${named}` : "Download";
}

/**
 * The panel the status strip's update item opens (DIST-07, DEC-171): the release notes, and
 * Restart now or Later (Download or Later when the person has to fetch it).
 */
export function UpdateReadyPanel({ open, state, onClose, flow }: UpdateReadyPanelProps) {
  const body = useRef<HTMLDivElement>(null);
  const confirming = flow?.confirming === true;
  // The buttons change under the one that was pressed, so focus goes to the safe one ("Restart when
  // done", or Later when work cannot be told): a second Enter must not pick "Restart now".
  useEffect(() => {
    if (!confirming) return;
    const dialog = body.current?.closest('[role="dialog"]');
    const buttons = [...(dialog?.querySelectorAll("button") ?? [])];
    const safe = buttons.find((b) => b.textContent === "Restart when done") ?? buttons.find((b) => b.textContent === "Later");
    safe?.focus();
  }, [confirming]);

  const manual = state.status === "manual";
  const title = updateTitle(state.version, manual ? "out" : "ready");

  if (manual && state.manualReason === "needs-newer-macos") {
    // Downloading it would not help: macOS will not open it on this Mac (DEC-296).
    return (
      <Modal open={open} title={title} onClose={onClose}>
        <p className="cp-update-panel__note">
          It needs a newer version of macOS than this Mac has, so CuePoint stays on this version.
        </p>
        <ReleaseNotesView notes={state.notes} />
      </Modal>
    );
  }

  if (manual || !flow) {
    return (
      <Modal
        open={open}
        title={title}
        onClose={onClose}
        secondaryAction={{ label: "Later", onClick: onClose }}
        primaryAction={{
          label: "Download",
          onClick: () => {
            void window.cuepoint?.updates?.openReleasePage?.("update");
          },
        }}
      >
        <ReleaseNotesView notes={state.notes} />
      </Modal>
    );
  }

  if (flow.confirming) {
    return (
      <Modal
        open={open}
        title={title}
        onClose={flow.cancel}
        // "Restart now" is the main button wherever it is asked (M279); the careful choice is beside it,
        // and the × and Escape are Later.
        secondaryAction={
          flow.unknown
            ? { label: "Later", onClick: flow.cancel }
            : { label: "Restart when done", onClick: flow.restartWhenDone }
        }
        primaryAction={{ label: "Restart now", onClick: flow.restartNow }}
      >
        <div ref={body}>
          {flow.unknown ? (
            <p className="cp-update-panel__ask">CuePoint could not tell whether work is still running.</p>
          ) : (
            <p className="cp-update-panel__ask">{flow.work ?? "Background work"} is still running.</p>
          )}
          <p className="cp-update-panel__note">
            {flow.unknown
              ? "Restarting now would stop anything that is."
              : "Restarting now stops it. Restarting when it is done keeps what it has finished."}
          </p>
        </div>
      </Modal>
    );
  }

  if (flow.waiting) {
    return (
      <Modal
        open={open}
        title={title}
        onClose={onClose}
        secondaryAction={{
          label: "Cancel restart",
          onClick: () => {
            flow.stopWaiting();
            onClose();
          },
        }}
        primaryAction={{ label: "Restart now", onClick: flow.restartNow }}
      >
        <p className="cp-update-panel__ask">{whenWorkEnds(flow.work)}.</p>
        <ReleaseNotesView notes={state.notes} />
      </Modal>
    );
  }

  return (
    <Modal
      open={open}
      title={title}
      onClose={onClose}
      secondaryAction={{ label: "Later", onClick: onClose }}
      primaryAction={{ label: "Restart now", onClick: flow.request }}
    >
      <ReleaseNotesView notes={state.notes} />
      <p className="cp-update-panel__note">If you choose Later, CuePoint installs it when you quit.</p>
    </Modal>
  );
}
