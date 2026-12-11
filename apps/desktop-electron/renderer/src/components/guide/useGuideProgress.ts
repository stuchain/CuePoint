/**
 * What the guide ticks from, read from the app (the hook behind the panel and the sidebar entry).
 *
 * Existing reads only: the library's track count and the Beatport sign-in (`useFirstRunProgress`),
 * and Clean's per-playlist counts (`getCleanPlaylists`), which say for each playlist how many
 * tracks it holds and how many are not looked up yet, matched, or waiting to be checked. A
 * finished Sync to files is remembered in the guide's own storage by `useGuideSyncWatcher`.
 */
import { useEffect, useMemo } from "react";

import type { CleanPlaylistCounts, CleanPlaylistStatus } from "../../api/cuepointBridge.types";
import { CLEAN_PLAYLISTS, useSharedRead } from "../../api/sharedReads";
import { useFirstRunProgress } from "../useFirstRunProgress";
import { EMPTY_GUIDE, type GuideData } from "./guideData";
import { anyPlaylistSynced, matchedIn, pickChosenRow } from "./guideRows";
import { finishGuide, useGuideData } from "./guideState";
import {
  buildGuideSteps,
  guideDoneCount,
  isGuideDone,
  type GuideState,
  type GuideStep,
} from "./guideSteps";
import { suggestPlaylist, type PlaylistCandidate } from "./suggestPlaylist";

export interface GuideProgress {
  steps: GuideStep[];
  doneCount: number;
  data: GuideData;
  /** The playlist step 3 and 4 are about, with its counts; null until there is one to name. */
  chosen: PlaylistCandidate | null;
  /** Every playlist, for "Pick another". */
  playlists: PlaylistCandidate[];
  /** Tracks of the chosen playlist waiting for a decision. */
  toCheck: number | null;
  /** The chosen playlist's row and the whole library's counts, which what Match sends is worked out from. */
  chosenRow: CleanPlaylistStatus | null;
  whole: CleanPlaylistCounts | null;
}

export function useGuideProgress(): GuideProgress {
  const data = useGuideData();
  const progress = useFirstRunProgress();
  const read = useSharedRead(CLEAN_PLAYLISTS);

  const rows = read.value?.playlists;
  const model = useMemo(() => {
    const playlists: PlaylistCandidate[] = (rows ?? []).map((row) => ({
      id: row.id,
      name: row.name,
      trackCount: row.track_count,
      withoutKey: row.not_matched,
    }));
    // The one chosen in the guide, or the playlist matched elsewhere when that has nothing matched, else the suggestion.
    const picked = pickChosenRow(rows ?? [], data.playlist);
    const chosenId = picked?.id ?? suggestPlaylist(playlists)?.id ?? null;
    const chosenRow = (rows ?? []).find((row) => row.id === chosenId) ?? null;
    return {
      playlists,
      chosen: playlists.find((playlist) => playlist.id === chosenId) ?? null,
      chosenRow,
      matched: chosenRow ? matchedIn(chosenRow) : null,
      toCheck: chosenRow ? chosenRow.waiting : null,
      chosenId,
      anySynced: anyPlaylistSynced(rows ?? []),
    };
  }, [rows, data.playlist]);

  const state: GuideState = {
    trackCount: progress.trackCount,
    signedIn: progress.signedIn,
    chosenPlaylist: model.chosenId,
    matchedInChosen: model.matched,
    toCheckInChosen: model.toCheck,
    syncedFiles: data.synced,
    syncedAny: model.anySynced,
    seenInRekordbox: data.seen,
    skipped: new Set(data.skipped),
  };
  const steps = buildGuideSteps(state);
  const finished = isGuideDone(steps);
  useEffect(() => {
    if (finished) finishGuide();
  }, [finished]);

  return {
    steps,
    doneCount: guideDoneCount(steps),
    data: data ?? EMPTY_GUIDE,
    chosen: model.chosen,
    playlists: model.playlists,
    toCheck: model.toCheck,
    chosenRow: model.chosenRow,
    whole: read.value?.whole_library ?? null,
  };
}
