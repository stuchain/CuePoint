/**
 * What the Library says and offers about Clean, as pure functions (CLEAN-13).
 *
 * CLEAN-12 gave Clean a page; this step makes every Clean fact about a track
 * visible where people already browse (DEC-072), and every per-track action
 * reachable from the Library's one operations list. The words and the rules
 * about what is offered live here, beside `trackMenu.ts` and `libraryBatch.ts`,
 * so each can be tested without rendering a table, a menu or a panel.
 *
 * **Nothing here decides a Clean rule.** Whether a value can be applied,
 * whether a revert is stale, whether a file can be written: the engine answers,
 * and these functions only say what it answered. What an Activity entry offers
 * is the shell's (`components/shell/activityActions.ts`).
 */
import type {
  ArtworkState,
  LibraryTrackRow,
  MatchCandidate,
  OverrideField,
  OverrideSource,
  TrackFieldChange,
} from "../../api/cuepointBridge.types";
import type { TrackContextMenuItem } from "../../components/TrackContextMenu";
import { APPLY_FIELDS, APPLY_FIELD_LABELS, applyValue } from "../clean/comparison";
import type { BatchSelection } from "../../api/cuepointBridge.types";
import type { CleanTracks } from "../clean/cleanTracks";
import { formatBpm } from "./trackValues";
import { NOT_SET, NO_VALUE } from "../../words";
import { COPY_VALUES, SYNC, opensDialog } from "../../format/words";
import { formatCount } from "../../format/counts";

export { writesLine } from "../../components/shell/activityActions";

// ------------------------------------------------------------ overrides

/** Where an override came from, as a person would say it. */
export function overrideSourceText(source: OverrideSource | null | undefined): string {
  if (source === "beatport") return "applied from Beatport";
  if (source === "cuepoint") return "typed by you";
  return "set in CuePoint";
}

/** The imported value of one overridable field, as the table would draw it. */
export function importedText(row: LibraryTrackRow, field: OverrideField): string {
  switch (field) {
    case "key":
      return row.key ?? "";
    case "bpm":
      return formatBpm(row.bpm);
    case "genre":
      return row.genre ?? "";
    case "label":
      return row.label ?? "";
    case "year":
      return row.year == null ? "" : String(row.year);
  }
}

/** The value a user sees for one overridable field (DEC-068). */
export function effectiveText(row: LibraryTrackRow, field: OverrideField): string {
  const resolved = {
    key: row.effective_key,
    bpm: row.effective_bpm,
    genre: row.effective_genre,
    label: row.effective_label,
    year: row.effective_year,
  }[field];
  // The key never falls back to Rekordbox's (DEC-201).
  if (resolved === undefined) return field === "key" ? "" : importedText(row, field);
  if (resolved === null) return "";
  return field === "bpm" ? formatBpm(resolved as number) : String(resolved);
}

/**
 * The marker an overridden cell carries, or null for a value Rekordbox sent.
 *
 * Its words name the source and what is underneath, because an override hides
 * the imported value and a marker that only said "changed" would leave a
 * person to open the Inspector to learn which way.
 */
export function overrideMark(
  row: LibraryTrackRow,
  field: OverrideField,
): { source: OverrideSource | null; title: string } | null {
  if (!row.overridden?.includes(field)) return null;
  const source = row.override_sources?.[field] ?? null;
  // A key from Beatport is the track's key, not an edit of Rekordbox's: only the user's
  // own correction is marked (DEC-201). The engine already leaves the other out.
  // The file's key is not an edit either (DEC-323).
  if (field === "key" && (row.key_source === "beatport" || row.key_source === "file" || source === "beatport")) return null;
  const underneath = importedText(row, field);
  const label = APPLY_FIELD_LABELS[field];
  const said = overrideSourceText(source);
  if (field === "key") {
    // Rekordbox's key is not the track's key (DEC-201); say so rather than quote it.
    return { source, title: `${label} ${said}. CuePoint uses Beatport's key, not Rekordbox's.` };
  }
  return {
    source,
    title: `${label} ${said}. In Rekordbox it is ${underneath === "" ? NOT_SET : underneath}.`,
  };
}

/**
 * One fact of the Details panel's Overview that an override can change: the value CuePoint uses
 * (the effective one, DEC-068), the word for where it came from when it differs from Rekordbox's,
 * and the hint a pointer resting on it shows (the Library table's own words: what it is and what
 * Rekordbox has). A value Rekordbox sent has no word and no hint.
 */
export interface OverriddenFact {
  text: string;
  word: "yours" | "Beatport" | null;
  hint: string | null;
}

export function overriddenFact(row: LibraryTrackRow, field: "bpm" | "genre"): OverriddenFact {
  const text = effectiveText(row, field);
  const source = row.override_sources?.[field] ?? null;
  // Said only when what is shown differs from what Rekordbox shows: an override that leaves the
  // same text is just the value.
  const differs = (row.overridden?.includes(field) ?? false) && text !== importedText(row, field);
  return {
    text,
    word: !differs ? null : source === "beatport" ? "Beatport" : "yours",
    hint: differs ? (overrideMark(row, field)?.title ?? null) : null,
  };
}

/** What a row with no picture to show says instead. */
export function artworkText(state: ArtworkState | null | undefined): string {
  switch (state) {
    case "embedded":
      return "In the file";
    case "beatport":
      return "From Beatport";
    case "none":
      return NO_VALUE;
    case "unknown":
      return "Not read yet";
    default:
      return "";
  }
}

/** The artwork line of Track details' Beatport section (INS-5). */
export function coverArtText(state: ArtworkState | null | undefined): string {
  switch (state) {
    case "embedded":
      return "in the file";
    case "beatport":
      return "from Beatport";
    case "none":
      return NO_VALUE;
    case "unknown":
      return "not looked at yet";
    default:
      return "";
  }
}

/** A match score as the table shows it: one decimal, blank for none. */
export function formatScore(score: number | null | undefined): string {
  return score == null ? "" : score.toFixed(1);
}

// ---------------------------------------------------------------- menu

/** What the Clean entries apply to. */
interface CleanMenuContext {
  /** How many tracks. */
  count: number;
}

/**
 * What Fix values runs once a person has chosen tracks (FLW-12): the Library
 * hands these to Clean, which owns the dialogs, and Fix values itself reads
 * them back. Each is present only when this build can do it.
 */
export interface CleanMenuHandlers {
  onApply?: () => void;
  onEdit?: () => void;
  onWriteTags?: () => void;
}

/**
 * What the Beatport ▸ group does (FLW-8): each opens Clean with the selection,
 * the match window, Review or Fix values. Absent means this build has no way to
 * open Clean, and the entry is left out.
 */
export interface BeatportMenuHandlers {
  onMatch?: () => void;
  onReview?: () => void;
  onUseBeatport?: () => void;
}

/** What Edit values… and Sync to files… do; More ▸ holds them (FLW-8). */
export interface FixMenuHandlers {
  onEdit?: () => void;
  onWriteTags?: () => void;
}

/**
 * A batch selection as Clean takes tracks (FLW-8): the ids of the rows picked, or
 * the question and its count when "everything matching" is selected, so a
 * 4,213-track selection travels as a question and not as 4,213 numbers
 * (DEC-045). Clean's tracks cannot name exceptions, so everything-matching
 * with some taken back out is read as ids, in the table's order, at most
 * `limit` of them (FLW-8): the ids are held in memory and sent on, and a
 * library-sized list is neither. Null when nothing is selected.
 */
export async function cleanTracksFor(
  selected: BatchSelection,
  count: number,
  gatherIds: (limit: number) => Promise<number[]>,
  limit: number = Number.POSITIVE_INFINITY,
): Promise<CleanTracks | null> {
  if (count <= 0) return null;
  if (selected.track_ids) {
    return selected.track_ids.length > 0 ? { ids: [...selected.track_ids] } : null;
  }
  if (selected.query && !selected.exclude_track_ids?.length) {
    return { query: selected.query, count };
  }
  const ids = await gatherIds(Math.min(count, limit));
  return ids.length > 0 ? { ids } : null;
}

/** What the page says when Clean was handed fewer tracks than were selected. */
export function cleanCapLine(handed: number, selected: number): string {
  return `Clean was given the first ${formatCount(handed)} of the ${formatCount(selected)} tracks selected. Narrow the selection to work on the rest.`;
}

/**
 * The Beatport ▸ entries of the one actions list. Accepting and rejecting a
 * match are Review's job and are not here (FLW-2, FLW-12).
 */
export function beatportMenuItems(
  context: CleanMenuContext,
  handlers: BeatportMenuHandlers,
): TrackContextMenuItem[] {
  if (context.count <= 0) return [];
  const items: TrackContextMenuItem[] = [];
  if (handlers.onMatch) {
    items.push({ id: "beatport-match", label: "Match on Beatport…", onSelect: handlers.onMatch });
  }
  if (handlers.onReview) {
    items.push({
      id: "beatport-review",
      label: "Review these matches",
      onSelect: handlers.onReview,
    });
  }
  if (handlers.onUseBeatport) {
    items.push({
      id: "beatport-values",
      label: opensDialog(`${COPY_VALUES} Beatport values`),
      onSelect: handlers.onUseBeatport,
    });
  }
  return items;
}

/** The edit and save entries of the one actions list, drawn into More ▸. */
export function fixMenuItems(
  context: CleanMenuContext,
  handlers: FixMenuHandlers,
): TrackContextMenuItem[] {
  if (context.count <= 0) return [];
  const items: TrackContextMenuItem[] = [];
  if (handlers.onEdit) {
    items.push({ id: "fix-edit", label: "Edit values…", onSelect: handlers.onEdit });
  }
  if (handlers.onWriteTags) {
    items.push({
      id: "fix-write-tags",
      label: SYNC.opener,
      onSelect: handlers.onWriteTags,
    });
  }
  return items;
}

// ------------------------------------------------------- Beatport zone

/** One overridable field as the Inspector's Beatport zone shows it. */
export interface BeatportFieldRow {
  field: OverrideField;
  label: string;
  /** What Rekordbox sent. */
  imported: string;
  /** What the decided candidate has; empty when it has nothing or there is none. */
  beatport: string;
  /** What a user sees now. */
  effective: string;
  /** Which layer that is: Rekordbox's, or CuePoint's with its source. */
  source: "rekordbox" | OverrideSource | "cuepoint-unknown";
}

/** Where the effective value came from, in words. */
export function fieldSourceText(source: BeatportFieldRow["source"]): string {
  if (source === "rekordbox") return "from Rekordbox";
  if (source === "cuepoint-unknown") return "set in CuePoint";
  return overrideSourceText(source);
}

export function beatportFieldRows(
  row: LibraryTrackRow,
  candidate: MatchCandidate | null,
): BeatportFieldRow[] {
  return APPLY_FIELDS.map((field) => {
    const overridden = row.overridden?.includes(field) ?? false;
    const source = overridden ? (row.override_sources?.[field] ?? "cuepoint-unknown") : "rekordbox";
    const beatport = candidate ? (applyValue(field, candidate) ?? "") : "";
    return {
      field,
      label: APPLY_FIELD_LABELS[field],
      imported: importedText(row, field),
      beatport,
      effective: effectiveText(row, field),
      source,
    };
  });
}

// ----------------------------------------------------------- reverting

/**
 * The history fields CuePoint owns, which a revert writes back (CLEAN-06).
 *
 * Mirrors `CUEPOINT_REVERTABLE_FIELDS`. Rekordbox's fields are the imported
 * record's history, which stays read-only (DEC-047).
 */
const CUEPOINT_HISTORY_FIELDS: ReadonlySet<string> = new Set([
  "cuepoint_rating",
  "favorite",
  "notes",
  "cuepoint_key",
  "cuepoint_bpm",
  "cuepoint_genre",
  "cuepoint_label",
  "cuepoint_year",
  "match_state",
  "tag",
]);

/** Whether a history row offers Revert: CuePoint's own, and addressable. */
export function canRevertChange(change: TrackFieldChange): boolean {
  return change.id != null && CUEPOINT_HISTORY_FIELDS.has(change.field);
}
