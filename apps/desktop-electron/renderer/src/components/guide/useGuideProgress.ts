/**
 * What the guide ticks from, read from the app (the hook behind the panel and the sidebar entry).
 *
 * Existing reads only: the library's track count and the Beatport sign-in (`useFirstRunProgress`),
 * and Clean's per-playlist counts (`getCleanPlaylists`), which say for each playlist how many
 * tracks it holds and how many are not looked up yet, matched, or waiting to be checked. A
 * finished Sync to files is seen as the job ends and remembered in the guide's own storage,
 * because the renderer cannot ask later.
 */
import { useEffect, useMemo } from "react";

import type { CleanPlaylistCounts, CleanPlaylistStatus } from "../../api/cuepointBridge.types";
import { CLEAN_PLAYLISTS, useSharedRead } from "../../api/sharedReads";
import { onJobFinished } from "../../api/jobsStore";
import { reportUnexpected } from "../../reporting/reporting";
import { useFirstRunProgress } from "../useFirstRunProgress";
import { EMPTY_GUIDE, type GuideData } from "./guideData";
import { finishGuide, recordGuideSync, useGuideData } from "./guideState";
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

/** The job type a Sync to files runs as (the file write, like Save to files). */
const FILE_WRITE_JOB = "tag_write";

/**
 * Watches for a Sync to files that wrote files, and remembers it. A job that ends before the poll
 * saw it running reports no type, so its result is looked at for the shape of a file write too.
 */
function useSyncWatcher(enabled: boolean): void {
  useEffect(() => {
    if (!enabled) return;
    return onJobFinished(({ id, type }) => {
      if (type !== FILE_WRITE_JOB && type !== "") return;
      const results = window.cuepoint?.getJobResults;
      if (!results) return;
      void results(id)
        .then((payload) => {
          const result = payload.result as { written?: unknown; preview_id?: unknown } | null | undefined;
          if (!result || typeof result.preview_id !== "string" || typeof result.written !== "number") return;
          recordGuideSync(result.written);
        })
        .catch((cause: unknown) => reportUnexpected(cause));
    });
  }, [enabled]);
}

export function useGuideProgress(): GuideProgress {
  const data = useGuideData();
  const progress = useFirstRunProgress();
  const read = useSharedRead(CLEAN_PLAYLISTS);
  useSyncWatcher(!data.done);

  const rows = read.value?.playlists;
  const model = useMemo(() => {
    const playlists: PlaylistCandidate[] = (rows ?? []).map((row) => ({
      id: row.id,
      name: row.name,
      trackCount: row.track_count,
      withoutKey: row.not_matched,
    }));
    const found = (row: NonNullable<typeof rows>[number]) => row.accepted + row.waiting + row.rejected;
    // The chosen one, else the playlist the person matched first, else the suggestion.
    const stored = (rows ?? []).find((row) => row.id === data.playlist);
    const first = stored ?? (rows ?? []).find((row) => found(row) > 0);
    const suggested = suggestPlaylist(playlists);
    const chosenId = first?.id ?? suggested?.id ?? null;
    const chosenRow = (rows ?? []).find((row) => row.id === chosenId) ?? null;
    return {
      playlists,
      chosen: playlists.find((playlist) => playlist.id === chosenId) ?? null,
      chosenRow,
      matched: chosenRow ? found(chosenRow) : null,
      toCheck: chosenRow ? chosenRow.waiting : null,
      chosenId,
    };
  }, [rows, data.playlist]);

  const state: GuideState = {
    trackCount: progress.trackCount,
    signedIn: progress.signedIn,
    chosenPlaylist: model.chosenId,
    matchedInChosen: model.matched,
    toCheckInChosen: model.toCheck,
    syncedFiles: data.synced,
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
