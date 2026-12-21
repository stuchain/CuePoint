/**
 * "Sync N tracks to your files" (G4 step 4, DEC-262, mockup option S1).
 *
 * The one control in the app that writes outside CuePoint's database. It still
 * follows DEC-070's order, but the preview no longer waits for a button: on opening
 * it reads the files once, with every field on, and that one preview carries the
 * count for every row. A tick, the Keep choice and the key style then change those
 * counts at once with no call; only the footer total, a count of files that holds
 * whichever rows are ticked, is asked of the engine (debounced).
 *
 * A preview or a save large enough to be a job is followed like every job: it shows
 * "Loading 412 of 1,200 files…" and waits for its answer. After a save the window
 * offers Undo this sync, which undoes every value, and Done.
 *
 * **The Sync variant** is the same window for a playlist's ticked tracks (the Review tab): its
 * own title, the rows BPM, Genre, Label, Year, Key and Comment (no artwork), its own remembered choices,
 * "See every change" and "Sync N tracks". The choice of fields lives only here. Its Comment row
 * writes the text the person types (default "ok") into the file's comment tag; the preview is made
 * with that text, so changing it reads the files again after a short pause.
 */
import { useEffect, useMemo, useRef, useState } from "react";

import type {
  BatchSelection,
  EngineJobSummary,
  TagRestoreResult,
  TagWritePreview,
  TagWriteResult,
} from "../../api/cuepointBridge.types";
import { bridgeErrorFields } from "../../api/bridgeError";
import { announceLibraryChange } from "../../api/libraryChanges";
import { NEEDS_DESKTOP, userMessage } from "../../api/userMessage";
import { reportUnexpected } from "../../reporting/reporting";
import { jobResult } from "./jobResult";
import { RELOAD_TAG_REMINDER, restoreHeadline, writeHeadline } from "./tagWriting";
import { NO_VALUE } from "../../words";
import { formatCount, plural } from "../../format/counts";
import { BACK, RETRY, SYNC } from "../../format/words";
import { Button } from "../Button";
import { Loading } from "../Loading";
import { Modal } from "../Modal";
import { Notice } from "../Notice";
import "../table/DataTable.css";
import { Select } from "../Select";
import { TextField } from "../TextField";
import {
  ALL_WAV,
  ALREADY_HOLD,
  KEEP_LABEL,
  KEY_STYLES,
  MAX_COMMENT_LENGTH,
  SAVE_FIELDS,
  SYNC_FIELDS,
  changeRows,
  cleanComment,
  commentText,
  fieldCount,
  fileWords,
  loadSaveChoices,
  noneTicked,
  nothingLine,
  previewOptions,
  rememberSaveChoices,
  saveState,
  saveTitle,
  syncButton,
  tagOptionsFor,
  uncheckedLine,
  type KeyStyle,
  type SaveChoices,
  type SaveFieldId,
  type SaveVariant,
} from "./saveChoices";
import "./SaveToFilesDialog.css";

/** How long a change waits for the next before the footer total is asked for. */
const COUNT_DELAY_MS = 150;
/**
 * How long a typed comment waits for the next letter before the files are read again: the
 * preview holds the comment it was made with, so a new text needs a new preview.
 */
const COMMENT_DELAY_MS = 600;
/** The engine's code for a preview it no longer holds: a preview is used once. */
const PREVIEW_GONE = "TAG_WRITE_PREVIEW_NOT_FOUND";
/** How often a job's progress is read when the bridge has no subscription. */
const PROGRESS_POLL_MS = 400;

interface SaveToFilesDialogProps {
  open: boolean;
  selection: BatchSelection | null;
  /** The tracks the selection holds, for the title. */
  count: number;
  /** The save window of the Library, or the Sync window of a playlist's review. */
  variant?: SaveVariant;
  /** The window's title; the save window's own says how many tracks. */
  title?: string;
  /** "changes" opens on the list of what would change. */
  initialView?: "choices" | "changes";
  onClose: () => void;
  /** Called after a save or a restore touched files. */
  onChanged?: () => void;
  /**
   * The opener is still reading which tracks to sync (M277): the window is already open, and says
   * "Loading <what>…" in its body until the selection comes. Nothing is read from the files yet.
   */
  loadingWhat?: string;
  /** The opener found nothing to sync, or could not read what to: said in the body, with Close. */
  unavailable?: { text: string; tone: "info" | "danger" };
  /**
   * Sync only: the tracks of the selection that are ticked but still To check. The window says so
   * and offers to leave them out (the selection it reads and syncs then shrinks).
   */
  unchecked?: readonly number[];
}

type Phase = "reading" | "failed" | "ready" | "saving" | "saved" | "restoring" | "restored";

/** A running job's progress, from its events or, with no subscription, by asking. */
function useJobProgress(jobId: string | null): { done: number; total: number } | null {
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  useEffect(() => {
    setProgress(null);
    if (!jobId) return;
    const bridge = window.cuepoint;
    const take = (status: Partial<EngineJobSummary> | null | undefined) => {
      const known = status?.progress;
      if (known && typeof known.total_tracks === "number" && known.total_tracks > 0) {
        setProgress({ done: known.completed_tracks ?? 0, total: known.total_tracks });
      }
    };
    let stop: (() => void) | undefined;
    let timer: number | undefined;
    const poll = () => {
      const read = bridge?.getJob;
      if (read && timer === undefined) {
        timer = window.setInterval(() => void read(jobId).then(take, () => undefined), PROGRESS_POLL_MS);
      }
    };
    if (bridge?.subscribeJobEvents) {
      stop = bridge.subscribeJobEvents(jobId, (event) => {
        take(event as Partial<EngineJobSummary>);
        // A frame with no state is the engine ending the stream (it stops after 5 minutes): carry on by asking (J4).
        if ((event as Partial<EngineJobSummary>).state == null) poll();
      });
    } else {
      poll();
    }
    return () => {
      stop?.();
      if (timer !== undefined) window.clearInterval(timer);
    };
  }, [jobId]);
  return progress;
}

/** The job's words and the one progress bar (C148). */
function JobProgress({ words, progress }: { words: string; progress: { done: number; total: number } }) {
  return (
    <div className="save-dialog__progress" role="status">
      <progress className="cp-progress" value={progress.done} max={Math.max(1, progress.total)} aria-label={words} />
      <span className="save-dialog__note">{words}</span>
    </div>
  );
}

/** The selection without some tracks; one that does not name tracks is returned as it is. */
function withoutIds(selection: BatchSelection | null, ids: readonly number[]): BatchSelection | null {
  if (!selection?.track_ids || ids.length === 0) return selection;
  const drop = new Set(ids);
  return { ...selection, track_ids: selection.track_ids.filter((id) => !drop.has(id)) };
}

/** "Then in Rekordbox:" and "Reload Tag" in bold, in the words of the reminder after a sync. */
function ReloadTagLine() {
  return (
    <>
      {RELOAD_TAG_REMINDER.split(/(Then in Rekordbox:|Reload Tag)/).map((part, index) =>
        index % 2 === 1 ? <strong key={index}>{part}</strong> : part,
      )}
    </>
  );
}

/** A sentence of `nothingLine`: its bold lead, then its parts, the box's name in italics. */
function NothingText({ line }: { line: ReturnType<typeof nothingLine> }) {
  return (
    <p>
      <strong>{line.lead}</strong>{" "}
      {line.body.map((part, index) => (typeof part === "string" ? part : <em key={index}>{part.em}</em>))}
    </p>
  );
}

export function SaveToFilesDialog({
  open,
  selection,
  count,
  variant = "save",
  title,
  initialView = "choices",
  onClose,
  onChanged,
  loadingWhat,
  unavailable,
  unchecked,
}: SaveToFilesDialogProps) {
  /** The opener has not handed over a selection yet: one window from the start (M277). */
  const held = loadingWhat !== undefined || unavailable !== undefined;
  const [choices, setChoices] = useState<SaveChoices>(() => loadSaveChoices(variant));
  const [phase, setPhase] = useState<Phase>("reading");
  const [view, setView] = useState<"choices" | "changes">(initialView);
  const [preview, setPreview] = useState<TagWritePreview | null>(null);
  /** Files a save would change for the ticked rows; null until the engine has counted. */
  const [total, setTotal] = useState<number | null>(null);
  const [written, setWritten] = useState<TagWriteResult | null>(null);
  const [restored, setRestored] = useState<TagRestoreResult | null>(null);
  /** The footer total could not be counted; Try again counts it again. */
  const [countError, setCountError] = useState(false);
  const [countTry, setCountTry] = useState(0);
  /** Which reading of the files the preview is from, so a second reading is counted afresh. */
  const [reads, setReads] = useState(0);
  const [problem, setProblem] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  /** The save this window started, kept even when it did not finish. */
  const [writeJobId, setWriteJobId] = useState<string | null>(null);
  const alive = useRef(true);
  const previewRun = useRef(0);
  /** The comment text the preview in hand (or on its way) was made with. */
  const readText = useRef(commentText(loadSaveChoices(variant)));
  /** The unchecked tracks the person chose to leave out of this sync. */
  const [leftOut, setLeftOut] = useState<readonly number[]>([]);
  /** The files a Save that kept nothing back would change, with the options and preview it was asked for. */
  const [replaced, setReplaced] = useState<{ key: string; files: number } | null>(null);
  const given = useMemo(() => withoutIds(selection, leftOut), [selection, leftOut]);
  const selectionRef = useRef(given);
  selectionRef.current = given;
  const progress = useJobProgress(jobId);
  const rootRef = useRef<HTMLDivElement>(null);
  const headlineRef = useRef<HTMLParagraphElement>(null);
  const restoredRef = useRef<HTMLParagraphElement>(null);
  const cameFromList = useRef(false);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const readFiles = async (forChoices: SaveChoices) => {
    // Sync previews what the files would become with the match's values laid over, in memory:
    // it writes nothing, not even to CuePoint's own values.
    const bridge = variant === "sync" ? window.cuepoint?.previewSync : window.cuepoint?.previewTagWrite;
    const chosen = selectionRef.current;
    const run = ++previewRun.current;
    readText.current = commentText(forChoices);
    const current = () => alive.current && run === previewRun.current;
    setPhase("reading");
    setPreview(null);
    setTotal(null);
    setCountError(false);
    if (!bridge || !chosen) {
      setProblem(NEEDS_DESKTOP);
      setPhase("failed");
      return;
    }
    try {
      const outcome = await bridge({ selection: chosen, options: previewOptions(forChoices, variant) });
      let answer: TagWritePreview;
      if (outcome.preview) {
        answer = outcome.preview;
      } else {
        const id = outcome.job_id ?? outcome.id;
        if (!id) throw new Error("CuePoint answered with neither a preview nor a task to follow.");
        if (current()) setJobId(id);
        answer = await jobResult<TagWritePreview>(id);
      }
      if (!current()) return;
      setJobId(null);
      if (answer.cancelled) {
        // A preview that stopped early did not read every file, so none of its counts can be used.
        setProblem("The preview was stopped before it read every file.");
        setPhase("failed");
        return;
      }
      setProblem(null);
      setPreview(answer);
      setReads((n) => n + 1);
      setPhase("ready");
    } catch (cause) {
      reportUnexpected(cause);
      if (!current()) return;
      setJobId(null);
      setProblem(userMessage(cause));
      setPhase("failed");
    }
  };

  useEffect(() => {
    if (!open || held) {
      previewRun.current += 1;
      return;
    }
    const remembered = loadSaveChoices(variant);
    // A new opening starts from the whole selection, so the first reading must not see a left-out set.
    selectionRef.current = selection;
    setLeftOut([]);
    setChoices(remembered);
    setView(initialView);
    setWritten(null);
    setRestored(null);
    setProblem(null);
    setJobId(null);
    setWriteJobId(null);
    void readFiles(remembered);
    // Opening (or the opener handing over its selection) is the only thing that reads the files
    // again; what is chosen after does not.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, held]);

  // The footer total: a count of files, which no row's count can give, so it is asked of the
  // engine a moment after the last change.
  const ticked = useMemo(() => JSON.stringify(tagOptionsFor(choices)), [choices]);
  useEffect(() => {
    if (phase !== "ready" || !preview) return;
    setTotal(null);
    setCountError(false);
    if (noneTicked(choices)) return;
    const ask = window.cuepoint?.countTagPreview;
    if (!ask) {
      setTotal(preview.files);
      return;
    }
    let stale = false;
    const timer = window.setTimeout(() => {
      ask({ preview_id: preview.preview_id, options: tagOptionsFor(choices) }).then(
        (answer) => {
          if (!stale) setTotal(answer.files);
        },
        (cause) => {
          reportUnexpected(cause);
          if (stale) return;
          if (bridgeErrorFields(cause).code === PREVIEW_GONE) {
            void readFiles(choices);
            return;
          }
          setProblem(userMessage(cause));
          setCountError(true);
        },
      );
    }, COUNT_DELAY_MS);
    return () => {
      stale = true;
      window.clearTimeout(timer);
    };
    // `ticked` stands for the options in `choices` that the count depends on.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase, preview, ticked, countTry, reads]);

  // A ticked Comment row with a text the preview was not made with: read the files again once the
  // typing pauses. The rows stay on screen (so the field keeps its focus), their counts show "…" and
  // Sync waits.
  const wanted = commentText(choices);
  const commentStale =
    open && variant === "sync" && choices.fields.comment && wanted !== readText.current;
  useEffect(() => {
    if (!commentStale) return;
    if (phase === "ready") {
      setPhase("reading");
      setPreview(null);
      setTotal(null);
    }
    const timer = window.setTimeout(() => void readFiles(choices), COMMENT_DELAY_MS);
    return () => window.clearTimeout(timer);
    // Only the text asked for starts a new reading; `choices` is read as it is when the timer fires.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [commentStale, wanted]);

  const change = (patch: Partial<SaveChoices>) => {
    const next = { ...choices, ...patch };
    setChoices(next);
    setProblem(null);
  };
  const tick = (id: SaveFieldId, on: boolean) => change({ fields: { ...choices.fields, [id]: on } });

  const state = preview
    ? saveState({ choices, preview, total, count, variant })
    : { label: syncButton(null), enabled: false, reason: null };

  // What was ticked but never checked, among the tracks this sync still holds.
  const heldIds = given?.track_ids;
  const stillUnchecked = useMemo(() => {
    if (variant !== "sync" || !unchecked || !heldIds) return [];
    const held = new Set(heldIds);
    return unchecked.filter((id) => held.has(id));
  }, [variant, unchecked, heldIds]);
  // The tracks the sync holds now: the selection's own length once some are left out.
  const trackCount = leftOut.length > 0 && given?.track_ids ? given.track_ids.length : count;

  const leaveOut = () => {
    const next = [...leftOut, ...stillUnchecked];
    selectionRef.current = withoutIds(selection, next);
    setLeftOut(next);
    setProblem(null);
    // The button goes with the notice; keep focus inside the window, on the first row's tick.
    rootRef.current?.querySelector<HTMLInputElement>('.save-dialog__rows input[type="checkbox"]')?.focus();
    void readFiles(choices);
  };

  // When nothing would change with the keep box on, ask what it would be with it off, so the notice
  // can say what unticking it does. Same ticks, same preview; only the keep choice differs.
  const nothingHere = phase === "ready" && !!preview && state.reason === ALREADY_HOLD;
  const askReplace = nothingHere && choices.keep_existing;
  const replaceOptions = useMemo(() => JSON.stringify({ ...tagOptionsFor(choices), keep_existing: false }), [choices]);
  const replaceKey = preview ? `${preview.preview_id}|${replaceOptions}` : null;
  useEffect(() => {
    const ask = window.cuepoint?.countTagPreview;
    if (!askReplace || !preview || !ask || !replaceKey) return;
    let stale = false;
    const timer = window.setTimeout(() => {
      ask({ preview_id: preview.preview_id, options: JSON.parse(replaceOptions) }).then(
        (answer) => {
          if (!stale) setReplaced({ key: replaceKey, files: answer.files });
        },
        (cause) => {
          // The advice is a nicety: without the count the notice gives its first sentence only.
          reportUnexpected(cause);
        },
      );
    }, COUNT_DELAY_MS);
    return () => {
      stale = true;
      window.clearTimeout(timer);
    };
  }, [askReplace, preview, replaceKey, replaceOptions]);
  // A count belongs to the options and preview it was asked for: any other is unknown.
  const replaceCount = replaced && replaced.key === replaceKey ? replaced.files : null;

  const runSave = async () => {
    // Sync is one job: the files, then the decisions and the values each file got.
    const bridge = variant === "sync" ? window.cuepoint?.startSync : window.cuepoint?.startTagWrite;
    if (!bridge || !preview || !state.enabled) return;
    setProblem(null);
    rememberSaveChoices(choices, variant);
    setPhase("saving");
    let started: string | null = null;
    try {
      started = (await bridge({ preview_id: preview.preview_id, options: tagOptionsFor(choices) })).job_id;
      setJobId(started);
      setWriteJobId(started);
      const result = await jobResult<TagWriteResult>(started);
      if (!alive.current) return;
      setWritten(result);
      setPhase("saved");
    } catch (cause) {
      reportUnexpected(cause);
      if (!alive.current) return;
      setProblem(userMessage(cause));
      // A save that started and then failed may have written files, so it is offered for
      // restoring. One refused before it started wrote nothing. When the refusal is that the
      // engine no longer holds the preview (it uses one once), a fresh one is read; any other
      // refusal leaves the preview as it was, to try again.
      if (started) {
        setPhase("saved");
      } else if (bridgeErrorFields(cause).code === PREVIEW_GONE) {
        void readFiles(choices);
      } else {
        setPhase("ready");
      }
    } finally {
      if (alive.current) setJobId(null);
      if (started) {
        onChanged?.();
        announceLibraryChange();
      }
    }
  };

  const runRestore = async () => {
    const bridge = window.cuepoint?.startTagRestore;
    if (!bridge || !writeJobId) return;
    setProblem(null);
    setPhase("restoring");
    try {
      const started = await bridge({ job_id: writeJobId });
      setJobId(started.job_id);
      const result = await jobResult<TagRestoreResult>(started.job_id);
      if (!alive.current) return;
      setRestored(result);
      setPhase("restored");
    } catch (cause) {
      reportUnexpected(cause);
      if (!alive.current) return;
      setProblem(userMessage(cause));
      setPhase("saved");
    } finally {
      if (alive.current) setJobId(null);
      onChanged?.();
      announceLibraryChange();
    }
  };

  const requestClose = () => {
    // Closing while a job-sized preview is still reading stops that job, then closes.
    if (phase === "reading" && jobId) void window.cuepoint?.cancelJob(jobId).catch(() => undefined);
    onClose();
  };

  const stop = () => {
    if (jobId) void window.cuepoint?.cancelJob(jobId).catch(() => undefined);
  };

  const finished = phase === "saved" || phase === "restoring" || phase === "restored";
  const busy = phase === "saving" || phase === "restoring";
  const reading = phase === "reading";
  const choosing = reading || phase === "ready" || phase === "failed";
  /** The list of changes is shown while reading or once ready; a failed read goes back to the rows. */
  const list = view === "changes" && (reading || phase === "ready");

  /** A button of the Modal footer, which this dialog does not draw itself. */
  const footerButton = (selector: string) =>
    rootRef.current?.closest(".cp-modal")?.querySelector<HTMLButtonElement>(selector) ?? null;
  const footerButtons = () =>
    Array.from(rootRef.current?.closest(".cp-modal")?.querySelectorAll<HTMLButtonElement>(".cp-modal__footer .cp-btn") ?? []);

  // Focus follows the view: Back on entering the list, See changes on leaving it, and the result
  // once a save or a restore has answered.
  useEffect(() => {
    if (!open) return;
    if (list) {
      cameFromList.current = true;
      footerButtons().find((button) => button.textContent === BACK)?.focus();
    } else if (cameFromList.current) {
      cameFromList.current = false;
      footerButton(".cp-modal__extra")?.focus();
    }
  }, [open, list]);
  useEffect(() => {
    const target = phase === "saved" ? headlineRef.current : phase === "restored" ? restoredRef.current : null;
    if (phase !== "saved" && phase !== "restored") return;
    (target ?? footerButton(".cp-modal__footer .cp-btn:last-child"))?.focus();
  }, [phase]);
  const rows = useMemo(() => (preview ? changeRows(preview, choices) : []), [preview, choices]);
  const sampled = preview ? preview.changes.length < preview.files : false;
  const more = preview && sampled ? Math.max(0, (total ?? preview.files) - rows.length) : 0;

  // Before the selection: the same window, saying what it waits for, or why there is nothing to do.
  if (held) {
    return (
      <Modal
        open={open}
        title={title ?? saveTitle(count)}
        onClose={onClose}
        size="large"
        closeLabel={loadingWhat !== undefined ? "Cancel" : "Close"}
      >
        <div className="save-dialog">
          {loadingWhat !== undefined ? (
            <>
              <Loading what={loadingWhat} />
              <p className="cp-modal__lead">Nothing is written to your files.</p>
            </>
          ) : unavailable?.tone === "danger" ? (
            <Notice kind="danger">{unavailable.text}</Notice>
          ) : (
            <p role="status">{unavailable?.text}</p>
          )}
        </div>
      </Modal>
    );
  }

  return (
    <Modal
      open={open}
      title={title ?? saveTitle(trackCount)}
      onClose={requestClose}
      size="large"
      closeDisabled={busy}
      closeReason={jobId ? "Press Stop first" : "Wait until it finishes"}
      // Why the button is greyed: one line above the footer. That WAV files are skipped is about the
      // files, not the button, so it is a Notice in the body instead (item 10, as C131 for Export).
      reason={
        phase === "ready" && state.reason && state.reason !== ALL_WAV && !(state.reason === ALREADY_HOLD && !list)
          ? state.reason
          : undefined
      }
      extraAction={
        !finished && phase === "ready" && !list
          ? { label: variant === "sync" ? "See every change" : "See changes", onClick: () => setView("changes") }
          : undefined
      }
      // A step back to the choices is the Modal's own, between Cancel and the main button (M278).
      backAction={list ? { label: BACK, onClick: () => setView("choices") } : undefined}
      secondaryAction={
        finished
          ? undefined
          : (reading || phase === "saving") && jobId
            ? { label: "Stop", onClick: stop }
            : { label: "Cancel", onClick: requestClose }
      }
      primaryAction={
        finished
          ? { label: "Done", onClick: onClose, disabled: phase === "restoring" }
          : phase === "failed" || countError
            ? {
                label: RETRY,
                onClick: () => {
                  if (phase === "failed") {
                    void readFiles(choices);
                  } else {
                    setProblem(null);
                    setCountTry((n) => n + 1);
                  }
                },
              }
            : {
                label: state.label,
                onClick: () => void runSave(),
                loading: phase === "saving",
                disabled: phase !== "ready" || !state.enabled,
                variant: "write",
              }
      }
    >
      <div ref={rootRef} className="save-dialog">
        {choosing && !list && (
          <>
            <p className="cp-modal__lead">
              <span>
                Writes the ticked values into these tracks' music files. The old values are kept, so you can
                undo it from Activity.
              </span>
              <br />
              <span>
                <ReloadTagLine />
              </span>
            </p>
            <ul className="save-dialog__rows">
              {(variant === "sync" ? SYNC_FIELDS : SAVE_FIELDS).map(({ id, label }) => (
                <li key={id} className="save-dialog__row" data-ticked={choices.fields[id]}>
                  <label className="save-dialog__tick cp-check">
                    <input
                      type="checkbox"
                      aria-describedby={`save-count-${id}`}
                      checked={choices.fields[id]}
                      onChange={(event) => tick(id, event.target.checked)}
                    />
                    <span>{label}</span>
                  </label>
                  {id === "key" && (
                    <Select
                      label="Key notation"
                      disabled={!choices.fields.key}
                      className="save-dialog__style"
                      value={choices.key_format}
                      options={KEY_STYLES.map(({ value, label: example }) => ({ value, label: example }))}
                      onChange={(event) => change({ key_format: event.target.value as KeyStyle })}
                    />
                  )}
                  {id === "comment" && (
                    <TextField
                      label="Comment text"
                      width="full"
                      className="save-dialog__comment"
                      value={choices.comment_text}
                      maxLength={MAX_COMMENT_LENGTH}
                      disabled={!choices.fields.comment}
                      // Enter here is a line's end, not "sync": the Modal's Enter would write the files.
                      onKeyDown={(event) => {
                        if (event.key === "Enter") event.preventDefault();
                      }}
                      onChange={(event) => change({ comment_text: cleanComment(event.target.value) })}
                    />
                  )}
                  <span id={`save-count-${id}`} className="save-dialog__count cp-data">
                    {preview ? fileWords(fieldCount(id, choices, preview.field_choices)) : "…"}
                  </span>
                </li>
              ))}
            </ul>
            <label className="save-dialog__tick save-dialog__keep cp-check">
              <input
                type="checkbox"
                checked={choices.keep_existing}
                onChange={(event) => change({ keep_existing: event.target.checked })}
              />
              <span>{KEEP_LABEL}</span>
            </label>
            {phase === "ready" && state.reason === ALL_WAV && <Notice kind="info">{ALL_WAV}</Notice>}
            {nothingHere && (
              <Notice kind="warning">
                <NothingText
                  line={nothingLine({
                    fields: (variant === "sync" ? SYNC_FIELDS : SAVE_FIELDS)
                      .map(({ id }) => id as SaveFieldId)
                      .filter((id) => id !== "artwork" && choices.fields[id]),
                    variant,
                    keepExisting: choices.keep_existing,
                    replaceCount,
                  })}
                />
              </Notice>
            )}
            {stillUnchecked.length > 0 && (phase === "ready" || reading) && (
              <Notice
                kind="warning"
                action={
                  phase === "ready" && stillUnchecked.length < (heldIds?.length ?? 0) ? (
                    <Button variant="secondary" onClick={leaveOut}>
                      Leave them out
                    </Button>
                  ) : undefined
                }
              >
                <strong>{uncheckedLine(stillUnchecked.length).lead}</strong>{" "}
                {uncheckedLine(stillUnchecked.length).rest}
              </Notice>
            )}
            {variant === "sync" && leftOut.length > 0 && (
              <p role="status" className="save-dialog__note">
                Left out {plural(leftOut.length, "track")} you have not checked.
              </p>
            )}
          </>
        )}

        {list && (
          <>
            {preview && rows.length > 0 && (
              <table className="cp-data-table">
                <thead>
                  <tr>
                    <th scope="col">Track</th>
                    <th scope="col">What changes</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <tr key={row.id}>
                      <td title={row.file}>{row.file}</td>
                      <td className="save-dialog__what-cell">
                        {row.what.map((entry, index) => (
                          <span key={entry.name} className="save-dialog__what">
                            {index > 0 && " · "}
                            <span className="save-dialog__field">{entry.name}</span>
                            {": "}
                            {entry.from === null ? (
                              entry.name === "Artwork" ? null : (
                                <>
                                  <span>{NO_VALUE}</span>
                                  {" → "}
                                </>
                              )
                            ) : (
                              <>
                                <s>{entry.from}</s>
                                {" → "}
                              </>
                            )}
                            <span>{entry.to}</span>
                          </span>
                        ))}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {preview && rows.length === 0 && (
              <p className="save-dialog__note">Nothing to show for the values ticked.</p>
            )}
            {more > 0 && <p className="save-dialog__note">+{formatCount(more)} more</p>}
          </>
        )}

        {reading &&
          (progress ? (
            <JobProgress words={`Loading ${formatCount(progress.done)} of ${formatCount(progress.total)} files…`} progress={progress} />
          ) : (
            <Loading what="files" />
          ))}

        {phase === "saving" && (
          <>
            {progress ? (
              <JobProgress
                words={`Syncing ${formatCount(progress.done)} of ${formatCount(progress.total)} files…`}
                progress={progress}
              />
            ) : (
              <p className="save-dialog__note" role="status">
                {SYNC.running}… each value is recorded before its file is touched.
              </p>
            )}
          </>
        )}

        {writeJobId && finished && (
          <section className="save-dialog__answer" aria-label="Synced">
            <p ref={headlineRef} tabIndex={-1} className="save-dialog__headline" role="status">
              {written
                ? writeHeadline(written)
                : "The sync did not finish. Some files may have been changed; undoing the sync sets them back as they were."}
            </p>
            {written && written.problems.length > 0 && (
              <ul className="save-dialog__lines">
                {written.problems.slice(0, 10).map((entry, index) => (
                  <li key={`${entry.file_path}-${index}`}>
                    {entry.file_path.split(/[\\/]/).pop()}: {entry.message}
                  </li>
                ))}
                {written.problems.length > 10 ? (
                  <li>and {formatCount(written.problems.length - 10)} more (see Activity)</li>
                ) : null}
              </ul>
            )}
            <p className="save-dialog__note">{RELOAD_TAG_REMINDER}</p>
            {phase !== "restored" && (
              <div className="save-dialog__restore">
                {/* Undo writes the files back, so it is a write button (M271). */}
                <Button variant="write" loading={phase === "restoring"} onClick={() => void runRestore()}>
                  Undo this sync
                </Button>
                <span className="save-dialog__note">
                  {variant === "sync"
                    ? "Puts the files back and takes back the matches and values this sync recorded. It is also offered in Activity."
                    : "Undoes every value this sync replaced. It is also offered in Activity."}
                </span>
              </div>
            )}
          </section>
        )}

        {restored && phase === "restored" && (
          <p ref={restoredRef} tabIndex={-1} className="save-dialog__headline" role="status">
            {restoreHeadline(restored)}
          </p>
        )}

        {problem && <Notice kind="danger">{problem}</Notice>}
      </div>
    </Modal>
  );
}
