/**
 * Notices a Sync to files that wrote files, and remembers it in the guide's storage (step 5).
 *
 * The renderer only sees a job end, so this is mounted once, by the app shell, for as long as the
 * guide is not finished: the panel and the sidebar entry both read progress, and a watcher in each
 * would write the same sync twice. A job that ends before the poll saw it running reports no type,
 * so its result is looked at for the shape of a file write too.
 */
import { useEffect } from "react";

import { onJobFinished } from "../../api/jobsStore";
import { reportUnexpected } from "../../reporting/reporting";
import { recordGuideSync, useGuideData } from "./guideState";

/** The job type a Sync to files runs as (the file write, like Save to files). */
const FILE_WRITE_JOB = "tag_write";

export function useGuideSyncWatcher(): void {
  const enabled = !useGuideData().done;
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

/** The watcher as a part of the tree, so the shell mounts it in one line. */
export function GuideSyncWatcher(): null {
  useGuideSyncWatcher();
  return null;
}
