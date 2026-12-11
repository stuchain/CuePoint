/**
 * The Get started panel with its data and its doors: what the steps tick from, and where each
 * button goes. Mounted by the shell in the right column (RightColumn's `guide`).
 *
 * Match this playlist starts the same match Clean's Playlists tick and Match press does: the same
 * request (`matchRequest`) to the same bridge call, then Clean opens to follow it.
 */
import { useNavigate } from "react-router-dom";

import { useActiveJob } from "../shell/useActiveJob";
import { reportUnexpected } from "../../reporting/reporting";
import { NEEDS_DESKTOP, userMessage } from "../../api/userMessage";
import { libraryExportState, libraryImportState } from "../../screens/library/libraryLink";
import { matchStartedLine } from "../../screens/clean/cleanFormat";
import { matchRequest } from "../../screens/clean/match/matchPlaylists";
import { settingsFocusState } from "../../screens/settingsLink";
import { useToast } from "../Toast";
import { GuidePanel, type GuideTry } from "./GuidePanel";
import {
  chooseGuidePlaylist,
  closeGuide,
  markSeenInRekordbox,
  skipAllGuideSteps,
  skipGuideStep,
} from "./guideState";
import { showMe } from "./spotlightTargets";
import { useGuideProgress } from "./useGuideProgress";

const TRY_PATHS: Record<GuideTry, string> = {
  keys: "/keys",
  prepare: "/prepare",
  discover: "/discover",
};

export function GuideDock() {
  const navigate = useNavigate();
  const { push } = useToast();
  const progress = useGuideProgress();
  const matching = useActiveJob().jobs.some((job) => job.type === "clean_match");

  const signIn = () => {
    // The guide stays open and ticks through the sign-in's own announcement. Without the bridge,
    // Settings is where to go instead.
    const start = window.cuepoint?.beatportSignIn;
    if (start) {
      start().catch(() => {});
      return;
    }
    navigate("/settings", { state: settingsFocusState("beatport-token") });
  };

  const matchChosen = async () => {
    const { chosenRow, whole } = progress;
    if (!chosenRow || !whole) return;
    const start = window.cuepoint?.startCleanMatch;
    if (!start) {
      push(NEEDS_DESKTOP, "warning");
      return;
    }
    chooseGuidePlaylist(chosenRow.id);
    const request = matchRequest({ whole: false, playlists: [chosenRow] }, whole);
    try {
      const started = await start({ selection: request.selection, rematch: request.again, label: request.label });
      push(matchStartedLine(started).replace(/[.]$/, ""), "info");
      // Clean shows the run; the guide ticks when it ends.
      navigate("/clean");
    } catch (cause) {
      reportUnexpected(cause);
      push(userMessage(cause), "warning");
    }
  };

  // Without a library there is nothing to match or sync, so Skip all only puts the guide away.
  const hasLibrary = progress.steps[0]?.status === "done";

  return (
    <GuidePanel
      steps={progress.steps}
      doneCount={progress.doneCount}
      chosen={progress.chosen}
      playlists={progress.playlists}
      toCheck={progress.toCheck}
      matching={matching}
      onHide={closeGuide}
      onSkip={skipGuideStep}
      onSkipAll={() => (hasLibrary ? skipAllGuideSteps() : closeGuide())}
      onImport={(path) => navigate("/library", { state: libraryImportState(path) })}
      onSignIn={signIn}
      onChoosePlaylist={chooseGuidePlaylist}
      onMatch={() => void matchChosen()}
      onOpenClean={() => navigate("/clean")}
      onOpenExport={() => navigate("/library", { state: libraryExportState() })}
      onSeen={markSeenInRekordbox}
      onShowMe={showMe}
      onTry={(id) => navigate(TRY_PATHS[id])}
    />
  );
}
