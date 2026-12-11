/**
 * The Get started guide's six steps, worked out from what the app knows (pure).
 *
 * Every step ticks from real state rather than from a click, except the last: whether the
 * values show in Rekordbox is something only the person can see. A step is done, the one to do
 * now (the first that is neither done nor skipped), still to do, or skipped. Import can never be
 * skipped: nothing else works without a library.
 */
import { countNoun } from "../../format/counts";

export const GUIDE_STEP_IDS = ["import", "sign-in", "match", "check", "sync", "rekordbox"] as const;
export type GuideStepId = (typeof GUIDE_STEP_IDS)[number];

export type GuideStepStatus = "done" | "now" | "todo" | "skipped";

/** What the steps tick from. A null count is one not read yet. */
export interface GuideState {
  trackCount: number | null;
  signedIn: boolean;
  /** The playlist the guide matches: chosen in it, or the one matched first. */
  chosenPlaylist: number | null;
  /** Its tracks that have a Beatport match (Confirmed, To check or Rejected). */
  matchedInChosen: number | null;
  /** Its tracks waiting for a decision. */
  toCheckInChosen: number | null;
  /** Files the latest finished Sync to files wrote; null before any. */
  syncedFiles: number | null;
  /** Some playlist's tracks are written to the files, as Clean's rows say: a sync made before the guide looked. */
  syncedAny: boolean;
  seenInRekordbox: boolean;
  skipped: ReadonlySet<GuideStepId>;
}

export interface GuideStep {
  id: GuideStepId;
  number: number;
  title: string;
  /** A short qualifier beside the title while the step is to do ("needed to match"). */
  note: string | null;
  status: GuideStepStatus;
  /** What a done step produced ("300 tracks", "22 files"), or null. */
  result: string | null;
  skippable: boolean;
  skipLabel: string | null;
  /** What skipping costs, said under the button. */
  skipNote: string | null;
}

interface StepRule {
  title: string;
  note?: string;
  skipLabel?: string;
  skipNote?: string;
  done: (state: GuideState) => boolean;
  result?: (state: GuideState) => string | null;
}

const RULES: Record<GuideStepId, StepRule> = {
  import: {
    title: "Import your Rekordbox file",
    done: ({ trackCount }) => (trackCount ?? 0) > 0,
    result: ({ trackCount }) => (trackCount ? countNoun(trackCount, "track") : null),
  },
  "sign-in": {
    title: "Sign in to Beatport",
    note: "needed to match",
    skipLabel: "Skip",
    skipNote: "Without it, matching and Discover do not work.",
    done: ({ signedIn }) => signedIn,
  },
  match: {
    title: "Match one playlist",
    skipLabel: "Skip",
    done: ({ matchedInChosen }) => (matchedInChosen ?? 0) > 0,
  },
  check: {
    title: "Check the matches",
    skipLabel: "Skip",
    // A playlist nothing was looked up in has nothing to check, and that is not a checked one.
    done: ({ matchedInChosen, toCheckInChosen }) => (matchedInChosen ?? 0) > 0 && toCheckInChosen === 0,
  },
  sync: {
    title: "Sync into your files",
    skipLabel: "Not now, keep everything in CuePoint",
    done: ({ syncedFiles, syncedAny }) => (syncedFiles ?? 0) > 0 || syncedAny,
    result: ({ syncedFiles }) => (syncedFiles ? countNoun(syncedFiles, "file") : null),
  },
  rekordbox: {
    title: "See it in Rekordbox",
    skipLabel: "Not now",
    done: ({ seenInRekordbox }) => seenInRekordbox,
  },
};

export function buildGuideSteps(state: GuideState): GuideStep[] {
  let nowTaken = false;
  return GUIDE_STEP_IDS.map((id, index) => {
    const rule = RULES[id];
    const skippable = id !== "import";
    const done = rule.done(state);
    const skipped = skippable && state.skipped.has(id);
    let status: GuideStepStatus;
    if (done) status = "done";
    else if (skipped) status = "skipped";
    else if (!nowTaken) {
      status = "now";
      nowTaken = true;
    } else status = "todo";
    return {
      id,
      number: index + 1,
      title: rule.title,
      // Said while the step is still to do, whether it is the one now or comes later; not once done or skipped.
      note: (status === "now" || status === "todo") && rule.note ? rule.note : null,
      status,
      result: done ? (rule.result?.(state) ?? null) : null,
      skippable,
      skipLabel: skippable ? (rule.skipLabel ?? "Skip") : null,
      skipNote: skippable ? (rule.skipNote ?? null) : null,
    };
  });
}

/** The count in "N of 6": steps done or skipped. */
export function guideDoneCount(steps: readonly GuideStep[]): number {
  return steps.filter((step) => step.status === "done" || step.status === "skipped").length;
}

/** All six done or skipped: the guide is finished for good. */
export function isGuideDone(steps: readonly GuideStep[]): boolean {
  return guideDoneCount(steps) === steps.length;
}

/** What "Skip all" marks: every step but Import. */
export function skipAllIds(): GuideStepId[] {
  return GUIDE_STEP_IDS.filter((id) => id !== "import");
}
