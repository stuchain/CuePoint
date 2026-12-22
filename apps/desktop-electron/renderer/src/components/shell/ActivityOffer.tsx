/**
 * What one Activity entry offers: revert a batch, or restore written tags (CLEAN-13),
 * or resume a match CuePoint's closing cut short (CLEAN-14).
 *
 * Both take a second click. Reverting a batch undoes every change it made, and
 * restoring rewrites files, so the entry asks "Revert every change…?" in place
 * rather than acting on the first click. What happened is said in the entry,
 * and anything showing the library is told to read it again.
 *
 * A tag write's entry reads its record first: how many values a restore would
 * put back, and how many of those the engine never saw finish. An unconfirmed
 * write is never shown as done (CLEAN-10).
 *
 * An interrupted match's entry asks the engine whether it can still be resumed:
 * it may have been resumed already, from here or from the Clean page, and an
 * offer that could only fail is not made. Resuming takes one click — it asks
 * Beatport about the tracks the match had not reached, and changes nothing a
 * person decided.
 */
import { Button } from "../Button";
import { useCallback, useEffect, useRef, useState } from "react";

import type {
  ActivityEvent,
  BatchRevertResult,
  TagRestoreResult,
} from "../../api/cuepointBridge.types";
import { announceLibraryChange } from "../../api/libraryChanges";
import { followJob } from "../../screens/library/followJob";
import { jobErrorMessage } from "../../screens/library/libraryFormat";
import { matchStartedLine } from "../../screens/clean/cleanFormat";
import {
  activityOffer,
  restoredLine,
  resumeOfferLine,
  revertedLine,
  writesLine,
} from "./activityActions";
import { jobFailureError } from "../../reporting/expected";
import { reportUnexpected } from "../../reporting/reporting";
import { userMessage } from "../../api/userMessage";

/** A job's answer, once it has ended. */
export async function finishedResult<T>(jobId: string): Promise<T | null> {
  const finished = await followJob(jobId).finished;
  if (finished.state === "failed") throw jobFailureError(jobErrorMessage(finished.error), finished.error);
  const read = window.cuepoint?.getJobResults;
  if (!read) return null;
  const payload = await read(jobId);
  return (payload.result as T | undefined) ?? null;
}

interface Record_ {
  restorable: number;
  unconfirmed: number;
}

interface ActivityOfferProps {
  event: ActivityEvent;
  /** Called after an action changed something, so the feed reads again. */
  onDone: () => void;
}

export function ActivityOffer({ event, onDone }: ActivityOfferProps) {
  const offer = activityOffer(event);
  const bridge = window.cuepoint;
  const [asking, setAsking] = useState(false);
  // Focus follows the question (M464): it moves to Keep when the question replaces the button, and
  // back to the restored button after Keep, so it never drops to the page behind the dialog.
  const keepRef = useRef<HTMLButtonElement>(null);
  const offerRef = useRef<HTMLButtonElement>(null);
  const kept = useRef(false);
  useEffect(() => {
    if (asking) keepRef.current?.focus();
    else if (kept.current) {
      kept.current = false;
      offerRef.current?.focus();
    }
  }, [asking]);
  const keep = () => {
    kept.current = true;
    setAsking(false);
  };
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<string | null>(null);
  const [record, setRecord] = useState<Record_ | null>(null);
  /** A batch this entry reverted: it is not offered again from here. */
  const [reverted, setReverted] = useState(false);
  /** Tracks an interrupted match has left; null once it cannot be resumed. */
  const [remaining, setRemaining] = useState<number | null | undefined>(undefined);

  const jobIds = offer?.kind === "restore-tags" ? offer.jobIds.join(",") : "";
  const canRestore = Boolean(bridge?.getTagWrites && bridge.startTagRestore);

  useEffect(() => {
    if (!jobIds || !canRestore) return;
    let cancelled = false;
    void Promise.all(
      jobIds.split(",").map((jobId) => window.cuepoint!.getTagWrites!({ jobId, limit: 1 })),
    )
      .then((records) => {
        if (cancelled) return;
        setRecord({
          restorable: records.reduce((sum, entry) => sum + entry.restorable, 0),
          unconfirmed: records.reduce((sum, entry) => sum + entry.restorable_unconfirmed, 0),
        });
      })
      .catch(() => {
        if (!cancelled) setRecord(null);
      });
    return () => {
      cancelled = true;
    };
  }, [canRestore, jobIds]);

  const resumeJobId = offer?.kind === "resume-match" ? offer.jobId : "";
  const canResume = Boolean(bridge?.getResumableMatches && bridge.resumeCleanMatch);

  useEffect(() => {
    if (!resumeJobId || !canResume) return;
    let cancelled = false;
    window
      .cuepoint!.getResumableMatches!()
      .then((answer) => {
        if (cancelled) return;
        const waiting = answer.jobs.find((job) => job.job_id === resumeJobId);
        setRemaining(waiting ? waiting.remaining : null);
      })
      .catch(() => {
        if (!cancelled) setRemaining(undefined);
      });
    return () => {
      cancelled = true;
    };
  }, [canResume, resumeJobId]);

  const resume = useCallback(
    async (jobId: string) => {
      const start = window.cuepoint?.resumeCleanMatch;
      if (!start) return;
      setBusy(true);
      try {
        const started = await start({ job_id: jobId });
        setSaid(matchStartedLine(started));
        // Its tracks moved to the new job; this entry has nothing left.
        setRemaining(null);
        onDone();
      } catch (cause) {
        reportUnexpected(cause);
        setSaid(userMessage(cause));
      } finally {
        setBusy(false);
      }
    },
    [onDone],
  );

  const revert = useCallback(
    async (batchId: string) => {
      const start = window.cuepoint?.revertBatch;
      if (!start) return;
      setBusy(true);
      // The question goes away: focus lands on the offer button, which says it is working (A6).
      kept.current = true;
      setAsking(false);
      let begun = false;
      try {
        const outcome = await start({ batch_id: batchId });
        begun = true;
        let result: BatchRevertResult | null = outcome.reverted ?? null;
        const jobId = outcome.job_id ?? outcome.id;
        if (!result && jobId) result = await finishedResult<BatchRevertResult>(jobId);
        setSaid(revertedLine(result));
        setReverted(true);
        announceLibraryChange();
        onDone();
      } catch (cause) {
        reportUnexpected(cause);
        setSaid(userMessage(cause, undefined, { partway: begun }));
      } finally {
        setBusy(false);
      }
    },
    [onDone],
  );

  const restore = useCallback(
    async (ids: readonly string[]) => {
      const start = window.cuepoint?.startTagRestore;
      if (!start) return;
      setBusy(true);
      kept.current = true;
      setAsking(false);
      const results: TagRestoreResult[] = [];
      let begun = false;
      try {
        // One at a time: restores hold the files, and the engine refuses a
        // second beside the first.
        for (const jobId of ids) {
          const started = await start({ job_id: jobId });
          begun = true;
          const result = await finishedResult<TagRestoreResult>(started.job_id);
          if (result) results.push(result);
        }
        setSaid(restoredLine(results));
        setRecord((previous) => (previous ? { restorable: 0, unconfirmed: 0 } : previous));
      } catch (cause) {
        reportUnexpected(cause);
        setSaid(userMessage(cause, undefined, { partway: begun }));
      } finally {
        setBusy(false);
        announceLibraryChange();
        onDone();
      }
    },
    [onDone],
  );

  if (!offer) return null;

  if (offer.kind === "resume-match") {
    if (!canResume || remaining === undefined) return null;
    return (
      <span className="cp-activity__offer" aria-live="polite">
        {!said && <span className="cp-activity__reason">{resumeOfferLine(remaining)}</span>}
        {remaining !== null && (
          <Button
            variant="secondary"
            size="sm"
            className="cp-activity__action"
            softDisabled={busy}
            onClick={() => void resume(offer.jobId)}
          >
            {busy ? "Resuming…" : "Resume"}
          </Button>
        )}
        {said && <span className="cp-activity__said">{said}</span>}
      </span>
    );
  }

  if (offer.kind === "revert-batch") {
    if (!bridge?.revertBatch) return null;
    if (offer.disabledReason) {
      return (
        <span className="cp-activity__offer">
          <Button variant="secondary" size="sm" className="cp-activity__action" disabled>
            Undo all of these
          </Button>
          <span className="cp-activity__reason">{offer.disabledReason}</span>
        </span>
      );
    }
    return (
      <span className="cp-activity__offer" aria-live="polite">
        {reverted ? null : asking ? (
          <>
            <span>Undo every change this batch made?</span>
            {/* Keep, then Undo: the order the dialogs ask in (M271). */}
            <Button ref={keepRef} variant="secondary" size="sm" className="cp-activity__action" onClick={keep}>
              Keep
            </Button>
            <Button
              variant="secondary"
              size="sm"
              className="cp-activity__action"
              onClick={() => void revert(offer.batchId)}
            >
              Undo
            </Button>
          </>
        ) : (
          <Button
            ref={offerRef}
            variant="secondary"
            size="sm"
            className="cp-activity__action"
            softDisabled={busy}
            onClick={() => setAsking(true)}
          >
            {busy ? "Undoing…" : "Undo all of these"}
          </Button>
        )}
        {said && <span className="cp-activity__said">{said}</span>}
      </span>
    );
  }

  if (!canRestore) return null;
  const unfinished = record != null && record.unconfirmed > 0;
  return (
    <span
      className={`cp-activity__offer${unfinished ? " cp-activity__offer--unfinished" : ""}`}
      aria-live="polite"
    >
      {record && <span className="cp-activity__reason">{writesLine(record.restorable, record.unconfirmed)}</span>}
      {record && record.restorable > 0 &&
        (asking ? (
          <>
            <span>Undo these syncs? Every value they replaced goes back.</span>
            <Button ref={keepRef} variant="secondary" size="sm" className="cp-activity__action" onClick={keep}>
              Keep
            </Button>
            {/* Undo puts values back in the files, so it is a write button (M271). */}
            <Button
              variant="write"
              size="sm"
              className="cp-activity__action"
              onClick={() => void restore(offer.jobIds)}
            >
              Undo
            </Button>
          </>
        ) : (
          <Button
            ref={offerRef}
            variant="write"
            size="sm"
            className="cp-activity__action"
            softDisabled={busy}
            onClick={() => setAsking(true)}
          >
            {busy ? "Undoing…" : "Undo"}
          </Button>
        ))}
      {said && <span className="cp-activity__said">{said}</span>}
    </span>
  );
}
