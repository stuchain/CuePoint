/**
 * The Match area's step bar (F2 B, S5 A): where the person is in "pick, match, check, sync".
 *
 * Four steps as an ordered list: a square marker (a tick when done, the number otherwise), the
 * label, and a chevron between them. The step the person is on carries `aria-current="step"`. Pick
 * playlists, Check and Sync and Reload Tag are quiet buttons, as the steps one can go back or on to;
 * Match is only a word. In a review the bar also holds the one dropdown that names what is checked,
 * and at its right end sits the Past matches button.
 *
 * Under it (a second toolbar, drawn by the area) is what is left (S5): `WhatsLeft`.
 */
import { Button } from "../../../components/Button";
import { Hint } from "../../../components/Hint";
import { PixelIcon } from "../../../components/PixelIcon";
import { Select, type SelectOption } from "../../../components/Select";
import type { MatchStep, StepId } from "./matchSteps";

interface MatchStepsProps {
  steps: MatchStep[];
  /** Go to the playlists list. */
  onPick: () => void;
  /** Open the review of what was checked last. */
  onCheck: () => void;
  /** Open the review's Sync window; null when there is nothing to sync (no review, or nothing ticked). */
  onSync: (() => void) | null;
  /** What is checked: the dropdown shows only in a review of a playlist or the whole library. */
  checking?: { value: string; options: SelectOption[]; onChoose: (value: string) => void } | null;
  /** Whether Past matches is showing. */
  pastShown: boolean;
  onPast: () => void;
}

/** Why the last step is greyed. */
const SYNC_NEEDS_TICKS = "Tick tracks in a review to sync";

function Marker({ step, number }: { step: MatchStep; number: number }) {
  return (
    <span className="match-steps__marker" data-state={step.state} aria-hidden="true">
      {step.state === "done" ? <PixelIcon name="clean" size="sm" /> : number}
    </span>
  );
}

export function MatchSteps({ steps, onPick, onCheck, onSync, checking = null, pastShown, onPast }: MatchStepsProps) {
  const act = (id: StepId): (() => void) | null => (id === "pick" ? onPick : id === "check" ? onCheck : id === "sync" ? onSync : null);
  return (
    <>
      <nav className="match-steps" aria-label="Match steps">
        <ol className="match-steps__list">
          {steps.map((step, index) => {
            const action = act(step.id);
            const plain = step.id === "match" || (step.state === "current" && step.id !== "sync");
            return (
              <li
                key={step.id}
                className="match-steps__step"
                data-state={step.state}
                aria-current={step.state === "current" ? "step" : undefined}
              >
                <Marker step={step} number={index + 1} />
                {step.state === "done" && <span className="cp-visually-hidden">Done: </span>}
                {plain ? (
                  <span className="match-steps__label">{step.label}</span>
                ) : (
                  <Hint inline text={step.id === "sync" && !action ? SYNC_NEEDS_TICKS : undefined}>
                    <Button variant="quiet" size="sm" className="match-steps__label" disabled={!action} onClick={action ?? undefined}>
                      {step.label}
                    </Button>
                  </Hint>
                )}
                {index < steps.length - 1 && (
                  <span className="match-steps__sep" aria-hidden="true">
                    <PixelIcon name="chevron-right" size="sm" />
                  </span>
                )}
              </li>
            );
          })}
        </ol>
      </nav>
      {checking && (
        <Select
          label="What is checked"
          hideLabel
          width="short"
          className="match-steps__select"
          value={checking.value}
          options={checking.options}
          onChange={(event) => checking.onChoose(event.target.value)}
        />
      )}
      <Button variant="quiet" className="match-steps__past" aria-pressed={pastShown} onClick={onPast}>
        Past matches
      </Button>
    </>
  );
}
