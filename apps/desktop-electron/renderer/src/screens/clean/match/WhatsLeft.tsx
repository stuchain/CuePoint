/**
 * What is left in a review (S5 A): "What's left: 29 not looked up yet, 23 to check, 236 ready to
 * sync, 12 no match", read from the playlists' own counts. Each number with something behind it is a
 * button that goes there; a zero is plain text. At the right, when the library was imported.
 */
import { Button } from "../../../components/Button";
import type { CleanPlaylistCounts } from "../../../api/cuepointBridge.types";
import { formatCount } from "../../../format/counts";

export type LeftKind = "not_matched" | "waiting" | "unsaved" | "no_match";

interface WhatsLeftProps {
  counts: Pick<CleanPlaylistCounts, LeftKind>;
  onGo: (kind: LeftKind) => void;
  /** How many tracks the review has ticked: "ready to sync" opens the Sync window, so it is a button only with one. */
  ticked?: number;
  /** "3 days ago": when the library was imported; nothing when not known. */
  lastImport?: string;
}

const ITEMS: ReadonlyArray<{ kind: LeftKind; words: string; tone: "plain" | "warning" | "success" | "muted" }> = [
  { kind: "not_matched", words: "not looked up yet", tone: "plain" },
  { kind: "waiting", words: "to check", tone: "warning" },
  { kind: "unsaved", words: "ready to sync", tone: "success" },
  { kind: "no_match", words: "no match", tone: "muted" },
];

export function WhatsLeft({ counts, onGo, ticked = 1, lastImport = "" }: WhatsLeftProps) {
  return (
    <>
      <span className="match-left__title">What&apos;s left:</span>
      {ITEMS.map(({ kind, words, tone }) => {
        const count = counts[kind];
        const inner = (
          <>
            <span className="match-left__count" data-tone={tone}>
              {formatCount(count)}
            </span>{" "}
            {words}
          </>
        );
        const live = kind === "unsaved" ? count > 0 && ticked > 0 : count > 0;
        return live ? (
          <Button key={kind} variant="quiet" size="sm" className="match-left__item" onClick={() => onGo(kind)}>
            {inner}
          </Button>
        ) : (
          <span key={kind} className="match-left__item match-left__item--zero">
            {inner}
          </span>
        );
      })}
      {lastImport && <span className="match-left__import">Last import {lastImport}</span>}
    </>
  );
}
