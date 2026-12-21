/**
 * The Get started panel: the guide's six steps in the right column, in the place of Track details.
 *
 * Presentational: what the steps are, which is the one to do and what is chosen come in as props
 * (`GuideDock` reads them), and what each button does goes out as a callback. The step to do is
 * open with its words, its buttons, its word card, Show me and a quiet Skip; the rest are a line.
 */
import { useId, useState, type DragEvent } from "react";

import { countNoun } from "../../format/counts";
import { SIGN_IN_TO_MATCH_LABEL } from "../../screens/clean/match/matchPlaylists";
import { Button } from "../Button";
import { LinkButton } from "../LinkButton";
import { PixelIcon } from "../PixelIcon";
import { Select } from "../Select";
import type { GuideStep, GuideStepId } from "./guideSteps";
import type { PlaylistCandidate } from "./suggestPlaylist";
import { useGuideWidth } from "./useGuideWidth";
import { wordsForStep } from "./words";
import "./GuidePanel.css";

export type GuideTry = "keys" | "prepare" | "discover";

export interface GuidePanelProps {
  steps: GuideStep[];
  /** Steps done or skipped, for "N of 6". */
  doneCount: number;
  /** The playlist steps 3 to 6 are about; null when there is none to name. */
  chosen: PlaylistCandidate | null;
  playlists: PlaylistCandidate[];
  /** How many of the chosen playlist's tracks wait for a decision. */
  toCheck: number | null;
  /** A match is running now: Match this playlist waits for it. */
  matching: boolean;
  /** Whether Beatport is signed in (null: not known). Signed out, Match this playlist reads "Sign in to match" (G2). */
  signedIn?: boolean | null;
  onHide: () => void;
  onSkip: (id: GuideStepId) => void;
  onSkipAll: () => void;
  /** A file path from a drop, or null to choose one in the file dialog. */
  onImport: (path: string | null) => void;
  onSignIn: () => void;
  /** The sign-in window is opening (G3): the sign-in buttons wait. */
  signInBusy?: boolean;
  /** The sign-in window could not open, in words (G3). */
  signInProblem?: string | null;
  onChoosePlaylist: (id: number) => void;
  onMatch: () => void;
  /** Clean's Match › Playlists. */
  onOpenClean: () => void;
  /** The chosen playlist's review in Clean: where Next to check and Sync to files are. */
  onOpenReview: () => void;
  onOpenExport: () => void;
  onSeen: () => void;
  onShowMe: (id: GuideStepId) => void;
  onTry: (id: GuideTry) => void;
}

const TRY_LINKS: { id: GuideTry; label: string }[] = [
  { id: "keys", label: "Play a track and open the key wheel" },
  { id: "prepare", label: "Plan a Set on Prepare" },
  { id: "discover", label: "Dig for new music on Discover" },
];

const IS_MAC = typeof navigator !== "undefined" && /mac/i.test(navigator.platform);

/** "File › Export Collection in xml format", with the menu's arrow drawn rather than typed. */
function MenuPath({ items }: { items: string[] }) {
  return (
    <>
      {items.map((item, index) => (
        <span key={item}>
          {index > 0 ? (
            <>
              <PixelIcon name="chevron-right" size="sm" className="cp-pixel-icon--text cp-guide__then" />
              <span className="cp-visually-hidden"> then </span>
            </>
          ) : null}
          <strong>{item}</strong>
        </span>
      ))}
    </>
  );
}

function WordCards({ step }: { step: number }) {
  return (
    <>
      {wordsForStep(step).map((word) => (
        <div key={word.term} className="cp-guide__word" role="note" aria-label={`Word: ${word.term}`}>
          <p className="cp-guide__word-term">{word.term}</p>
          <p className="cp-guide__word-def">{word.def}</p>
        </div>
      ))}
    </>
  );
}

function ImportBody({ onImport, onShowMe }: Pick<GuidePanelProps, "onImport" | "onShowMe">) {
  const [system, setSystem] = useState<"windows" | "mac">(IS_MAC ? "mac" : "windows");
  const [problem, setProblem] = useState<string | null>(null);
  const [over, setOver] = useState(false);

  const onDrop = (event: DragEvent<HTMLElement>) => {
    event.preventDefault();
    setOver(false);
    const file = event.dataTransfer?.files?.[0];
    if (!file) return;
    if (!/\.xml$/i.test(file.name)) {
      setProblem("That is not a Rekordbox file. Drop the .xml file Rekordbox saved.");
      return;
    }
    const path = window.cuepoint?.resolveDroppedFilePath?.(file) ?? null;
    if (!path) {
      setProblem("CuePoint could not find where that file is. Choose the file instead.");
      return;
    }
    setProblem(null);
    onImport(path);
  };

  return (
    <>
      <p className="cp-guide__text cp-guide__promise">
        CuePoint never writes to Rekordbox. It changes your music files only when you press Sync to files, and you can undo it.
      </p>
      <p className="cp-guide__text">
        In Rekordbox choose <MenuPath items={["File", "Export Collection in xml format"]} /> and save it to Downloads.
      </p>
      <div className="cp-guide__row" role="group" aria-label="Your system">
        <Button variant="secondary" size="sm" aria-pressed={system === "windows"} onClick={() => setSystem("windows")}>
          Windows
        </Button>
        <Button variant="secondary" size="sm" aria-pressed={system === "mac"} onClick={() => setSystem("mac")}>
          Mac
        </Button>
      </div>
      <p className="cp-guide__text cp-guide__quiet">
        {system === "mac" ? "On a Mac it's in the Rekordbox menu bar." : "On Windows it's at the top of the Rekordbox window."}
      </p>
      <div
        className={`cp-guide__drop${over ? " cp-guide__drop--over" : ""}`}
        onDragOver={(event) => {
          event.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={onDrop}
      >
        <span>Drop rekordbox.xml here</span>
        <span className="cp-guide__drop-or">or</span>
      </div>
      {problem ? (
        <p className="cp-guide__problem" role="alert">
          {problem}
        </p>
      ) : null}
      <div className="cp-guide__buttons">
        <Button variant="primary" onClick={() => onImport(null)}>
          Choose the file…
        </Button>
        <Button variant="secondary" onClick={() => onShowMe("import")}>Show me</Button>
      </div>
    </>
  );
}

interface BodyProps extends GuidePanelProps {
  step: GuideStep;
}

function MatchBody({ chosen, playlists, matching, signedIn, onSignIn, signInBusy = false, signInProblem = null, onChoosePlaylist, onMatch, onOpenClean, onShowMe }: BodyProps) {
  const [picking, setPicking] = useState(false);
  if (!chosen) {
    return (
      <>
        <p className="cp-guide__text">Open Clean, tick a small playlist and press Match.</p>
        <div className="cp-guide__buttons">
          <Button variant="primary" onClick={onOpenClean}>
            Open Clean
          </Button>
          <Button variant="secondary" onClick={() => onShowMe("match")}>Show me</Button>
        </div>
      </>
    );
  }
  return (
    <>
      <p className="cp-guide__text">
        Start small. This one has{" "}
        <strong>
          {countNoun(chosen.trackCount, "track")}, {chosen.withoutKey} without a key
        </strong>
        ; it takes about a minute.
      </p>
      <div className="cp-guide__pick">
        <span className="cp-guide__pick-name">{chosen.name}</span>
        <span className="cp-guide__pick-count">{countNoun(chosen.trackCount, "track")}</span>
      </div>
      {signedIn === false && signInProblem && (
        <p className="cp-guide__problem" role="alert">
          {signInProblem}
        </p>
      )}
      <div className="cp-guide__buttons">
        <Button
          variant="primary"
          onClick={signedIn === false ? onSignIn : onMatch}
          disabled={matching || (signedIn === false && signInBusy)}
          title={matching ? "A match is running" : undefined}
        >
          {signedIn === false ? SIGN_IN_TO_MATCH_LABEL : "Match this playlist"}
        </Button>
        <Button variant="secondary" aria-expanded={picking} onClick={() => setPicking((was) => !was)}>
          Pick another
        </Button>
        <Button variant="secondary" onClick={() => onShowMe("match")}>Show me</Button>
      </div>
      {picking ? (
        <Select
          label="Playlist"
          width="full"
          value={String(chosen.id)}
          options={playlists.map((playlist) => ({
            value: String(playlist.id),
            label: `${playlist.name} · ${countNoun(playlist.trackCount, "track")}`,
          }))}
          onChange={(event) => {
            onChoosePlaylist(Number(event.target.value));
            setPicking(false);
          }}
        />
      ) : null}
    </>
  );
}

function StepBody(props: BodyProps) {
  const { step, chosen, toCheck, onSignIn, signInBusy = false, signInProblem = null, onOpenReview, onSeen, onShowMe } = props;
  switch (step.id) {
    case "import":
      return <ImportBody onImport={props.onImport} onShowMe={onShowMe} />;
    case "sign-in":
      return (
        <>
          <p className="cp-guide__text">
            Beatport's own page opens in your browser. CuePoint never sees your password.
          </p>
          {signInProblem && (
            <p className="cp-guide__problem" role="alert">
              {signInProblem}
            </p>
          )}
          <div className="cp-guide__buttons">
            <Button variant="primary" disabled={signInBusy} onClick={onSignIn}>
              Sign in to Beatport
            </Button>
            <Button variant="secondary" onClick={() => onShowMe("sign-in")}>Show me</Button>
          </div>
        </>
      );
    case "match":
      return <MatchBody {...props} />;
    case "check":
      return (
        <>
          <p className="cp-guide__text">
            {toCheck !== null && toCheck > 0 ? <strong>{toCheck} to check</strong> : "Nothing to check yet"}
            {chosen ? ` in ${chosen.name}` : ""}. Use the match Beatport found, or leave it out. Sure ones are confirmed for you.
          </p>
          <div className="cp-guide__buttons">
            <Button variant="primary" onClick={onOpenReview}>
              Open the review
            </Button>
            <Button variant="secondary" onClick={() => onShowMe("check")}>Show me</Button>
          </div>
        </>
      );
    case "sync":
      return (
        <>
          <p className="cp-guide__text">
            Put the confirmed values into your music files: key, genre, label and year. You choose which, and you can undo it.
          </p>
          <div className="cp-guide__buttons">
            <Button variant="primary" onClick={onOpenReview}>
              Open the review
            </Button>
            <Button variant="secondary" onClick={() => onShowMe("sync")}>Show me</Button>
          </div>
        </>
      );
    case "rekordbox":
      return (
        <>
          <p className="cp-guide__text">
            In Rekordbox, open <strong>{chosen?.name ?? "the playlist"}</strong>, select all its tracks, right-click and choose{" "}
            <strong>Reload Tag</strong>. The keys and genres show up there.
          </p>
          <div className="cp-guide__buttons">
            <Button variant="primary" onClick={onSeen}>
              I see them in Rekordbox
            </Button>
          </div>
        </>
      );
  }
}

function Marker({ step }: { step: GuideStep }) {
  if (step.status === "done") {
    return (
      <span className="cp-guide__marker cp-guide__marker--done" aria-hidden="true">
        <PixelIcon name="check" size="sm" />
      </span>
    );
  }
  return (
    <span className="cp-guide__marker" aria-hidden="true">
      {step.status === "skipped" ? "–" : step.number}
    </span>
  );
}

function stateWord(status: GuideStep["status"]): string {
  return status === "done" ? "done" : status === "skipped" ? "skipped" : status === "now" ? "to do now" : "to do";
}

export function GuidePanel(props: GuidePanelProps) {
  const { steps, doneCount, onHide, onSkip, onSkipAll, onTry, onOpenExport } = props;
  const headingId = useId();
  const width = useGuideWidth();
  return (
    <aside className="cp-guide" aria-labelledby={headingId} style={{ width }}>
      <header className="cp-panel-header cp-side-head cp-guide__head">
        <h2 className="cp-panel-header__title" id={headingId}>
          Get started
        </h2>
        <span className="cp-guide__count">{doneCount} of {steps.length}</span>
        <Button variant="quiet" size="sm" className="cp-guide__hide" onClick={onHide}>
          Hide
        </Button>
      </header>

      <div
        className="cp-guide__bar"
        role="progressbar"
        aria-label="Get started"
        aria-valuemin={0}
        aria-valuemax={steps.length}
        aria-valuenow={doneCount}
      >
        <span className="cp-guide__bar-fill" style={{ width: `${(doneCount / steps.length) * 100}%` }} />
      </div>

      <div className="cp-guide__body">
        <ol className="cp-guide__steps" aria-label="Steps">
          {steps.map((step) => (
            <li key={step.id} className="cp-guide__step" data-status={step.status}>
              <div className="cp-guide__step-head">
                <Marker step={step} />
                <span className="cp-guide__step-title">
                  {step.title}
                  <span className="cp-visually-hidden">, {stateWord(step.status)}</span>
                </span>
                {step.note ? (
                  <span className="cp-guide__step-note">
                    <span aria-hidden="true">· </span>
                    <span>{step.note}</span>
                  </span>
                ) : null}
                {step.result ? (
                  <span className="cp-guide__step-note">
                    <span aria-hidden="true">· </span>
                    <span>{step.result}</span>
                  </span>
                ) : null}
              </div>
              {step.status === "now" ? (
                <div className="cp-guide__step-body">
                  <StepBody {...props} step={step} />
                  {step.skipLabel ? (
                    <div className="cp-guide__skip">
                      <Button variant="quiet" onClick={() => onSkip(step.id)}>
                        {step.skipLabel}
                      </Button>
                      {step.skipNote ? <p className="cp-guide__quiet">{step.skipNote}</p> : null}
                    </div>
                  ) : null}
                  <WordCards step={step.number} />
                  {step.id === "rekordbox" ? (
                    <p className="cp-guide__text cp-guide__quiet">
                      Prefer a new file instead?{" "}
                      <LinkButton onClick={onOpenExport}>Export to Rekordbox</LinkButton> makes one for Rekordbox's Imported Library.
                    </p>
                  ) : null}
                </div>
              ) : null}
            </li>
          ))}
        </ol>

        <h3 className="cp-guide__then-head">Then try</h3>
        <ul className="cp-guide__try" aria-label="Then try">
          {TRY_LINKS.map((link) => (
            <li key={link.id}>
              <LinkButton onClick={() => onTry(link.id)}>{link.label}</LinkButton>
            </li>
          ))}
        </ul>
      </div>

      <footer className="cp-guide__foot">
        <Button variant="quiet" onClick={onSkipAll}>
          Skip all, I know CuePoint
        </Button>
      </footer>
    </aside>
  );
}
