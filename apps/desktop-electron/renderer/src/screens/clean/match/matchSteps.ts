/**
 * The Match area's step bar (F2 B): four steps, and where the person is in them.
 *
 * Pick playlists, Match, Check, Sync and Reload Tag. Past matches is not a step, so nothing is
 * current there. Pure: the area draws what this says (`MatchStepBar.tsx`).
 */
import type { MatchView } from "./matchTab";

export type StepState = "done" | "current" | "todo";
export type StepId = "pick" | "match" | "check" | "sync";

export interface MatchStep {
  id: StepId;
  label: string;
  state: StepState;
}

export const STEP_LABELS: Readonly<Record<StepId, string>> = {
  pick: "Pick playlists",
  match: "Match",
  check: "Check",
  sync: "Sync and Reload Tag",
};

const ORDER: ReadonlyArray<StepId> = ["pick", "match", "check", "sync"];

/** How many steps are done before the current one; null when no step is current (Past matches). */
function currentIndex(view: MatchView, matching: boolean, syncOpen: boolean): number | null {
  if (view === "past") return null;
  if (view === "review") return syncOpen ? 3 : 2;
  return matching ? 1 : 0;
}

export function matchSteps(view: MatchView, matching: boolean, syncOpen: boolean): MatchStep[] {
  const current = currentIndex(view, matching, syncOpen);
  return ORDER.map((id, index) => ({
    id,
    label: STEP_LABELS[id],
    state: current === null ? "todo" : index < current ? "done" : index === current ? "current" : "todo",
  }));
}
