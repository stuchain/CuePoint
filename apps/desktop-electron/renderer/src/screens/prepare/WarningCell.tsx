/**
 * A Set table cell's warnings: the open ones in a few words, or "accepted"
 * (PREP-10). Every sentence is its hint, for a pointer that stops on it.
 */
import type { SetWarning } from "../../api/cuepointBridge.types";
import { Badge } from "../../components/Badge";
import { PixelIcon } from "../../components/PixelIcon";
import { fitWords, type FitWord, type SetFit } from "./setWarnings";
import { summarizeWarnings } from "./prepareFormat";

export function WarningCell({ warnings }: { warnings: readonly SetWarning[] }) {
  const summary = summarizeWarnings(warnings);
  if (summary.tone === "none") return null;
  return (
    <span
      className={`prepare-warning prepare-warning--${summary.tone}`}
      data-hint={summary.title}
    >
      <PixelIcon
        name={summary.tone === "open" ? "warning" : "check"}
        size="sm"
        className="cp-pixel-icon--text cp-pixel-icon--before"
      />
      {summary.text}
    </span>
  );
}

/**
 * The Fit cell's words, as the app's own chips (K2): OK green, Key and Tempo amber, No key a
 * dashed outline. The words say it, so the colour need not be told apart.
 */
export function FitChips({ fit }: { fit: SetFit }) {
  return (
    <>
      {fitWords(fit).map((chip) =>
        chip.tone === "none" ? (
          <Badge key={chip.word} tone="neutral" className="prepare-fit__chip prepare-fit__chip--nokey">
            {chip.word}
          </Badge>
        ) : (
          <Badge key={chip.word} tone={chip.tone} className="prepare-fit__chip">
            {chip.word}
          </Badge>
        ),
      )}
    </>
  );
}

/** The legend under the Set title: what each Fit word means (K2). */
export function FitLegend() {
  const entry = (chip: FitWord, meaning: string) => (
    <span key={chip.word} className="prepare-fit-legend__entry">
      <Badge tone={chip.tone === "none" ? "neutral" : chip.tone} className={chip.tone === "none" ? "prepare-fit__chip prepare-fit__chip--nokey" : "prepare-fit__chip"}>
        {chip.word}
      </Badge>{" "}
      {meaning}
    </span>
  );
  return (
    <span className="prepare-fit-legend">
      Fit, from the track before:{" "}
      {entry({ word: "OK", tone: "success" }, "mixes in")}{" "}
      {entry({ word: "Key", tone: "warning" }, "keys clash")}{" "}
      {entry({ word: "Tempo", tone: "warning" }, "big BPM jump")}{" "}
      {entry({ word: "No key", tone: "none" }, "cannot tell")}
    </span>
  );
}
