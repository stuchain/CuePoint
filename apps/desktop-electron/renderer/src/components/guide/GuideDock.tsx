/**
 * The Get started panel with its data and its doors: what the steps tick from, and where each
 * button goes. Mounted by the shell in the right column (RightColumn's `guide`).
 *
 * Match this playlist starts the same match Clean's Playlists tick and Match press does, through
 * Clean's own start (`startPlaylistMatch`: the same request, toast, finished line and run name),
 * then Clean opens on its Playlists to follow it. Check and Sync open the chosen playlist's review,
 * because Next to check and Sync to files exist only there.
 */
import { useNavigate } from "react-router-dom";

import { useActiveJob } from "../shell/useActiveJob";
import { useBeatportSignIn } from "../shell/useBeatportSignIn";
import { libraryExportState, libraryImportState } from "../../screens/library/libraryLink";
import { cleanPlaylistsState, cleanReviewState } from "../../screens/clean/cleanLink";
import { startPlaylistMatch } from "../../screens/clean/useCleanMatch";
import { matchRequest } from "../../screens/clean/match/matchPlaylists";
import { settingsFocusState } from "../../screens/settingsLink";
import { useToast } from "../Toast";
import type { GuideStepId } from "./guideSteps";
import { GuidePanel, type GuideTry } from "./GuidePanel";
import {
  chooseGuidePlaylist,
  closeGuide,
  focusGuideEntry,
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
  const { push, dismissKey } = useToast();
  const progress = useGuideProgress();
  // Signed out, the searches would all fail: the match button signs in first, as Clean's does (G2).
  const signedIn = useBeatportSignIn();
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

  // The panel's Hide button goes with it, so focus goes to the entry that brings it back.
  const hide = () => {
    closeGuide();
    focusGuideEntry();
  };

  const matchChosen = async () => {
    const { chosenRow, whole } = progress;
    if (!chosenRow || !whole) return;
    chooseGuidePlaylist(chosenRow.id);
    const request = matchRequest({ whole: false, playlists: [chosenRow] }, whole);
    const started = await startPlaylistMatch({
      push,
      dismissKey,
      selection: request.selection,
      again: request.again,
      label: request.label,
      // "Review N" when it ends away from Clean, and its review by itself when it ends there.
      openReview: () => navigate("/clean", { state: cleanReviewState(chosenRow.id, chosenRow.name) }),
    });
    // Clean shows the run; the guide ticks when it ends.
    if (started) navigate("/clean", { state: cleanPlaylistsState() });
  };

  /** Clean's Match › Playlists, to tick and match. */
  const openPlaylists = () => navigate("/clean", { state: cleanPlaylistsState() });
  /** The chosen playlist's review, where Next to check and Sync to files are; the list when none is chosen. */
  const reviewState = () =>
    progress.chosen ? cleanReviewState(progress.chosen.id, progress.chosen.name) : cleanPlaylistsState();
  const openReview = () => navigate("/clean", { state: reviewState() });
  const showMeStep = (id: GuideStepId) => showMe(id, id === "match" ? cleanPlaylistsState() : id === "check" || id === "sync" ? reviewState() : undefined);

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
      signedIn={signedIn}
      onHide={hide}
      onSkip={skipGuideStep}
      onSkipAll={() => {
        // With a library the guide is finished, and the panel goes with it; without one it is only put away.
        if (hasLibrary) skipAllGuideSteps();
        hide();
      }}
      onImport={(path) => navigate("/library", { state: libraryImportState(path) })}
      onSignIn={signIn}
      onChoosePlaylist={chooseGuidePlaylist}
      onMatch={() => void matchChosen()}
      onOpenClean={openPlaylists}
      onOpenReview={openReview}
      onOpenExport={() => navigate("/library", { state: libraryExportState() })}
      onSeen={markSeenInRekordbox}
      onShowMe={showMeStep}
      onTry={(id) => navigate(TRY_PATHS[id])}
    />
  );
}
