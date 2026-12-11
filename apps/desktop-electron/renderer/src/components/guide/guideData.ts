/**
 * What the guide remembers between starts: the `cuepoint-guide` key's JSON (pure).
 *
 * Read from untrusted storage, so every field is checked and a bad one is dropped, not trusted.
 */
import { GUIDE_STEP_IDS, type GuideStepId } from "./guideSteps";

export interface GuideData {
  /** Steps the person skipped. Import is never in it. */
  skipped: GuideStepId[];
  /** The playlist chosen in the guide (a Rekordbox playlist's id), or null. */
  playlist: number | null;
  /** "I see them in Rekordbox" was pressed. */
  seen: boolean;
  /** Files written by the latest Sync to files that wrote any; null before one. */
  synced: number | null;
  /** The guide was hidden, so it does not open by itself at the next start. */
  hidden: boolean;
  /** All six steps are done or skipped: the guide is finished. */
  done: boolean;
}

export const EMPTY_GUIDE: GuideData = {
  skipped: [],
  playlist: null,
  seen: false,
  synced: null,
  hidden: false,
  done: false,
};

const isId = (value: unknown): value is number => typeof value === "number" && Number.isInteger(value) && value > 0;

export function parseGuideData(json: string | null): GuideData {
  if (!json) return EMPTY_GUIDE;
  let raw: unknown;
  try {
    raw = JSON.parse(json);
  } catch {
    return EMPTY_GUIDE;
  }
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return EMPTY_GUIDE;
  const given = raw as Record<string, unknown>;
  const skipped = Array.isArray(given.skipped)
    ? GUIDE_STEP_IDS.filter((id) => id !== "import" && (given.skipped as unknown[]).includes(id))
    : [];
  return {
    skipped,
    playlist: isId(given.playlist) ? given.playlist : null,
    seen: given.seen === true,
    synced: typeof given.synced === "number" && Number.isInteger(given.synced) && given.synced > 0 ? given.synced : null,
    hidden: given.hidden === true,
    done: given.done === true,
  };
}
